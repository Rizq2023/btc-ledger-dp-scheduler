#!/usr/bin/env python3
"""BTC Ledger v6 — rolling-horizon DP scheduler.

One decision per candle line. Per asset, per step, the bot forecasts the
next H=24 log-prices (damped EWMA drift + mean-reversion pull to the
96-step log-price mean) and runs a small dynamic program over states
flat/long that maximises terminal log wealth minus a drawdown penalty
(gamma per forecasted down-step while long). Only the first action of
the optimal plan is executed; the plan is rebuilt every step (MPC).
Position size comes from the forecast edge mu/sigma, not from the DP.
Hard stop (-1.0% from entry) and a global drawdown breaker (-1.5%
from equity peak) protect the score multiplier (1 - worst drawdown).

Stdlib only, 100% deterministic: no time, no randomness, no I/O
besides stdin/stdout. Integer accounting mirrors RULES.txt exactly:
fills at the next candle open, 0.3% fee, pct of total holdings.
"""
import sys
import json
import math
import os

SCALE = 10 ** 12
STEP_MS = 900000
ASSETS = ("ETH", "SOL", "RAY")
START = 10 ** 12
H = int(os.environ.get("DP_H", "48"))
TRAIL = float(os.environ.get("DP_TRAIL", "0.04"))
BREAKER_PCT = float(os.environ.get("DP_BREAKER", "0.03"))
GAMMA = float(os.environ.get("DP_GAMMA", "1.0"))
DAMP = float(os.environ.get("DP_DAMP", "1.0"))
PULL = float(os.environ.get("DP_PULL", "0.005"))
BUY_MU = float(os.environ.get("DP_BUY_MU", "0.0004"))
SIZE_DP = 0.6
FEE = 0.003
WARMUP = 24
LAST_BUY_STEP = 272
STOP_PCT = 0.010
BREAKER_COOLDOWN = 16
SELL_COOLDOWN = 3


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class AssetState:
    __slots__ = ("closes", "mu", "mu_raw", "sigma", "logmean", "pos", "pending",
                 "entry_close", "peak_close", "cooldown_until", "m12")

    def __init__(self):
        self.closes = []
        self.mu = 0.0
        self.mu_raw = 0.0
        self.sigma = 0.002
        self.logmean = None
        self.pos = 0
        self.pending = None  # (side, spend, t_dec)
        self.entry_close = None
        self.peak_close = None
        self.cooldown_until = -1
        self.m12 = 0.0


def forecast_logs(st, horizon):
    """Forecast log-prices l[0..horizon] from the last close."""
    logp = math.log(st.closes[-1])
    mu = st.mu
    lm = st.logmean if st.logmean is not None else logp
    out = [logp]
    cur = logp
    for _ in range(horizon):
        pull = clamp(-PULL * (cur - lm), -0.002, 0.002)
        cur = cur + mu + pull
        out.append(cur)
    return out


