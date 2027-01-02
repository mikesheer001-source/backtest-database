"""Opening Range Breakout (ORB) simulator — Round ORB-1, 2027-01-02.

Equities: opening range = first N minutes from 09:30 ET (5m bars).
BTC: opening range = first 4 hours of UTC day (1h bars).
Entry: first bar CLOSE beyond range (after range complete), fill at that close.
Stop: opposite side of range. Target: R multiple of range width.
Intrabar: if stop and target both hit in one bar, stop assumed first.
Flat by session close (last bar close). One trade per day, first breakout only.
Size: 100% of equity notional, no leverage. Costs: 2bp each side.
RelVol filter (optional): first 5m bar volume > 1.5x prior-14-day average
first-bar volume (Zarattini Stocks-in-Play style, index adaptation).
"""
import numpy as np, pandas as pd

COST = 0.0002  # 2bp each side

def run_orb(df, or_minutes=15, target_r=1.0, direction="both",
            relvol=False, tz="America/New_York", session_start="09:30",
            bar_minutes=5):
    d = df.copy()
    d["local"] = d["dt"].dt.tz_convert(tz)
    d["date"] = d["local"].dt.date
    d["mins"] = d["local"].dt.hour * 60 + d["local"].dt.minute
    sh, sm = map(int, session_start.split(":"))
    start = sh * 60 + sm
    d = d[d["mins"] >= start]
    equity, curve, trades = 100000.0, [], []
    first_vol = {}
    for date, g in d.groupby("date"):
        g = g.sort_values("mins")
        first_vol[date] = g.iloc[0]["volume"]
    dates = sorted(first_vol)
    rv_ok = {}
    for i, date in enumerate(dates):
        prior = [first_vol[x] for x in dates[max(0, i - 14):i]]
        rv_ok[date] = bool(prior) and first_vol[date] > 1.5 * np.mean(prior)
    for date, g in d.groupby("date"):
        g = g.sort_values("mins").reset_index(drop=True)
        or_bars = g[g["mins"] < start + or_minutes]
        rest = g[g["mins"] >= start + or_minutes]
        if len(or_bars) < max(1, or_minutes // bar_minutes) or rest.empty:
            curve.append((str(date), equity)); continue
        hi, lo = or_bars["high"].max(), or_bars["low"].min()
        width = hi - lo
        if width <= 0 or (relvol and not rv_ok.get(date, False)):
            curve.append((str(date), equity)); continue
        pos = None
        for _, b in rest.iterrows():
            if pos is None:
                if b["close"] > hi and direction in ("both", "long"):
                    pos = (1, b["close"] * (1 + COST), lo, b["close"] + target_r * width)
                elif b["close"] < lo and direction in ("both", "short"):
                    pos = (-1, b["close"] * (1 - COST), hi, b["close"] - target_r * width)
                continue
            side, entry, stop, tgt = pos
            exit_px = None
            if side == 1:
                if b["low"] <= stop: exit_px = stop
                elif b["high"] >= tgt: exit_px = tgt
            else:
                if b["high"] >= stop: exit_px = stop
                elif b["low"] <= tgt: exit_px = tgt
            if exit_px is not None:
                ret = side * (exit_px * (1 - side * COST) / entry - 1) if side == 1 \
                    else side * (exit_px * (1 + COST) / entry - 1)
                equity *= (1 + ret); trades.append(ret); pos = None; break
        if pos is not None:  # flat by close
            side, entry, stop, tgt = pos
            last = g.iloc[-1]["close"]
            ret = side * (last / entry - 1) - COST
            equity *= (1 + ret); trades.append(ret)
        curve.append((str(date), equity))
    return equity, curve, trades

def metrics(equity, curve, trades, start, end):
    eq = pd.Series([c[1] for c in curve], index=pd.to_datetime([c[0] for c in curve]))
    rets = eq.pct_change().dropna()
    years = max((pd.Timestamp(end) - pd.Timestamp(start)).days / 365.25, 0.01)
    sharpe = float(rets.mean() / rets.std() * np.sqrt(252)) if rets.std() > 0 else 0.0
    dd = float((eq / eq.cummax() - 1).min() * 100)
    wins = [t for t in trades if t > 0]; losses = [t for t in trades if t <= 0]
    pf = float(sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else None
    return {
        "total_return_pct": round(float(equity / 100000 - 1) * 100, 2),
        "cagr_pct": round(float((equity / 100000) ** (1 / years) - 1) * 100, 2),
        "sharpe": round(sharpe, 3),
        "sortino": round(float(rets.mean() / rets[rets < 0].std() * np.sqrt(252)), 3)
                   if (rets < 0).any() and rets[rets < 0].std() > 0 else None,
        "max_drawdown_pct": round(dd, 2),
        "profit_factor": round(pf, 2) if pf else None,
        "fees": None, "final_equity": round(float(equity), 2),
        "win_rate_pct": round(100 * len(wins) / len(trades), 1) if trades else None,
        "trades": len(trades),
    }

def run_orb2(df, tz, range_start, range_end, entry_end, exit_time,
             direction="first_candle", target_r=None, rvol_min=None,
             narrow=False, bar_minutes=5):
    """Stop-entry ORB: range [range_start, range_end), stop orders at edges
    until entry_end, stop opposite side, optional target_r, time exit.
    direction: 'first_candle' (only breakout in first range bar's direction)
    or 'both' (OCO). rvol_min: first-bar volume / 14d avg >= threshold.
    narrow: range width < 14d average range width."""
    def mins(s): h, m = map(int, s.split(":")); return h * 60 + m
    rs, re_, ee, xt = mins(range_start), mins(range_end), mins(entry_end), mins(exit_time)
    d = df.copy()
    d["local"] = d["dt"].dt.tz_convert(tz)
    d["date"] = d["local"].dt.date
    d["mins"] = d["local"].dt.hour * 60 + d["local"].dt.minute
    days = {}
    for date, g in d.groupby("date"):
        g = g.sort_values("mins")
        rng = g[(g["mins"] >= rs) & (g["mins"] < re_)]
        if len(rng) < max(1, (re_ - rs) // bar_minutes): continue
        days[date] = (g, rng)
    dates = sorted(days)
    equity, curve, trades = 100000.0, [], []
    for i, date in enumerate(dates):
        g, rng = days[date]
        hi, lo = rng["high"].max(), rng["low"].min(); width = hi - lo
        prior = dates[max(0, i - 14):i]
        ok = width > 0
        if rvol_min is not None:
            pv = [days[x][1].iloc[0]["volume"] for x in prior]
            ok = ok and pv and rng.iloc[0]["volume"] >= rvol_min * np.mean(pv)
        if narrow:
            pw = [days[x][1]["high"].max() - days[x][1]["low"].min() for x in prior]
            ok = ok and pw and width < np.mean(pw)
        if not ok:
            curve.append((str(date), equity)); continue
        first = rng.iloc[0]
        want = 1 if first["close"] >= first["open"] else -1
        pos = None
        for _, b in g[(g["mins"] >= re_) & (g["mins"] < xt)].iterrows():
            if pos is None:
                if b["mins"] >= ee: break
                long_trig = b["high"] > hi and (direction == "both" or want == 1)
                short_trig = b["low"] < lo and (direction == "both" or want == -1)
                if long_trig and short_trig:
                    side = 1 if b["close"] >= b["open"] else -1
                elif long_trig: side = 1
                elif short_trig: side = -1
                else: continue
                entry = (hi if side == 1 else lo) * (1 + side * COST)
                stop = lo if side == 1 else hi
                tgt = entry + side * target_r * width if target_r else None
                pos = (side, entry, stop, tgt)
                # same-bar stop check after entry
                if (side == 1 and b["low"] <= stop) or (side == -1 and b["high"] >= stop):
                    ret = side * (stop / entry - 1) - COST
                    equity *= 1 + ret; trades.append(ret); pos = None; break
                continue
            side, entry, stop, tgt = pos
            exit_px = None
            if side == 1:
                if b["low"] <= stop: exit_px = stop
                elif tgt and b["high"] >= tgt: exit_px = tgt
            else:
                if b["high"] >= stop: exit_px = stop
                elif tgt and b["low"] <= tgt: exit_px = tgt
            if exit_px is not None:
                ret = side * (exit_px / entry - 1) - COST
                equity *= 1 + ret; trades.append(ret); pos = None; break
        if pos is not None:
            side, entry, stop, tgt = pos
            last_bars = g[g["mins"] < xt]
            last = last_bars.iloc[-1]["close"] if not last_bars.empty else entry
            ret = side * (last / entry - 1) - COST
            equity *= 1 + ret; trades.append(ret)
        curve.append((str(date), equity))
    return equity, curve, trades
