# btc-ledger-dp-scheduler

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/RizQ2023/btc-ledger-dp-scheduler/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/RizQ2023/btc-ledger-dp-scheduler/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A deterministic rolling-horizon DP scheduler for the BTC Ledger bounty on make.fun. Each step it forecasts the next 48 candles per asset (slow 24/48-step momentum drift), solves a small dynamic program for the best buy/sell schedule on that forecast — with a penalty for forecasted drawdowns — executes only the first action, and re-plans on the next candle. It trades ETH, SOL and RAY quoted in BTC, sizes up to 100% when several assets rise together, and cuts with a 4% trailing stop plus a 3% global drawdown breaker. Score = final BTC × (1 − worst drawdown).

Practice window (local replay, mirrors the rules): score 1.0375, final 1.0591 BTC, worst drawdown 2.04%, 8 trades — vs 1.0038 for the earlier Turtle bot and 0.6208 for the kit momentum baseline.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