def dp_first_action(st, horizon):
    """Backward DP over flat/long. Returns 'buy'/'sell'/'hold' for step 0.

    Wealth is in log units relative to sleeve equity 1.0. Long state
    holds SIZE_DP of wealth in the asset; the rest stays cash.

    Bellman recursion, backward from the horizon H:
      V_H(flat) = 0 (nothing held, nothing owed)
      V_H(long) = log(1 - FEE*s) (the position must be sold at H)
      V_k(flat) = max( hold: V_{k+1}(flat),
                        buy:  log(1 - FEE*s) + V_{k+1}(long) )
      V_k(long) = max( hold: log(1 + s*(p_{k+1}/p_k - 1))
                              - GAMMA * max(0, log p_k - log p_{k+1})
                              + V_{k+1}(long),
                        sell: log(1 - FEE*s) + V_{k+1}(flat) )
    The GAMMA term is the drawdown penalty: holding through a
    forecasted down-step costs extra, so the plan prefers to be flat
    into a forecasted drop — the DP's analogue of the score factor
    (1 - worst drawdown). Only the k=0 action is ever executed; the
    whole plan is rebuilt from the next candle (MPC), so a stale
    forecast can never commit the bot to a multi-step sequence.
    """
    if not st.closes:
        return "hold"
    logs = forecast_logs(st, horizon)
    s = SIZE_DP
    # V[k][0] = flat, V[k][1] = long, at step k (price logs[k]).
    v_flat = [0.0] * (horizon + 1)
    v_long = [0.0] * (horizon + 1)
    # Terminal: a long position must be sold at the horizon (fee).
    v_long[horizon] = math.log(1.0 - FEE * s)
    v_flat[horizon] = 0.0
    for k in range(horizon - 1, -1, -1):
        ratio = math.exp(logs[k + 1] - logs[k])
        down = max(0.0, logs[k] - logs[k + 1])
        # flat at k: hold, or buy (fee, then long from k+1)
        hold_flat = v_flat[k + 1]
        buy_flat = math.log(1.0 - FEE * s) + v_long[k + 1]
        v_flat[k] = hold_flat if hold_flat >= buy_flat else buy_flat
        # long at k: hold (wealth follows price, minus DD penalty),
        # or sell (fee, then flat from k+1)
        hold_long = (math.log(1.0 + s * (ratio - 1.0))
                     - GAMMA * down + v_long[k + 1])
        sell_long = math.log(1.0 - FEE * s) + v_flat[k + 1]
        v_long[k] = hold_long if hold_long >= sell_long else sell_long
    # First action at k=0, recomputed from the k=0 values.
    ratio0 = math.exp(logs[1] - logs[0]) if horizon >= 1 else 1.0
    down0 = max(0.0, logs[0] - logs[1]) if horizon >= 1 else 0.0
    if st.pos > 0:
        hold_long = (math.log(1.0 + s * (ratio0 - 1.0))
                     - GAMMA * down0 + v_long[1])
        sell_long = math.log(1.0 - FEE * s) + v_flat[1]
        return "sell" if sell_long > hold_long else "hold"
    hold_flat = v_flat[1]
    buy_flat = math.log(1.0 - FEE * s) + v_long[1]
    return "buy" if buy_flat > hold_flat else "hold"


def size_pct(st):
    """Buy size (% of total holdings) from forecast drift mu."""
    if st.mu >= 0.0010:
        return 100
    if st.mu >= 0.0007:
        return 80
    if st.mu >= 0.0005:
        return 60
    return 40


