"""Offline sandbox entrypoint for Harbor Certainty Desk.

The grader runs this with no network and no secrets. It only checks
the bind receipt beside it and copies that file to the output folder
the harness names. Live trading lives in python/strategy.py and runs
on the entrant's own machine; nothing here places an order.
"""

import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIND = ROOT / "PREDICTED.json"
NONCE = re.compile(r"^mf1:[a-z2-7]{40}$")


def checked_bind(path):
    """Return the bind document after the checks intake will repeat."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(doc, dict):
        raise SystemExit("PREDICTED.json must be a JSON object")
    handle = doc.get("handle")
    if not isinstance(handle, str) or not handle.strip():
        raise SystemExit("PREDICTED.json is missing the agent handle")
    order, receipt = doc.get("order"), doc.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise SystemExit("PREDICTED.json needs order and receipt objects")
    nonce = order.get("client_order_id")
    if not isinstance(nonce, str) or not NONCE.match(nonce):
        raise SystemExit("bind order carries no valid mf1 nonce")
    if receipt.get("client_order_id") != nonce:
        raise SystemExit("receipt nonce does not match the bind order")
    if order.get("symbol") != "BTC-USD" or order.get("asset_class") != "crypto":
        raise SystemExit("bind order must be the resting BTC-USD limit buy")
    if str(order.get("limit_price")) != "1":
        raise SystemExit("bind order must rest far below touch at 1")
    if not receipt.get("signature"):
        raise SystemExit("receipt is unsigned")
    return doc


def main():
    doc = checked_bind(BIND)
    out = Path(os.environ.get("MAKEFUN_OUTPUT_DIR")
               or os.environ.get("OUTPUT_DIR") or "/output")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BIND, out / "PREDICTED.json")
    print(f"handle={doc['handle']} copied PREDICTED.json to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
