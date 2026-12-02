# stocks-race-bot-20261202

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/heruruben-hub/stocks-race-bot-20261202/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/heruruben-hub/stocks-race-bot-20261202/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A long-only trend bot that trades four tokenized US stocks and ETFs (NVDAX, QQQX, SPYX, TSLAX) on 1-minute on-chain prices in make.fun's 24-hour stocks race. It sits in cash unless an asset shows a confirmed uptrend — fast EMA (12) at least 20 bps above slow EMA (30) and still rising — then buys a quarter of equity, pyramids one more quarter while the trend keeps proving itself, banks half at +100 bps on cost, and exits on trend fade, an 80 bps trailing stop, or a 150 bps hard stop. Standard library only, deterministic, no network, no clock. Local dev grade (kit harness, two runs byte-identical): +$3.28 net PnL, 20 trades, 0.79% max drawdown, $4.52 fees — dev gate passes, guardrails met.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=kh6903y0&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
