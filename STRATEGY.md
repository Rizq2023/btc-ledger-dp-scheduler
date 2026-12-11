# STRATEGY.md — DP scheduler (BTC Ledger v6)

## Idea in one line
Plan each trade like a schedule: forecast the next 48 candles, solve a
small dynamic program for the best buy/sell sequence on that forecast,
execute only its first step, then re-plan from scratch on the next
candle. Size up to 100% when several assets rise together, and cut
hard when the slow momentum dies — because the score is final BTC
times (1 − worst drawdown), a missed leg costs as much as a bad loss.

## Why not trend-following with indicators
The v5 Turtle bot (KAMA + Donchian + Chandelier, 20–40% sizing,
14 trades) scored 1.0038 on the practice window while the leader
scored 1.4295. Measured on the practice data: each asset's best
single leg is +11% (SOL), +11.2% (ETH), +14.1% (RAY), and a
perfect-foresight DP schedule reaches 1.4445 BTC — so the winning
shape is catching 3–4 big legs with full size and rotating between
assets. A 40% cap and a slow breakout filter cannot compound that
way. The practice window also has two regimes: steps 0–144 are flat
(all assets within ±1%, best leg +1–5%), steps 144–288 trend up
(+8–9% per asset). Any policy must stay quiet in the flat regime
and go big in the trending one.

## How a decision is made (one candle line in, one decision out)
Per asset the bot keeps the closes it has seen and its own balance /
positions with the exact integer arithmetic of the rules.

### Forecast
- Slow drift mu: average of the 24-step and 48-step log returns,
  capped at ±0.25% per step. Legs last 30–200 steps, while one-step
  returns are ~0.3% noise, so a 6-step average is mostly noise —
  the 24/48-step drift is the signal (past-24 vs next-24 return
  correlation is ~0.5 on this data).
- A tiny mean-reversion pull (−0.005 × distance from the 96-step
  log-price mean) keeps the forecast from running away.
- Volatility sigma: EWMA of |log return| (half-life 24 steps).

### Dynamic program (rolling horizon, 48 steps)
States are flat / long (60% of sleeve wealth in the asset). The DP
maximises terminal log wealth minus γ=1.0 times the forecasted
down-steps while long — that penalty is the DP's version of the
(1 − drawdown) factor. A 0.3% fee is charged on each side. The bot
executes only the first action of the optimal plan and re-plans
every step.

### Entry (buy)
- At least 24 closes of history, no pending order, no position in
  this asset, breaker not active, step ≤ 272.
- DP says buy and mu > 0.04% per step, OR at least two assets are
  rising together (breadth ≥ 2) and this asset has the strongest
  drift (mu ≥ 0.08%) — a multi-asset rise is a regime change, and
  the strongest asset gets 100% of total holdings.
- Otherwise size by drift: mu ≥ 0.10% → 100%; ≥ 0.07% → 80%;
  ≥ 0.05% → 60%; else 40%. Minimum 20% is always respected.

### Exit (sell 100% of the position)
- Trailing stop: close falls 4% below the highest close since entry.
- Slow momentum dies: mu < −0.01% per step.
- Rotation: this asset's drift is negative while another asset's
  drift exceeds +0.05% and breadth ≥ 2.
- DP says sell.
- Global breaker: total equity falls 3% below its peak → sell
  everything and block new entries for 16 steps. Cooldown after any
  sale: 3 steps before re-entering the same asset.

## Practice-window results (local replay harness, mirrors RULES.txt)
- v6: score **1.0375**, final **1.0591 BTC**, worst drawdown
  **2.04%**, 8 trades. First half 0.9840 (flat regime — 3 small
  RAY round trips are the known bleed), second half 1.0430.
- v5 Turtle: score 1.0038, final 1.0265, drawdown 2.21%, 14 trades.
- Momentum baseline from the kit: score 0.6208, drawdown 21.21%.
- Hold (no trades): score 1.0000 by definition.
- Hindsight DP upper bound (perfect foresight): 1.4445 — no online
  policy can claim that; v6 does not try to. The honest gap to the
  practice leader (1.4295) remains large: the leader's score is
  within 1% of the hindsight optimum, which no causal policy
  reproduces.

## Limits and failure modes
- The final window (11–14 Dec) is unseen; parameters were tuned on
  the practice window only, and the two halves disagree (flat vs
  trending), so the tuned values are a compromise, not a fit.
- A fast rotation rule (switch on 12-step momentum) was tested and
  rejected: it cut the full-window score to 0.99.
- A breadth ≥ 2 requirement on every buy was tested and rejected:
  it removed the flat-regime bleed but also the early trending
  entries (full score 1.0249).
- Determinism: pure stdlib, no time, no randomness, no network.
  Two runs over the full practice window produce byte-identical
  answers (864 lines).
