"""Harbor Certainty Desk: near-certain contracts, minimum fuss.

Race: make.fun predicted-predictions-week-01 on predicted.gg paper
markets. Score is annualized MPPM(gamma=10) over UTC daily splits,
which punishes variance far more than it rewards raw return, so
this bot buys only contracts the market already prices as almost
settled and keeps every slice small:

- Once a day it lists open prediction instruments on predicted.gg,
  matches them to Polymarket markets by symbol, and reads the
  public order books. Only contracts with a mid between 0.93 and
  0.992, a spread of at most two cents, and real 24h volume
  are eligible. Contracts resolving inside the window are
  welcome: settlement pays into equity before the deadline. Both YES and NO sides
  qualify; whichever side is near-certain is the one bought.
- At most twelve contracts, about $300 in each, never more than
  $3,600 in total (3.6% of the $100,000 paper equity). A single
  contract flipping against the book costs roughly 0.3% of
  equity, not the race.
- A held contract whose mid falls under 0.80 is sold at once;
  one that reaches 0.997 is sold into strength. Everything is
  flattened before the deadline lock.
- Every race order is tagged mf1.<commit8>.<n> with n persisted
  across restarts, so idempotency keys never repeat.

predicted.gg serves no quotes, so prices come from Polymarket's
public gamma and CLOB endpoints (no key). Account, instruments
and positions come from the predicted.gg API. Paper trading only.
"""

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("CT_API_URL", "https://predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "")
STATE_FILE = Path(os.environ.get("STATE_FILE", "bot-state.json"))
TICK_SEC = int(os.environ.get("TICK_SEC", "600"))
FLATTEN_AT = os.environ.get("FLATTEN_AT", "2027-01-02T20:30:00Z")
RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc).timestamp()

MAX_CONTRACTS = 12
SLICE_USD = 300.0
MAX_TOTAL = 3600.0
MID_LOW, MID_HIGH = 0.93, 0.992
MAX_SPREAD = 0.02
STOP_MID = 0.80
TAKE_MID = 0.997
MIN_VOLUME = 20000.0
DAY = 86400.0


def stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def curl_json(url, payload=None, auth=False):
    """One JSON call through curl; the venue drops urllib sometimes."""
    args = ["curl", "-s", "-A", "Mozilla/5.0", "-H", "Accept: application/json"]
    if auth:
        args += ["-H", "Authorization: Bearer " + KEY]
    if payload is not None:
        args += ["-H", "Content-Type: application/json",
                 "-d", json.dumps(payload)]
    args.append(url)
    out = subprocess.run(args, capture_output=True, text=True, timeout=120)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"call failed {url}: {out.stderr[:200]}")
    return json.loads(out.stdout)


def api(path, payload=None):
    return curl_json(API + path, payload=payload, auth=True)


class Tagger:
    """Monotonic mf1.<commit8>.<n> order tags, persisted on disk."""

    def __init__(self):
        try:
            self.n = int(json.loads(STATE_FILE.read_text())["n"])
        except Exception:
            self.n = 0

    def next(self):
        self.n += 1
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"n": self.n}))
        return f"mf1.{COMMIT8}.{self.n}"


def symbol_for(slug, side, token):
    """predicted.gg's contract symbol for one side of a market."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[:room - 9].rstrip('_')}_{digest}"
    return name + suffix


def open_instruments():
    """Every tradable open prediction symbol predicted.gg lists."""
    symbols, cursor = [], ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
        if cursor:
            path += "&cursor=" + cursor
        page = api(path)
        symbols += [i["symbol"] for i in page["items"]
                    if i.get("tradable") and not i.get("close_only")
                    and i["symbol"].endswith(".POLYMARKET")]
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            return symbols


def match_markets(wanted):
    """Map wanted symbols to Polymarket token, volume and end date."""
    found = {}
    for offset in range(0, 2000, 100):
        markets = curl_json(
            "https://gamma-api.polymarket.com/markets?active=true&closed=false"
            f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        for market in markets:
            tokens = market.get("clobTokenIds") or []
            if isinstance(tokens, str):
                tokens = json.loads(tokens)
            if not market.get("slug") or len(tokens) != 2:
                continue
            for side, token in zip(("YES", "NO"), tokens):
                symbol = symbol_for(market["slug"], side, token)
                if symbol in wanted:
                    ends = market.get("endDate") or ""
                    try:
                        ends_at = datetime.fromisoformat(
                            ends.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        ends_at = 0.0
                    found[symbol] = {
                        "token": token,
                        "volume": float(market.get("volume24hr") or 0),
                        "ends_at": ends_at,
                    }
        if len(markets) < 100 or len(found) == len(wanted):
            break
    return found


def book_mids(tokens):
    """Best bid/ask/mid per token from the public CLOB, one call."""
    if not tokens:
        return {}
    books = {}
    for doc in curl_json("https://clob.polymarket.com/books",
                         payload=[{"token_id": t} for t in tokens]):
        bids = [float(x["price"]) for x in doc.get("bids") or []]
        asks = [float(x["price"]) for x in doc.get("asks") or []]
        if bids and asks:
            bid, ask = max(bids), min(asks)
            books[doc["asset_id"]] = {"bid": bid, "ask": ask,
                                      "mid": (bid + ask) / 2}
    return books


def eligible(mid, spread, volume, ends_at, now):
    """The near-certain filter, kept pure so tests can pin it down."""
    return (MID_LOW <= mid <= MID_HIGH and spread <= MAX_SPREAD
            and volume >= MIN_VOLUME and ends_at > now + DAY / 4
            and ends_at < now + 45 * DAY)


def pick_contracts(now):
    """Today's near-certain picks, most traded first."""
    listed = open_instruments()
    matched = match_markets(set(listed))
    books = book_mids([m["token"] for m in matched.values()])
    picks = []
    for symbol, info in matched.items():
        book = books.get(info["token"])
        if not book:
            continue
        if eligible(book["mid"], book["ask"] - book["bid"],
                    info["volume"], info["ends_at"], now):
            picks.append((info["volume"], symbol, info["token"], book))
    picks.sort(reverse=True)
    chosen = picks[:MAX_CONTRACTS]
    print(f"[{stamp()}] listed={len(listed)} matched={len(matched)} "
          f"eligible={len(picks)} picks={len(chosen)}", flush=True)
    for volume, symbol, _token, book in chosen:
        print(f"[{stamp()}] pick {symbol} mid={book['mid']:.3f} "
              f"ask={book['ask']:.3f} vol={volume:.0f}", flush=True)
    return {symbol: {"token": token, "book": book}
            for _v, symbol, token, book in chosen}


