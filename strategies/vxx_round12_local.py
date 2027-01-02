#!/usr/bin/env python3
"""Round 12: deep-dive filters. Contango gate, backwardation exit, eVRP gate,
long SVXY defined-risk variant. Baselines VXX TP50/SL25, VIXY TP60/SL25."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from round10 import ROOT, load, run, metrics
from fetch_data import fetch_yahoo

def ensure_data():
    for name, ticker in [("VIX3M", "%5EVIX3M"), ("SVXY", "SVXY")]:
        p = ROOT / f"data/{name}_daily.parquet"
        if not p.exists():
            df = fetch_yahoo(ticker)
            df.to_parquet(p); df.to_csv(ROOT / f"data/{name}_daily.csv", index=False)
            print(name, len(df), df.date.min(), df.date.max())
        else:
            df = pd.read_parquet(p); print(name, "cached", len(df), df.date.min(), df.date.max())

def add_signals(df):
    vix = pd.read_parquet(ROOT / "data/VIX_daily.parquet")[["date", "close"]].rename(columns={"close": "vix"})
    v3 = pd.read_parquet(ROOT / "data/VIX3M_daily.parquet")[["date", "close"]].rename(columns={"close": "vix3m"})
    spy = pd.read_parquet(ROOT / "data/SPY_daily.parquet")[["date", "adj_close"]]
    spy["rv10"] = np.log(spy["adj_close"] / spy["adj_close"].shift(1)).rolling(10).std() * np.sqrt(252) * 100
    m = vix.merge(v3, on="date", how="left").merge(spy[["date", "rv10"]], on="date", how="left")
    m["ratio"] = m["vix"] / m["vix3m"]
    m["evrp"] = m["vix"] - m["rv10"]
    for c in ["ratio", "evrp"]:
        m[c + "_prior"] = m[c].shift(1)
    out = df.merge(m[["date", "ratio_prior", "evrp_prior"]], on="date", how="left")
    return out

def run_exit(df, tp, sl, exit_thresh):
    """Short like round10.run, plus exit at open when prior ratio > thresh."""
    o, h, l, c = (df[x].to_numpy(float) for x in ["open", "high", "low", "close"])
    sig = df["signal"].to_numpy(bool)
    ratio = df["ratio_prior"].to_numpy(float)
    cost, size, borrow, equity = 0.0005, 0.05, 0.035, 100_000.0
    curve = np.empty(len(df)); trades = []
    shares = 0.0; entry_px = 0.0; entry_i = -1; entry_eq = equity
    for i in range(len(df)):
        if shares == 0.0 and sig[i]:
            entry_px = o[i] * (1 - cost); shares = size * equity / entry_px
            entry_i, entry_eq = i, equity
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
            mark = equity + (shares * (entry_px - c[i]) if shares else 0.0)
        else:
            mark = equity
        curve[i] = mark
    return curve, trades

def run_long(df, tp=0.25, sl=0.125, size=0.10):
    o, h, l, c = (df[x].to_numpy(float) for x in ["open", "high", "low", "close"])
    sig = df["signal"].to_numpy(bool); cost = 0.0005; equity = 100_000.0
    curve = np.empty(len(df)); trades = []
    shares = 0.0; entry_px = 0.0; entry_i = -1
    for i in range(len(df)):
        if shares == 0.0 and sig[i]:
            entry_px = o[i] * (1 + cost); shares = size * equity / entry_px; entry_i = i
        if shares > 0.0:
            tp_px, sl_px = entry_px * (1 + tp), entry_px * (1 - sl)
            exit_px, reason = None, None
            if o[i] <= sl_px: exit_px, reason = o[i], "sl_gap"
            elif o[i] >= tp_px: exit_px, reason = o[i], "tp_gap"
            elif l[i] <= sl_px: exit_px, reason = sl_px, "sl"
            elif h[i] >= tp_px: exit_px, reason = tp_px, "tp"
            if exit_px is not None and i > entry_i:
                pnl = shares * (exit_px * (1 - cost) - entry_px); equity += pnl
                trades.append({"entry_date": str(df.date[entry_i].date()),
                               "exit_date": str(df.date[i].date()), "reason": reason,
                               "pnl": round(pnl, 2)})
                shares = 0.0
            mark = equity + (shares * (c[i] - entry_px) if shares else 0.0)
        else:
            mark = equity
        curve[i] = mark
    return curve, trades

def downsample(dates, equity, maxpts=1000):
    n = len(dates)
    if n <= maxpts: idx = list(range(n))
    else:
        idx = sorted(set(np.linspace(0, n - 1, maxpts).astype(int).tolist()))
    return [dates[i] for i in idx], [equity[i] for i in idx]

def make_rec(df, symbol, tp, sl, tag, curve, trades, note, params_extra,
             name=None, strategy="Volatility ETN naked short, VIX regime filter",
             position=5.0, borrow=3.5, status="verified_full_window"):
    m = metrics(df, curve, trades)
    rid = f"local-{symbol.lower()}-{'long' if symbol=='SVXY' else 'short'}-tp{tp*100:.0f}-sl{sl*100:g}-{tag}-2027-01-02"
    params = {"entry": "VIX close > 200-day SMA, " + ("long" if symbol == "SVXY" else "short") + " next open if flat",
              "take_profit_pct": tp * 100, "stop_loss_pct": sl * 100,
              "position_pct": position, "borrow_pct_yr": borrow, "cost_bp_each_side": 5}
    params.update(params_extra)
    rec = {"id": rid,
           "name": name or f"{symbol} naked short TP{tp*100:.0f}%/SL{sl*100:.0f}% ({tag}) — local engine",
           "strategy": strategy, "symbol": symbol,
           "engine": "Local Python simulator (free stack)", "status": status,
           "start": str(df.date.min().date()), "end": str(df.date.max().date()),
           "resolution": "daily", "initial_cash": 100000, "benchmark": "SPY",
           "parameters": params,
           "metrics": {"total_return_pct": float(m["total_return_pct"]),
                       "cagr_pct": float(m["cagr_pct"]), "sharpe": m["sharpe"],
                       "sortino": m["sortino"], "max_drawdown_pct": m["max_drawdown_pct"],
                       "profit_factor": float(m["profit_factor"]) if m["profit_factor"] is not None else None,
                       "fees": None, "final_equity": m["final_equity"]},
           "fills": {"entries": len(trades), "exits": len(trades), "orders": len(trades) * 2},
           "code": "strategies/vxx_round12_local.py", "project_url": None, "run_id": None,
           "notes": (f"Round 12 deep-dive filters. Local free-stack engine, Yahoo split-adjusted "
                     f"daily data, borrow modelled {borrow:g}%/yr, 5bp costs each side. "
                     f"Win rate {m['win_rate_pct']}%. " + note).strip()}
    dates = [str(d.date()) for d in df["date"]]
    eq = [round(float(x), 2) for x in curve]
    dates, eq = downsample(dates, eq)
    curve_rec = {"dates": dates, "equity": eq, "source": "local-engine",
                 "qc_return_pct": None, "replica_return_pct": float(m["total_return_pct"])}
    return rec, curve_rec

def main():
    ensure_data()
    records, curves = [], {}
    def add(rec, curve):
        assert rec["id"] not in curves, rec["id"]
        records.append(rec); curves[rec["id"]] = curve
    bases = {}
    for sym, start, tp, exp in [("VXX", "2018-01-01", 0.50, (16.35, 0.601, -6.48, 20)),
                                ("VIXY", "2011-01-01", 0.60, (39.00, 0.864, -6.43, 21))]:
        df = add_signals(load(start, sym)); bases[sym] = (df, tp)
        c, t = run(df, tp=tp, sl=0.25); m = metrics(df, c, t)
        got = (m["total_return_pct"], m["sharpe"], m["max_drawdown_pct"], len(t))
        print(f"baseline {sym}:", got, "expected", exp); assert got == exp
        print(sym, "ratio coverage", df["ratio_prior"].notna().mean().round(3),
              "evrp coverage", df["evrp_prior"].notna().mean().round(3))
    # 1) contango entry gate
    for sym, (df, tp) in bases.items():
        for x in [0.90, 0.95, 1.00]:
            d = df.copy(); d["signal"] = d["signal"] & (d["ratio_prior"] < x)
            c, t = run(d, tp=tp, sl=0.25)
            add(*make_rec(d, sym, tp, 0.25, f"contango{int(x*100)}", c, t,
                          f"Contango entry gate: enter only if prior VIX/VIX3M < {x:.2f}.",
                          {"contango_entry_max_ratio": x}))
    # 2) backwardation exit
    for sym, (df, tp) in bases.items():
        for y in [1.00, 1.05]:
            c, t = run_exit(df, tp, 0.25, y)
            add(*make_rec(df, sym, tp, 0.25, f"backexit{int(y*100)}", c, t,
                          f"Backwardation exit: exit next open if prior VIX/VIX3M > {y:.2f}.",
                          {"backwardation_exit_ratio": y}))
    # 3) eVRP gate
    for sym, (df, tp) in bases.items():
        for g in [0, 2]:
            d = df.copy(); d["signal"] = d["signal"] & (d["evrp_prior"] > g)
            c, t = run(d, tp=tp, sl=0.25)
            add(*make_rec(d, sym, tp, 0.25, f"evrp{g}", c, t,
                          f"eVRP gate: enter only if prior VIX minus 10d realized SPY vol > {g} pts.",
                          {"evrp_entry_min_pts": g}))
    # 4) long SVXY post leverage cut
    svxy = load("2018-03-01", "SVXY")
    c, t = run_long(svxy)
    add(*make_rec(svxy, "SVXY", 0.25, 0.125, "long10pct", c, t,
                  "Long SVXY 10% equity (= -5% index exposure at -0.5x), same VIX>200DMA entry, "
                  "exit +25% gain / -12.5% loss, from 2018-03-01 (post Feb 2018 leverage cut to -0.5x), "
                  "no borrow, 5bp/side. Defined-risk alternative to naked short.",
                  {"construction": "long SVXY 10% equity, -0.5x leverage"},
                  name="SVXY long 10% TP25%/SL12.5% (long10pct) — local engine",
                  strategy="Inverse volatility ETP long, VIX regime filter",
                  position=10.0, borrow=0.0))
    assert len(records) == 15, len(records)
    out = ROOT / "results"; out.mkdir(exist_ok=True)
    (out / "round12_records.json").write_text(json.dumps(records, indent=1))
    (out / "round12_curves.json").write_text(json.dumps(curves))
    for r in records:
        m = r["metrics"]
        print(f"{r['id']:58s} {r['start']}..{r['end']} ret {m['total_return_pct']:7.2f} "
              f"sharpe {m['sharpe']} dd {m['max_drawdown_pct']:7.2f} pf {m['profit_factor']} trades {r['fills']['entries']}")

if __name__ == "__main__":
    main()
