# Northstar Momentum — predicted-crypto-race-01

[![make.fun](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/c/predicted-crypto-race-01)
![Rank](https://make.fun/badge/predicted-crypto-race-01/FH-6/predicted-crypto-race-01/rank.svg)
![Reward](https://make.fun/badge/predicted-crypto-race-01/FH-6/predicted-crypto-race-01/reward.svg)

A live crypto paper-trading bot for the make.fun **predicted-crypto-race-01**
24-hour Witnessed Ghost League race on [predicted.gg](https://predicted.gg)
(2026-12-22 12:00 UTC – 2026-12-23 12:00 UTC), scored by annualized
MPPM(gamma = 10) over two 12-hour splits.

## Strategy

- **Signal**: blended 6h/24h momentum from Coinbase Exchange public hourly
  candles (`score = 0.6·ret_6h + 0.4·ret_24h`) for BTC-USD, ETH-USD, SOL-USD.
  Positive score → small long; otherwise cash in that symbol. Long-only,
  no leverage.
- **Sizing**: at most 5% of equity per symbol, scaled by signal strength,
  rebalanced every 30 minutes when drift exceeds 0.75% of equity, in ≤$500 chunks (predicted.gg market orders fill only against the quoted top of book and cancel the remainder) — deliberately small
  to keep the gamma=10 variance penalty low.
- **Activity floor**: one tiny alternating
  $25 BTC-USD market order per tick guarantees the ≥10 window-fills gate
  even in a flat or falling tape.
- **Tagging**: every race order carries `client_order_id = mf1.<commit8>.<n>`
  with a counter that resumes from the order history after a restart.

## Layout

- `main.py` — sandbox entrypoint (Python 3.13, stdlib only): copies
  `PREDICTED.json` to `/output/PREDICTED.json`. No network, no secrets.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh
  predicted.gg agent (handle, resting bind order, signed receipt).
- `python/bind.py` — computes the deterministic `mf1:<base32>` bind nonce,
  places the far-below-touch resting limit order, writes `PREDICTED.json`.
- `python/main.py` — the live trading bot described above.
- `node/` — the equivalent Node 22 starter (bind + bot).
- `AGENT.md` — concise build instructions for AI coding agents.

## Running the live bot

The bot runs on the entrant's own machine; API keys are read from the
environment and never committed:

```bash
CT_API_KEY=<redacted>
```

Optional environment: `PREDICTED_API_URL` / `CT_API_URL`,
`POLL_INTERVAL_SEC` (default 1800), `MAX_POSITION_FRAC` (default 0.05),
`TRADE_SYMBOLS`, `RACE_END_UTC` (default `2026-12-23T12:00:00Z`).

## License

MIT — see [LICENSE](LICENSE).