def positions_by_symbol():
    doc = api("/v1/positions")
    return {item["symbol"]: item for item in doc.get("items", [])}


def place(tagger, symbol, side, qty):
    order = {
        "client_order_id": tagger.next(),
        "symbol": symbol,
        "asset_class": "prediction",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
        "qty": qty,
    }
    accepted = api("/v1/orders", payload=order)
    filled = accepted.get("order", accepted)
    print(f"[{stamp()}] {side} {qty} {symbol} "
          f"tag={order['client_order_id']} status={filled.get('status')}",
          flush=True)
    return filled


def one_tick(tagger, book):
    """book carries picks + token map between ticks."""
    now = time.time()
    account = api("/v1/account")
    equity = float(account["equity"])
    positions = positions_by_symbol()
    held = {s: p for s, p in positions.items()
            if float(p.get("qty") or 0) > 0 and s.endswith(".POLYMARKET")}
    if stamp() >= FLATTEN_AT:
        print(f"[{stamp()}] flatten window, equity={equity:.2f}", flush=True)
        for symbol, pos in sorted(held.items()):
            place(tagger, symbol, "sell", str(pos["qty"]))
        return
    if now >= book["next_pick"]:
        picks = pick_contracts(now)
        if picks:
            book["picks"] = picks
            book["next_pick"] = now + DAY
        else:
            book["next_pick"] = now + 3600
    tokens = {s: v["token"] for s, v in book["picks"].items()}
    for symbol in held:
        tokens.setdefault(symbol, book["tokens"].get(symbol))
    book["tokens"].update({s: t for s, t in tokens.items() if t})
    books = book_mids([t for t in book["tokens"].values() if t])
    spent = sum(abs(float(p.get("market_value") or 0)) for p in held.values())
    for symbol, pos in sorted(held.items()):
        token = book["tokens"].get(symbol)
        quote = books.get(token) if token else None
        if quote and (quote["mid"] < STOP_MID or quote["mid"] >= TAKE_MID):
            print(f"[{stamp()}] exit {symbol} mid={quote['mid']:.3f}",
                  flush=True)
            place(tagger, symbol, "sell", str(pos["qty"]))
    for symbol, info in book["picks"].items():
        if symbol in held or spent >= MAX_TOTAL:
            continue
        quote = books.get(info["token"], info["book"])
        if not (MID_LOW <= quote["mid"] <= MID_HIGH):
            continue
        qty = math.floor(SLICE_USD / quote["ask"] * 100) / 100
        if qty >= 5:
            place(tagger, symbol, "buy", f"{qty:.2f}")
            spent += qty * quote["ask"]
    print(f"[{stamp()}] tick equity={equity:.2f} held={len(held)} "
          f"spent={spent:.0f}", flush=True)


def main():
    if not KEY or not COMMIT8:
        print("CT_API_KEY and RACE_COMMIT8 are required", file=sys.stderr)
        return 2
    tagger = Tagger()
    book = {"picks": {}, "tokens": {}, "next_pick": 0.0}
    print(f"[{stamp()}] Harbor Certainty Desk start commit8={COMMIT8} "
          f"n={tagger.n} flatten={FLATTEN_AT}", flush=True)
    while True:
        try:
            one_tick(tagger, book)
        except Exception as exc:  # keep racing through a bad tick
            print(f"[{stamp()}] tick failed: {exc}", file=sys.stderr, flush=True)
        time.sleep(TICK_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
