#!/usr/bin/env python3
"""Round 10: pre-registered VXX/VIXY naked-short iteration grid (26 runs).

Extends vxx_short.py exact daily simulator (signal VIX close > SMA, short
next open 5% equity, TP/SL intrabar SL-first, gap exits at open, 5bp/side,
borrow 3.5%/yr) with optional filters:
- vix_max: enter only if prior-day VIX close < vix_max
- cooldown: skip N trading days of re-entry after a stop-loss exit
- max_hold: time-stop exit at close after N trading days
- sma_len: VIX SMA length for the regime signal
Exports records + equity curves to results/round10_records.json /
results/round10_curves.json in backtest-database schema.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "data").exists():  # reference copy inside site clone
    ROOT = Path.cwd()

def load(start="2018-01-01", symbol="VXX", sma_len=200, vix_max=None):
    vxx = pd.read_parquet(ROOT / f"data/{symbol}_daily.parquet")
    vix = pd.read_parquet(ROOT / "data/VIX_daily.parquet")
    ratio = vxx["adj_close"] / vxx["close"]
    for c in ["open", "high", "low"]:
        vxx[c] = vxx[c] * ratio
    vxx["close"] = vxx["adj_close"]
    vix["sma"] = vix["close"].rolling(sma_len).mean()
    vix["signal"] = vix["close"] > vix["sma"]
    if vix_max is not None:
        vix["signal"] &= vix["close"] < vix_max
    df = vxx.merge(vix[["date", "signal"]], on="date", how="left")
    df["signal"] = df["signal"].shift(1).fillna(False)
    return df[df["date"] >= start].reset_index(drop=True)

def run(df, tp=0.50, sl=0.25, size=0.05, borrow=0.035, cost_bp=5.0,
        equity0=100_000.0, cooldown=0, max_hold=None):
    o, h, l, c = (df[x].to_numpy(float) for x in ["open", "high", "low", "close"])
    sig = df["signal"].to_numpy(bool)
    cost = cost_bp / 10_000.0
    equity = equity0
    curve = np.empty(len(df)); trades = []
    shares = 0.0; entry_px = 0.0; entry_i = -1; entry_eq = equity0
    blocked_until = -1
    for i in range(len(df)):
        if shares == 0.0 and sig[i] and i > blocked_until:
            entry_px = o[i] * (1 - cost)
            shares = size * equity / entry_px
            entry_i, entry_eq = i, equity
        if shares > 0.0:
            tp_px, sl_px = entry_px * (1 - tp), entry_px * (1 + sl)
            exit_px, reason = None, None
            if o[i] >= sl_px: exit_px, reason = o[i], "sl_gap"
            elif o[i] <= tp_px: exit_px, reason = o[i], "tp_gap"
            elif h[i] >= sl_px: exit_px, reason = sl_px, "sl"
            elif l[i] <= tp_px: exit_px, reason = tp_px, "tp"
            elif max_hold is not None and i - entry_i >= max_hold:
                exit_px, reason = c[i], "time"
            equity -= shares * c[i] * borrow / 252.0
            if exit_px is not None and i > entry_i:
                pnl = shares * (entry_px - exit_px * (1 + cost))
                equity += pnl
                trades.append({"entry_date": str(df.date[entry_i].date()),
                               "exit_date": str(df.date[i].date()), "reason": reason,
                               "entry": round(entry_px, 4), "exit": round(exit_px, 4),
                               "pnl": round(pnl, 2),
                               "ret_on_equity_pct": round(pnl / entry_eq * 100, 3)})
                shares = 0.0
                if reason in ("sl", "sl_gap") and cooldown:
                    blocked_until = i + cooldown
            mark = equity + (shares * (entry_px - c[i]) if shares else 0.0)
        else:
            mark = equity
        curve[i] = mark
    return curve, trades

def metrics(df, curve, trades):
    s = pd.Series(curve, index=df["date"])
    rets = s.pct_change().dropna()
    dd = (s / s.cummax() - 1).min()
    years = max((df.date.iloc[-1] - df.date.iloc[0]).days / 365.25, 0.01)
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    downside = rets[rets < 0].std()
    return {
        "total_return_pct": round((s.iloc[-1] / s.iloc[0] - 1) * 100, 2),
        "cagr_pct": round(((s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1) * 100, 2),
        "sharpe": round(float(rets.mean() / rets.std() * np.sqrt(252)), 3) if rets.std() else None,
        "sortino": round(float(rets.mean() / downside * np.sqrt(252)), 3) if downside else None,
        "max_drawdown_pct": round(float(dd * 100), 2),
        "trades": len(trades),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) else None,
        "final_equity": round(float(s.iloc[-1]), 2),
    }

def record(df, symbol, tp, sl, tag="", note="", entry_desc=None, extra_params=None, **run_kw):
    curve, trades = run(df, tp=tp, sl=sl, **run_kw)
    m = metrics(df, curve, trades)
    rid = (f"local-{symbol.lower()}-short-tp{tp*100:.0f}-sl{sl*100:.0f}"
           + (f"-{tag}" if tag else "") + "-2027-01-02")
    params = {"entry": entry_desc or "VIX close > 200-day SMA, short next open if flat",
              "take_profit_pct": tp*100, "stop_loss_pct": sl*100,
              "position_pct": 5.0, "borrow_pct_yr": 3.5, "cost_bp_each_side": 5}
    if extra_params: params.update(extra_params)
    rec = {
        "id": rid,
        "name": f"{symbol} naked short TP{tp*100:.0f}%/SL{sl*100:.0f}%"
                + (f" ({tag})" if tag else "") + " — local engine",
        "strategy": "Volatility ETN naked short, VIX regime filter",
        "symbol": symbol, "engine": "Local Python simulator (free stack)",
        "status": "verified_full_window",
        "start": str(df.date.min().date()), "end": str(df.date.max().date()),
        "resolution": "daily", "initial_cash": 100000, "benchmark": "SPY",
        "parameters": params,
        "metrics": {"total_return_pct": float(m["total_return_pct"]),
                    "cagr_pct": float(m["cagr_pct"]), "sharpe": m["sharpe"],
                    "sortino": m["sortino"],
                    "max_drawdown_pct": m["max_drawdown_pct"],
                    "profit_factor": (float(m["profit_factor"])
                                      if m["profit_factor"] is not None else None),
                    "fees": None, "final_equity": m["final_equity"]},
        "fills": {"entries": len(trades), "exits": len(trades),
                  "orders": len(trades) * 2},
        "code": "strategies/vxx_round10_local.py",
        "project_url": None, "run_id": None,
        "notes": (f"Round 10 pre-registered grid. Local free-stack engine, Yahoo "
                  f"split-adjusted daily data, borrow modelled 3.5%/yr, 5bp costs "
                  f"each side. Win rate {m['win_rate_pct']}%. " + note).strip(),
    }
    curve_rec = {"dates": [str(d.date()) for d in df["date"]],
                 "equity": [round(float(x), 2) for x in curve],
                 "source": "local-engine", "qc_return_pct": None,
                 "replica_return_pct": float(m["total_return_pct"])}
    return rec, curve_rec

def main():
    records, curves = [], {}
    def add(rec, curve):
        assert rec["id"] not in curves, rec["id"]
        records.append(rec); curves[rec["id"]] = curve
    dfs = {("VXX", 200, None): load("2018-01-01", "VXX"),
           ("VIXY", 200, None): load("2011-01-01", "VIXY")}
    # sanity: baseline must reproduce round 9 best cell
    base_curve, base_trades = run(dfs[("VXX", 200, None)], tp=0.50, sl=0.25)
    print("baseline check:", metrics(dfs[("VXX", 200, None)], base_curve, base_trades))
    # A) SL<25 boundary
    for sym in ["VXX", "VIXY"]:
        for sl in [0.05, 0.10, 0.15, 0.20]:
            add(*record(dfs[(sym, 200, None)], sym, 0.50, sl,
                        note="SL boundary below round-9 grid minimum (25%)."))
    # B) TP variants
    for sym in ["VXX", "VIXY"]:
        for tp in [0.40, 0.60, 0.75]:
            add(*record(dfs[(sym, 200, None)], sym, tp, 0.25,
                        note="TP variant at SL25 (round-9 best stop)."))
    vxx = dfs[("VXX", 200, None)]
    # C) VIX level gate
    for gate in [20, 25, 30]:
        df = load("2018-01-01", "VXX", vix_max=gate)
        add(*record(df, "VXX", 0.50, 0.25, tag=f"vixlt{gate}",
                    entry_desc=f"VIX close > 200-day SMA and VIX close < {gate}, short next open if flat",
                    extra_params={"vix_entry_max": gate},
                    note=f"VIX level gate: enter only if prior VIX close < {gate}."))
    # D) cooldown after stop-loss
    for cd in [5, 10, 20]:
        add(*record(vxx, "VXX", 0.50, 0.25, tag=f"cd{cd}", cooldown=cd,
                    extra_params={"cooldown_days_after_sl": cd},
                    note=f"Re-entry cooldown: skip {cd} trading days after a stop-loss exit."))
    # E) time stop
    for hold in [30, 60, 90]:
        add(*record(vxx, "VXX", 0.50, 0.25, tag=f"hold{hold}", max_hold=hold,
                    extra_params={"max_hold_days": hold},
                    note=f"Time stop: exit at close after {hold} trading days if TP/SL not hit."))
    # F) SMA length
    for sma in [100, 150, 250]:
        df = load("2018-01-01", "VXX", sma_len=sma)
        add(*record(df, "VXX", 0.50, 0.25, tag=f"sma{sma}",
                    entry_desc=f"VIX close > {sma}-day SMA, short next open if flat",
                    extra_params={"vix_sma_days": sma},
                    note=f"Regime filter SMA length {sma} instead of 200."))
    out = ROOT / "results"; out.mkdir(exist_ok=True)
    (out / "round10_records.json").write_text(json.dumps(records, indent=1))
    (out / "round10_curves.json").write_text(json.dumps(curves))
    print(f"\n{len(records)} records exported")
    for r in records:
        m = r["metrics"]
        print(f"{r['id']:55s} ret {m['total_return_pct']:7.2f} sharpe {m['sharpe']} "
              f"dd {m['max_drawdown_pct']:7.2f} pf {m['profit_factor']} trades {r['fills']['entries']}")

if __name__ == "__main__":
    main()
