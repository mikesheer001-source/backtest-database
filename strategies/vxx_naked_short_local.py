#!/usr/bin/env python3
"""Mike's VXX naked-short strategy, local exact daily simulator + grid sweep.

Logic (matches the QuantConnect 'Hipster Red Bat' intent):
- Signal at close: VIX close > 200-day SMA of VIX.
- If flat and signal true, short VXX at next open, size = 5% of equity.
- Exit on take-profit (price falls TP% from entry) or stop-loss (price rises
  SL% from entry), checked intrabar on split-adjusted OHLC; if both trigger
  same bar, stop-loss is assumed first (conservative). Gap-through exits at open.
- Costs: 5bp slippage/fees each side; borrow drag accrued daily on short
  market value at borrow_rate/yr (default 3.5%, VXX approx Dec 2026).
- After an exit, re-enter next open if signal still true.
"""
import itertools, json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

def load(start="2018-01-01", symbol="VXX"):
    vxx = pd.read_parquet(ROOT / f"data/{symbol}_daily.parquet")
    vix = pd.read_parquet(ROOT / "data/VIX_daily.parquet")
    # split-adjusted OHLC: scale raw OHLC by adj_close/close
    ratio = vxx["adj_close"] / vxx["close"]
    for c in ["open", "high", "low"]:
        vxx[c] = vxx[c] * ratio
    vxx["close"] = vxx["adj_close"]
    vix["sma200"] = vix["close"].rolling(200).mean()
    vix["signal"] = vix["close"] > vix["sma200"]
    df = vxx.merge(vix[["date", "signal"]], on="date", how="left")
    df["signal"] = df["signal"].shift(1).fillna(False)  # yesterday's close signal
    return df[df["date"] >= start].reset_index(drop=True)

def run(df, tp=0.50, sl=1.00, size=0.05, borrow=0.035, cost_bp=5.0, equity0=100_000.0):
    o, h, l, c = (df[x].to_numpy(float) for x in ["open", "high", "low", "close"])
    sig = df["signal"].to_numpy(bool)
    cost = cost_bp / 10_000.0
    equity = equity0
    curve = np.empty(len(df)); trades = []
    shares = 0.0; entry_px = 0.0; entry_i = -1; entry_eq = equity0
    for i in range(len(df)):
        if shares == 0.0 and sig[i]:
            entry_px = o[i] * (1 - cost)          # short fill, adverse slippage
            shares = size * equity / entry_px
            entry_i, entry_eq = i, equity
        if shares > 0.0:
            tp_px, sl_px = entry_px * (1 - tp), entry_px * (1 + sl)
            exit_px, reason = None, None
            if o[i] >= sl_px: exit_px, reason = o[i], "sl_gap"
            elif o[i] <= tp_px: exit_px, reason = o[i], "tp_gap"
            elif h[i] >= sl_px: exit_px, reason = sl_px, "sl"
            elif l[i] <= tp_px: exit_px, reason = tp_px, "tp"
            # borrow drag for the day on current short value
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
    return {
        "total_return_pct": round((s.iloc[-1] / s.iloc[0] - 1) * 100, 2),
        "cagr_pct": round(((s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1) * 100, 2),
        "sharpe": round(float(rets.mean() / rets.std() * np.sqrt(252)), 3) if rets.std() else None,
        "max_drawdown_pct": round(float(dd * 100), 2),
        "trades": len(trades),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) else None,
        "final_equity": round(float(s.iloc[-1]), 2),
    }

if __name__ == "__main__":
    df = load()
    print(f"Data {df.date.min().date()} to {df.date.max().date()}, {len(df)} bars")
    rows = []
    for tp, sl in itertools.product([0.10,0.15,0.20,0.25,0.35,0.50,0.75],
                                    [0.25,0.50,0.75,1.00,1.50,2.00,3.00]):
        curve, trades = run(df, tp=tp, sl=sl)
        rows.append({"tp_pct": tp*100, "sl_pct": sl*100, **metrics(df, curve, trades)})
    grid = pd.DataFrame(rows).sort_values("sharpe", ascending=False)
    out = ROOT / "results"; out.mkdir(exist_ok=True)
    grid.to_csv(out / "vxx_short_grid.csv", index=False)
    print(grid.head(15).to_string(index=False))
    print("\nMike's QC comparison cells (TP50):")
    print(grid[grid.tp_pct == 50].sort_values("sl_pct").to_string(index=False))
    best = grid.iloc[0]
    print(f"\nBest by Sharpe: TP{best.tp_pct:.0f}% SL{best.sl_pct:.0f}% — borrow sensitivity:")
    for b in [0.0, 0.025, 0.035, 0.05, 0.10]:
        curve, trades = run(df, tp=best.tp_pct/100, sl=best.sl_pct/100, borrow=b)
        print(f" borrow {b*100:.1f}%/yr:", metrics(df, curve, trades))
    curve, trades = run(df, tp=0.50, sl=1.00)
    pd.DataFrame(trades).to_csv(out / "vxx_short_tp50_sl100_trades.csv", index=False)
    print("\nTP50/SL100 trades:", len(trades))
