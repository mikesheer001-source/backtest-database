#!/usr/bin/env python3
"""Round 13: iterate eVRP>0 winner. Combined contango gate, eVRP lookbacks,
backwardation exit + re-entry block, size-up, VIXY TP variants.
Baselines VXX TP50/SL25, VIXY TP60/SL25, 5% size unless noted."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from round10 import ROOT, load, run, metrics
from round12 import downsample

def add_signals(df):
    vix = pd.read_parquet(ROOT / "data/VIX_daily.parquet")[["date", "close"]].rename(columns={"close": "vix"})
    v3 = pd.read_parquet(ROOT / "data/VIX3M_daily.parquet")[["date", "close"]].rename(columns={"close": "vix3m"})
    spy = pd.read_parquet(ROOT / "data/SPY_daily.parquet")[["date", "adj_close"]]
    lr = np.log(spy["adj_close"] / spy["adj_close"].shift(1))
    for w in (5, 10, 20):
        spy[f"rv{w}"] = lr.rolling(w).std() * np.sqrt(252) * 100
    m = vix.merge(v3, on="date", how="left").merge(
        spy[["date", "rv5", "rv10", "rv20"]], on="date", how="left")
    m["ratio"] = m["vix"] / m["vix3m"]
    for w in (5, 10, 20):
        m[f"evrp{w}"] = m["vix"] - m[f"rv{w}"]
    cols = ["ratio", "evrp5", "evrp10", "evrp20"]
    for c in cols:
        m[c + "_prior"] = m[c].shift(1)
    return df.merge(m[["date"] + [c + "_prior" for c in cols]], on="date", how="left")

def run_exit_block(df, tp, sl=0.25, exit_thresh=1.05, unblock=1.00):
    """Short like round10.run + backwardation exit; after such exit, block
    re-entry until prior VIX/VIX3M < unblock."""
    o, h, l, c = (df[x].to_numpy(float) for x in ["open", "high", "low", "close"])
    sig = df["signal"].to_numpy(bool)
    ratio = df["ratio_prior"].to_numpy(float)
    cost, size, borrow, equity = 0.0005, 0.05, 0.035, 100_000.0
    curve = np.empty(len(df)); trades = []
    shares = 0.0; entry_px = 0.0; entry_i = -1
    blocked = False
    for i in range(len(df)):
        if blocked and ratio[i] < unblock:
            blocked = False
        if shares == 0.0 and sig[i] and not blocked:
            entry_px = o[i] * (1 - cost); shares = size * equity / entry_px
            entry_i = i
        if shares > 0.0:
            tp_px, sl_px = entry_px * (1 - tp), entry_px * (1 + sl)
            exit_px, reason = None, None
            if i > entry_i and ratio[i] > exit_thresh:
                exit_px, reason = o[i], "backwardation"
            elif o[i] >= sl_px: exit_px, reason = o[i], "sl_gap"
            elif o[i] <= tp_px: exit_px, reason = o[i], "tp_gap"
            elif h[i] >= sl_px: exit_px, reason = sl_px, "sl"
            elif l[i] <= tp_px: exit_px, reason = tp_px, "tp"
            equity -= shares * c[i] * borrow / 252.0
            if exit_px is not None and i > entry_i:
                pnl = shares * (entry_px - exit_px * (1 + cost)); equity += pnl
                trades.append({"entry_date": str(df.date[entry_i].date()),
                               "exit_date": str(df.date[i].date()), "reason": reason,
                               "pnl": round(pnl, 2)})
                shares = 0.0
                if reason == "backwardation":
                    blocked = True
            mark = equity + (shares * (entry_px - c[i]) if shares else 0.0)
        else:
            mark = equity
        curve[i] = mark
    return curve, trades

def make_rec(df, symbol, tp, sl, tag, curve, trades, note, params_extra, position=5.0):
    m = metrics(df, curve, trades)
    rid = f"local-{symbol.lower()}-short-tp{tp*100:.0f}-sl{sl*100:g}-{tag}-2027-01-02"
    params = {"entry": "VIX close > 200-day SMA, short next open if flat",
              "take_profit_pct": tp * 100, "stop_loss_pct": sl * 100,
              "position_pct": position, "borrow_pct_yr": 3.5, "cost_bp_each_side": 5}
    params.update(params_extra)
    rec = {"id": rid,
           "name": f"{symbol} naked short TP{tp*100:.0f}%/SL{sl*100:.0f}% ({tag}) — local engine",
           "strategy": "Volatility ETN naked short, VIX regime filter",
           "symbol": symbol, "engine": "Local Python simulator (free stack)",
           "status": "verified_full_window",
           "start": str(df.date.min().date()), "end": str(df.date.max().date()),
           "resolution": "daily", "initial_cash": 100000, "benchmark": "SPY",
           "parameters": params,
           "metrics": {"total_return_pct": float(m["total_return_pct"]),
                       "cagr_pct": float(m["cagr_pct"]), "sharpe": m["sharpe"],
                       "sortino": m["sortino"], "max_drawdown_pct": m["max_drawdown_pct"],
                       "profit_factor": float(m["profit_factor"]) if m["profit_factor"] is not None else None,
                       "fees": None, "final_equity": m["final_equity"]},
           "fills": {"entries": len(trades), "exits": len(trades), "orders": len(trades) * 2},
           "code": "strategies/vxx_round13_local.py", "project_url": None, "run_id": None,
           "notes": (f"Round 13 eVRP-winner iteration. Local free-stack engine, Yahoo "
                     f"split-adjusted daily data, borrow modelled 3.5%/yr, 5bp costs "
                     f"each side. Win rate {m['win_rate_pct']}%. " + note).strip()}
    dates = [str(d.date()) for d in df["date"]]
    eq = [round(float(x), 2) for x in curve]
    dates, eq = downsample(dates, eq)
    curve_rec = {"dates": dates, "equity": eq, "source": "local-engine",
                 "qc_return_pct": None, "replica_return_pct": float(m["total_return_pct"])}
    return rec, curve_rec

def main():
    records, curves = [], {}
    def add(rec, curve):
        assert rec["id"] not in curves, rec["id"]
        records.append(rec); curves[rec["id"]] = curve
    bases = {}
    # verify Round 12 eVRP>0 winner reproduces
    for sym, start, tp, exp in [("VXX", "2018-01-01", 0.50, (17.01, 0.659, -3.62, 17)),
                                ("VIXY", "2011-01-01", 0.60, (40.81, 0.942, -4.62, 17))]:
        df = add_signals(load(start, sym)); bases[sym] = (df, tp)
        d = df.copy(); d["signal"] = d["signal"] & (d["evrp10_prior"] > 0)
        c, t = run(d, tp=tp, sl=0.25); m = metrics(d, c, t)
        got = (m["total_return_pct"], m["sharpe"], m["max_drawdown_pct"], len(t))
        print(f"eVRP>0 winner {sym}:", got, "expected", exp); assert got == exp
    def evrp_df(df, w=10):
        d = df.copy(); d["signal"] = d["signal"] & (d[f"evrp{w}_prior"] > 0); return d
    # 1+2) eVRP>0 + contango gate
    for sym, (df, tp) in bases.items():
        for x in [1.00, 0.95]:
            d = evrp_df(df); d["signal"] = d["signal"] & (d["ratio_prior"] < x)
            c, t = run(d, tp=tp, sl=0.25)
            add(*make_rec(d, sym, tp, 0.25, f"evrp0-contango{int(x*100)}", c, t,
                          f"Combined gate: eVRP (VIX - 10d realized SPY vol) > 0 AND prior VIX/VIX3M < {x:.2f}.",
                          {"evrp_entry_min_pts": 0, "evrp_lookback_days": 10,
                           "contango_entry_max_ratio": x}))
    # 3) eVRP lookback variants
    for sym, (df, tp) in bases.items():
        for w in [5, 20]:
            d = evrp_df(df, w)
            c, t = run(d, tp=tp, sl=0.25)
            add(*make_rec(d, sym, tp, 0.25, f"evrp{w}d0", c, t,
                          f"eVRP gate with {w}d realized SPY vol: enter only if prior VIX - {w}d RV > 0.",
                          {"evrp_entry_min_pts": 0, "evrp_lookback_days": w}))
    # 4) backwardation exit + re-entry block on eVRP chassis
    for sym, (df, tp) in bases.items():
        d = evrp_df(df)
        c, t = run_exit_block(d, tp)
        add(*make_rec(d, sym, tp, 0.25, "evrp0-backexit105-block", c, t,
                      "eVRP>0 entry; exit next open if prior VIX/VIX3M > 1.05, then block "
                      "re-entry until prior VIX/VIX3M < 1.00.",
                      {"evrp_entry_min_pts": 0, "evrp_lookback_days": 10,
                       "backwardation_exit_ratio": 1.05, "reentry_block_until_ratio_below": 1.00}))
    # 5) size up winner
    for sym, (df, tp) in bases.items():
        for size in [0.075, 0.10]:
            d = evrp_df(df)
            c, t = run(d, tp=tp, sl=0.25, size=size)
            add(*make_rec(d, sym, tp, 0.25, f"evrp0-size{size*100:g}", c, t,
                          f"eVRP>0 winner at {size*100:g}% position size (vs 5% baseline).",
                          {"evrp_entry_min_pts": 0, "evrp_lookback_days": 10},
                          position=size * 100))
    # 6) VIXY TP variants on eVRP chassis
    df, _ = bases["VIXY"]
    for tp in [0.50, 0.70]:
        d = evrp_df(df)
        c, t = run(d, tp=tp, sl=0.25)
        add(*make_rec(d, "VIXY", tp, 0.25, "evrp0", c, t,
                      f"eVRP>0 gate with TP{tp*100:.0f}% (vs TP60 winner).",
                      {"evrp_entry_min_pts": 0, "evrp_lookback_days": 10}))
    assert len(records) == 16, len(records)
    out = ROOT / "results"; out.mkdir(exist_ok=True)
    (out / "round13_records.json").write_text(json.dumps(records, indent=1))
    (out / "round13_curves.json").write_text(json.dumps(curves))
    for r in records:
        m = r["metrics"]
        print(f"{r['id']:58s} ret {m['total_return_pct']:7.2f} sharpe {m['sharpe']} "
              f"dd {m['max_drawdown_pct']:7.2f} pf {m['profit_factor']} trades {r['fills']['entries']}")

if __name__ == "__main__":
    main()