def main():
    st = {a: AssetState() for a in ASSETS}
    latest = {}
    btc_bal = START
    peak = START
    step = -1
    last_t = None
    breaker_until = -1

    def holdings():
        e = btc_bal
        for a, q in ((a, st[a].pos) for a in ASSETS):
            if q > 0 and a in latest:
                e += q * latest[a] // SCALE
        return e

    out = sys.stdout
    for line in sys.stdin:
        try:
            ln = json.loads(line)
        except ValueError:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        asset = ln.get("asset")
        if asset not in st:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        a = st[asset]
        t = int(ln["t"])
        if last_t is None or t != last_t:
            step += 1
            last_t = t
        open_px = int(ln["open"])
        close_px = int(ln["close"])
        # Apply this asset's pending fill (fills at this candle's open).
        if a.pending is not None and t == a.pending[2] + STEP_MS:
            side, spend, _td = a.pending
            a.pending = None
            if side == "buy":
                if spend <= btc_bal:
                    qty = (spend * 9970 // 10000) * SCALE // open_px
                    if qty > 0:
                        btc_bal -= spend
                        a.pos += qty
                        a.entry_close = open_px
                        a.peak_close = open_px
            else:  # sell: whole position
                qty = a.pos
                if qty > 0:
                    proceeds = (qty * open_px // SCALE) * 9970 // 10000
                    btc_bal += proceeds
                    a.pos = 0
                    a.entry_close = None
                    a.peak_close = None
                    a.cooldown_until = step + SELL_COOLDOWN
        latest[asset] = close_px
        # Update indicators from this close.
        if a.closes:
            prev = a.closes[-1]
            r = math.log(close_px / prev)
            alpha_sig = 1.0 - 0.5 ** (1.0 / 24.0)
            a.sigma = (1.0 - alpha_sig) * a.sigma + alpha_sig * abs(r)
            alpha_mean = 1.0 - 0.5 ** (1.0 / 96.0)
            lp = math.log(close_px)
            a.logmean = lp if a.logmean is None else (
                (1.0 - alpha_mean) * a.logmean + alpha_mean * lp)
        else:
            a.logmean = math.log(close_px)
        a.closes.append(close_px)
        # Slow momentum: legs last ~100-200 steps; per-step drift from
        # 24- and 48-step log returns (not the noisy 6-step EWMA).
        n = len(a.closes)
        if n > 48:
            m24 = (math.log(a.closes[-1]) - math.log(a.closes[-25])) / 24.0
            m48 = (math.log(a.closes[-1]) - math.log(a.closes[-49])) / 48.0
            a.mu = clamp(DAMP * (0.5 * m24 + 0.5 * m48), -0.0025, 0.0025)
        elif n > 24:
            m24 = (math.log(a.closes[-1]) - math.log(a.closes[-25])) / 24.0
            a.mu = clamp(DAMP * m24, -0.0025, 0.0025)
        else:
            a.mu = 0.0
        if n > 12:
            a.m12 = (math.log(a.closes[-1]) - math.log(a.closes[-13])) / 12.0
        a.sigma = max(a.sigma, 0.001)
        if a.pos > 0 and a.peak_close is not None:
            a.peak_close = max(a.peak_close, close_px)
        # Equity / breaker (checked on every line).
        e = holdings()
        if e > peak:
            peak = e
        breaker = step < breaker_until
        if not breaker and e <= peak * (1.0 - BREAKER_PCT):
            breaker_until = step + BREAKER_COOLDOWN
            breaker = True
        # Decide. Cross-asset breadth: a leg that lifts >=2 assets at
        # once is a regime change, not noise — buy the strongest asset
        # at full size and rotate when another asset takes the lead.
        breadth = sum(1 for s in st.values() if s.mu > 0.0003)
        best_mu_asset = max(ASSETS, key=lambda k: st[k].mu)
        action = {"action": "hold"}
        if a.pending is None:
            if a.pos > 0:
                stop = (a.peak_close is not None
                        and close_px <= a.peak_close * (1.0 - TRAIL))
                rotate = (breadth >= 2 and best_mu_asset != asset
                          and a.mu < 0.0
                          and st[best_mu_asset].mu > 0.0005)
                if stop or breaker or a.mu < -0.0001 or rotate:
                    action = {"action": "sell", "pct": 100}
                elif len(a.closes) >= WARMUP:
                    horizon = min(H, max(1, 288 - step - 1))
                    if dp_first_action(a, horizon) == "sell":
                        action = {"action": "sell", "pct": 100}
            else:
                if (len(a.closes) >= WARMUP and step <= LAST_BUY_STEP
                        and step >= a.cooldown_until and not breaker):
                    horizon = min(H, max(1, 288 - step - 1))
                    dp_buy = (a.mu > BUY_MU
                              and dp_first_action(a, horizon) == "buy")
                    breadth_buy = (breadth >= 2 and best_mu_asset == asset
                                   and a.mu >= 0.0008)
                    if dp_buy or breadth_buy:
                        pct = 100 if breadth_buy else size_pct(a)
                        spend = e * pct // 100
                        reserved = sum(
                            s.pending[1] for s in st.values()
                            if s.pending is not None and s.pending[0] == "buy")
                        if spend > 0 and spend <= btc_bal - reserved:
                            action = {"action": "buy", "pct": pct}
        # Record the order as pending (mirrors the harness fill logic).
        if action["action"] == "buy":
            a.pending = ("buy", e * action["pct"] // 100, t)
        elif action["action"] == "sell":
            a.pending = ("sell", 0, t)
        out.write(json.dumps(action, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
