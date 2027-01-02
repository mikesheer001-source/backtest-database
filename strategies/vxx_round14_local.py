#!/usr/bin/env python3
"""Round 14 validation of eVRP>0 champion (VIX - 10d realized SPY vol > 0
plus VIX>200DMA entry): split halves, borrow stress, walk-forward TP
selection, Monte Carlo trade reshuffle, gap-shock math.
Champion: VXX TP50/SL25 5% +17.01%/0.659/-3.62; VIXY TP60/SL25 5%
+40.81%/0.942/-4.62; VIXY 10% +96.00%/0.947/-9.01."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from round10 import ROOT, load, run, metrics
from round12 import downsample
from round13 import add_signals

def evrp(df):
    d = df.copy(); d["signal"] = d["signal"] & (d["evrp10_prior"] > 0); return d

def window(df, lo, hi):
    return df[(df["date"] >= lo) & (df["date"] <= hi)].reset_index(drop=True)

def make_rec(df, symbol, tp, tag, curve, trades, note, params_extra,
             position=5.0, borrow=3.5, status="verified_full_window"):
    m = metrics(df, curve, trades)
    rid = f"local-{symbol.lower()}-short-tp{tp*100:.0f}-sl25-{tag}-2027-01-02"
    params = {"entry": "VIX close > 200-day SMA and eVRP>0 (VIX - 10d realized SPY vol), short next open if flat",
              "take_profit_pct": tp * 100, "stop_loss_pct": 25,
              "position_pct": position, "borrow_pct_yr": borrow,
              "cost_bp_each_side": 5, "evrp_entry_min_pts": 0,
              "evrp_lookback_days": 10}
    params.update(params_extra)
    rec = {"id": rid,
           "name": f"{symbol} naked short TP{tp*100:.0f}%/SL25% ({tag}) — local engine",
           "strategy": "Volatility ETN naked short, VIX regime filter",
           "symbol": symbol, "engine": "Local Python simulator (free stack)",
           "status": status,
           "start": str(df.date.min().date()), "end": str(df.date.max().date()),
           "resolution": "daily", "initial_cash": 100000, "benchmark": "SPY",
           "parameters": params,
           "metrics": {"total_return_pct": float(m["total_return_pct"]),
                       "cagr_pct": float(m["cagr_pct"]), "sharpe": m["sharpe"],
                       "sortino": m["sortino"], "max_drawdown_pct": m["max_drawdown_pct"],
                       "profit_factor": float(m["profit_factor"]) if m["profit_factor"] is not None else None,
                       "fees": None, "final_equity": m["final_equity"]},
           "fills": {"entries": len(trades), "exits": len(trades), "orders": len(trades) * 2},
           "code": "strategies/vxx_round14_local.py", "project_url": None, "run_id": None,
           "notes": (f"Round 14 eVRP champion validation. Local free-stack engine, Yahoo "
                     f"split-adjusted daily data, borrow modelled {borrow:g}%/yr, 5bp costs "
                     f"each side. Win rate {m['win_rate_pct']}%. " + note).strip()}
    dates = [str(d.date()) for d in df["date"]]
    eq = [round(float(x), 2) for x in curve]
    dates, eq = downsample(dates, eq)
    return rec, {"dates": dates, "equity": eq, "source": "local-engine",
                 "qc_return_pct": None, "replica_return_pct": float(m["total_return_pct"])}

def monte_carlo(trades, n=1000, seed=42):
    r = np.array([t["ret_on_equity_pct"] / 100.0 for t in trades])
    rng = np.random.default_rng(seed)
    rets, dds = [], []
    for _ in range(n):
        path = np.cumprod(1 + rng.permutation(r))
        path = np.concatenate([[1.0], path])
        rets.append(path[-1] - 1)
        dds.append((path / np.maximum.accumulate(path) - 1).min())
    rets, dds = np.array(rets) * 100, np.array(dds) * 100
    # bootstrap with replacement: return distribution (reshuffle return is
    # invariant under compounding, only DD path varies)
    brets, bdds = [], []
    for _ in range(n):
        path = np.cumprod(1 + rng.choice(r, size=len(r), replace=True))
        path = np.concatenate([[1.0], path])
        brets.append(path[-1] - 1)
        bdds.append((path / np.maximum.accumulate(path) - 1).min())
    brets, bdds = np.array(brets) * 100, np.array(bdds) * 100
    q = lambda a, p: round(float(np.percentile(a, p)), 2)
    return {"trades": len(r),
            "reshuffle_return_pct": q(rets, 50),
            "reshuffle_median_dd_pct": q(dds, 50), "reshuffle_p5_dd_pct": q(dds, 5),
            "reshuffle_worst_dd_pct": round(float(dds.min()), 2),
            "bootstrap_median_return_pct": q(brets, 50),
            "bootstrap_p5_return_pct": q(brets, 5),
            "bootstrap_p95_return_pct": q(brets, 95),
            "bootstrap_prob_negative_pct": round(float((brets < 0).mean() * 100), 1),
            "bootstrap_median_dd_pct": q(bdds, 50),
            "bootstrap_p5_dd_pct": q(bdds, 5),
            "bootstrap_worst_dd_pct": round(float(bdds.min()), 2)}

def main():
    records, curves = [], {}
    def add(rec, curve):
        assert rec["id"] not in curves, rec["id"]
        records.append(rec); curves[rec["id"]] = curve
    vxx = evrp(add_signals(load("2018-01-01", "VXX")))
    vixy = evrp(add_signals(load("2011-01-01", "VIXY")))
    # verify champion reproduces
    champ = {}
    for df, sym, tp, size, exp in [
            (vxx, "VXX", 0.50, 0.05, (17.01, 0.659, -3.62)),
            (vixy, "VIXY", 0.60, 0.05, (40.81, 0.942, -4.62)),
            (vixy, "VIXY", 0.60, 0.10, (96.00, 0.947, -9.01))]:
        c, t = run(df, tp=tp, sl=0.25, size=size); m = metrics(df, c, t)
        got = (m["total_return_pct"], m["sharpe"], m["max_drawdown_pct"])
        print(f"champion {sym} size{size}:", got, "expected", exp, "trades", len(t))
        assert got == exp
        champ[(sym, size)] = t
    # 1) split-half VIXY 5%
    for tag, lo, hi in [("evrp0-2011-2018", "2011-01-01", "2018-12-31"),
                        ("evrp0-2019-2026", "2019-01-01", "2026-12-31")]:
        d = window(vixy, lo, hi); c, t = run(d, tp=0.60, sl=0.25)
        add(*make_rec(d, "VIXY", 0.60, tag, c, t,
                      f"Split-half ({lo[:4]}-{hi[:4]}) of eVRP champion; pilot window, do not rank vs full-window runs.",
                      {"validation": "split_half"}, status="verified_pilot"))
    # 2) split-half VXX 5%
    for tag, lo, hi in [("evrp0-2018-2021", "2018-01-01", "2021-12-31"),
                        ("evrp0-2022-2026", "2022-01-01", "2026-12-31")]:
        d = window(vxx, lo, hi); c, t = run(d, tp=0.50, sl=0.25)
        add(*make_rec(d, "VXX", 0.50, tag, c, t,
                      f"Split-half ({lo[:4]}-{hi[:4]}) of eVRP champion; pilot window, do not rank vs full-window runs.",
                      {"validation": "split_half"}, status="verified_pilot"))
    # 3) borrow stress VIXY 10%
    for b in [0.10, 0.20]:
        c, t = run(vixy, tp=0.60, sl=0.25, size=0.10, borrow=b)
        add(*make_rec(vixy, "VIXY", 0.60, f"evrp0-size10-borrow{b*100:.0f}", c, t,
                      f"Borrow stress {b*100:.0f}%/yr on eVRP champion at 10% size (baseline 3.5%/yr: +96.00%/0.947/-9.01).",
                      {"validation": "borrow_stress"}, position=10.0, borrow=b * 100))
    # 4) borrow stress VXX 5% at 10%
    c, t = run(vxx, tp=0.50, sl=0.25, borrow=0.10)
    add(*make_rec(vxx, "VXX", 0.50, "evrp0-borrow10", c, t,
                  "Borrow stress 10%/yr on eVRP champion (baseline 3.5%/yr: +17.01%/0.659/-3.62).",
                  {"validation": "borrow_stress"}, borrow=10.0))
    # 5) walk-forward: tune TP on VIXY 2011-2018, test OOS 2019-2026
    is_df = window(vixy, "2011-01-01", "2018-12-31")
    grid = []
    for tp in [0.40, 0.50, 0.60, 0.70]:
        c, t = run(is_df, tp=tp, sl=0.25); m = metrics(is_df, c, t)
        grid.append({"tp_pct": tp * 100, "return_pct": m["total_return_pct"],
                     "sharpe": m["sharpe"], "dd_pct": m["max_drawdown_pct"],
                     "trades": len(t)})
    best = max(grid, key=lambda g: g["sharpe"])
    print("walk-forward IS grid:", grid, "best by Sharpe:", best)
    oos_df = window(vixy, "2019-01-01", "2026-12-31")
    c, t = run(oos_df, tp=best["tp_pct"] / 100, sl=0.25)
    grid_str = "; ".join(f"TP{g['tp_pct']:.0f} {g['return_pct']:+.2f}%/Sharpe {g['sharpe']}/DD {g['dd_pct']:.2f}%/{g['trades']} trades" for g in grid)
    add(*make_rec(oos_df, "VIXY", best["tp_pct"] / 100, "evrp0-walkfwd-oos", c, t,
                  f"Walk-forward OOS 2019-2026. TP tuned on 2011-2018 only, best by Sharpe: "
                  f"TP{best['tp_pct']:.0f} ({best['return_pct']:+.2f}%/Sharpe {best['sharpe']}). "
                  f"Full IS grid: {grid_str}. Pilot window, do not rank vs full-window runs.",
                  {"validation": "walk_forward_oos", "is_window": "2011-2018",
                   "is_best_tp_pct": best["tp_pct"]}, status="verified_pilot"))
    # 6) Monte Carlo
    mc = {"VIXY_5pct": monte_carlo(champ[("VIXY", 0.05)]),
          "VXX_5pct": monte_carlo(champ[("VXX", 0.05)])}
    print("Monte Carlo:", json.dumps(mc, indent=1))
    assert len(records) == 8, len(records)
    out = ROOT / "results"
    (out / "round14_records.json").write_text(json.dumps(records, indent=1))
    (out / "round14_curves.json").write_text(json.dumps(curves))
    (out / "round14_validation.json").write_text(json.dumps(
        {"walk_forward_is_grid": grid, "walk_forward_best": best, "monte_carlo": mc}, indent=1))
    for r in records:
        m = r["metrics"]
        print(f"{r['id']:58s} {r['start']}..{r['end']} ret {m['total_return_pct']:7.2f} "
              f"sharpe {m['sharpe']} dd {m['max_drawdown_pct']:7.2f} pf {m['profit_factor']} trades {r['fills']['entries']}")

if __name__ == "__main__":
    main()
