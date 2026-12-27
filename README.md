# Harbor Certainty Desk

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/GAOXIXI1990/harbor-certainty-desk/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/GAOXIXI1990/harbor-certainty-desk/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

A near-certain prediction market bot for the make.fun
`predicted-predictions-week-01` race on predicted.gg paper
markets. The score is annualized MPPM(gamma=10) over UTC daily
splits, which punishes variance hard, so the strategy only buys
contracts the market already prices as almost settled:

- Once a day it lists open prediction instruments on
  predicted.gg, matches them to Polymarket markets, and reads
  the public order books. Only contracts with a mid between
  0.93 and 0.992, a spread of at most two cents, and real
  24h volume are eligible. Contracts resolving inside the
  window settle into equity before the deadline. Both
  YES and NO sides qualify.
- At most twelve contracts, about $300 in each, never more
  than $3,600 in total — 3.6% of the $100,000 paper equity.
  One contract flipping costs roughly 0.3% of equity.
- A held contract under 0.80 mid is sold at once; one at
  0.997 is sold into strength. Everything flattens before
  the deadline lock.
- Prices come from Polymarket's public gamma and CLOB
  endpoints, checked non-empty before any order is placed.
- Every race order is tagged `mf1.<commit8>.<n>`, with `n`
  persisted across restarts so idempotency keys never repeat.

## Layout

- `main.py` — the offline sandbox entrypoint. It validates
  `PREDICTED.json` and copies it to the harness output directory.
  It holds no secrets and never trades.
- `python/strategy.py` — the live bot, run on the entrant's own
  machine with `CT_API_KEY` and `RACE_COMMIT8` in the environment.
- `PREDICTED.json` — the bind-by-receipt file linking this entry
  to its fresh predicted.gg agent.
- `tests/test_strategy.py` — offline checks for the filter.

## Running the bot

```sh
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 python/strategy.py
```

Paper trading only. No real money is involved anywhere.
