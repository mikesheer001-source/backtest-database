#!/usr/bin/env python3
"""Replicate the QuantConnect RSI(2) variants locally and emit equity curves.

Source of truth for the strategy logic:
  strategies/vxx_rsi_parameter_pilot.py (QuantConnect LEAN, project 41809244)
Prices: Yahoo Finance chart API daily bars (adjclose: split- and
dividend-adjusted, matching QuantConnect's default adjusted equity data).
Stooq's CSV endpoint was bot-blocked from the build VM (JS proof-of-work
challenge), so Yahoo is the source used.

These curves are a LOCAL REPLICATION, not QuantConnect's own equity curve.
Differences vs LEAN: fills modelled at the next bar's open (LEAN market
orders submitted on a daily bar fill on the next bar), fees approximated at
$0.005/share (min $1) per side, Wilder RSI seeded the LEAN way, share
counts floored like set_holdings. Verified QuantConnect returns are carried
alongside each curve so the gap is visible, never hidden.

Usage: python3 tools/replicate_equity.py [--fill next_open|close]
Writes data/equity.json next to the repo root (relative to this file).
"""
import argparse
import datetime as dt
import json
import math
import os
import urllib.request

START = dt.date(2019, 1, 1)
END = dt.date(2025, 12, 31)
FETCH_FROM = dt.date(2018, 6, 1)  # warm-up history
CASH0 = 100_000.0
POSITION_PCT = 0.95
EXIT_RSI = 70.0
STOP_LOSS = 0.10
MAX_HOLD_DAYS = 10
RSI_PERIOD = 2
WARM_UP_BARS = 30  # max(30, rsi_period * 5) in the LEAN code

# id, symbol, entry_rsi, take_profit_pct, verified QuantConnect return %,
# QC entries, QC exits
VARIANTS = [
    ("qc-vxx-rsi2-pilot-2026-12-28",        "VXX",  10, 10,  -1.549, 121, 120),
    ("qc-vxx-rsi2-entry15-2026-12-28",      "VXX",  15, 10, -74.531, 145, 144),
    ("qc-vxx-rsi2-entry5-2026-12-28",       "VXX",   5, 10,  38.668,  72,  71),
    ("qc-vxx-rsi2-entry5-tp5-2026-12-28",   "VXX",   5,  5,  23.136,  72,  71),
    ("qc-vxx-rsi2-entry5-tp20-2026-12-28",  "VXX",   5, 20,  56.499,  72,  71),
    ("qc-vixy-rsi2-entry5-tp20-2026-12-28", "VIXY",  5, 20,  75.252,  76,  75),
    ("qc-uvxy-rsi2-entry5-tp20-2026-12-28", "UVXY",  5, 20,  82.713,  82,  74),
    ("qc-svxy-rsi2-entry5-tp20-2026-12-28", "SVXY",  5, 20, -20.126,  42,  42),
    ("qc-spy-rsi2-entry5-tp20-2026-12-28",  "SPY",   5, 20,  40.716,  40,  40),
    # Round 2 (2026-12-28): entry / stop / take-profit / RSI-period / exit sweep
    # 8th element = overrides {stop_loss_pct, rsi_period, exit_rsi}
    ("qc-vxx-rsi2-entry3-tp20-2026-12-28",  "VXX",   3, 20,   0.521,  51,  50, {}),
    ("qc-vxx-rsi2-entry7-tp20-2026-12-28",  "VXX",   7, 20,   6.310,  98,  97, {}),
    ("qc-vxx-rsi2-entry5-tp20-stop5-2026-12-28",  "VXX", 5, 20, 60.969, 84, 83, {"stop_loss_pct": 5}),
    ("qc-vxx-rsi2-entry5-tp20-stop15-2026-12-28", "VXX", 5, 20, 55.499, 71, 70, {"stop_loss_pct": 15}),
    ("qc-vxx-rsi2-entry5-tp15-2026-12-28",  "VXX",   5, 15,  56.499,  72,  71, {}),
    ("qc-vxx-rsi2-entry5-tp30-2026-12-28",  "VXX",   5, 30,  56.499,  72,  71, {}),
    ("qc-vxx-rsi3-entry5-tp20-2026-12-28",  "VXX",   5, 20,  -1.620,  20,  19, {"rsi_period": 3}),
    ("qc-vxx-rsi2-entry5-tp20-exit60-2026-12-28", "VXX", 5, 20, 62.249, 74, 73, {"exit_rsi": 60}),
    ("qc-vxx-rsi2-entry5-exit60-stop5-2026-12-28", "VXX", 5, 20, 48.701, 85, 84, {"stop_loss_pct": 5, "exit_rsi": 60}),
    ("qc-vxx-rsi2-entry5-exit50-2026-12-28", "VXX", 5, 20, 30.630, 74, 73, {"exit_rsi": 50}),
    ("qc-vxx-rsi2-entry5-exit55-2026-12-28", "VXX", 5, 20, 33.373, 74, 73, {"exit_rsi": 55}),
    ("qc-vxx-rsi2-entry5-exit65-2026-12-28", "VXX", 5, 20, 96.842, 74, 73, {"exit_rsi": 65}),
    ("qc-vxx-rsi2-entry5-exit60-stop3-2026-12-28", "VXX", 5, 20, 123.687, 96, 95, {"stop_loss_pct": 3, "exit_rsi": 60}),
    ("qc-vxx-rsi2-entry5-exit60-maxhold5-2026-12-28", "VXX", 5, 20, 59.803, 87, 86, {"exit_rsi": 60, "max_hold_days": 5}),
    ("qc-vixy-rsi2-entry5-exit60-stop5-2026-12-28", "VIXY", 5, 20, 44.931, 91, 90, {"stop_loss_pct": 5, "exit_rsi": 60}),
    ("qc-uvxy-rsi2-entry5-exit60-stop5-2026-12-28", "UVXY", 5, 20, 60.602, 99, 91, {"stop_loss_pct": 5, "exit_rsi": 60}),
    ("qc-vxx-entry5-exit60-stop2-r4", "VXX", 5, 20, 115.841, 104, 104, {"stop_loss_pct": 2, "exit_rsi": 60}),
    ("qc-vxx-entry5-exit60-stop4-r4", "VXX", 5, 20, 61.754, 90, 89, {"stop_loss_pct": 4, "exit_rsi": 60}),
    ("qc-vxx-entry5-exit65-stop3-r4", "VXX", 5, 20, 189.505, 96, 95, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-vxx-entry5-exit60-stop3-max5-r4", "VXX", 5, 20, 126.818, 99, 98, {"stop_loss_pct": 3, "exit_rsi": 60, "max_hold_days": 5}),
    ("qc-vixy-entry5-exit60-stop3-r4", "VIXY", 5, 20, 105.926, 99, 98, {"stop_loss_pct": 3, "exit_rsi": 60}),
    ("qc-uvxy-entry5-exit60-stop3-r4", "UVXY", 5, 20, 57.807, 111, 104, {"stop_loss_pct": 3, "exit_rsi": 60}),
    ("qc-vxx-entry4-exit60-stop3-r4", "VXX", 4, 20, 71.798, 79, 78, {"stop_loss_pct": 3, "exit_rsi": 60}),
    ("qc-vxx-entry6-exit60-stop3-r4", "VXX", 6, 20, 35.101, 107, 106, {"stop_loss_pct": 3, "exit_rsi": 60}),
    ("qc-vxx-exit62-stop3-r5", "VXX", 5, 20, 149.459, 96, 95, {"stop_loss_pct": 3, "exit_rsi": 62}),
    ("qc-vxx-exit68-stop3-r5", "VXX", 5, 20, 147.067, 95, 94, {"stop_loss_pct": 3, "exit_rsi": 68}),
    ("qc-vxx-exit65-stop2-r5", "VXX", 5, 20, 170.204, 104, 104, {"stop_loss_pct": 2, "exit_rsi": 65}),
    ("qc-vxx-exit65-stop4-r5", "VXX", 5, 20, 114.813, 90, 89, {"stop_loss_pct": 4, "exit_rsi": 65}),
    ("qc-vixy-exit65-stop3-r6", "VIXY", 5, 20, 174.650, 98, 97, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-uvxy-exit65-stop3-r6", "UVXY", 5, 20, 72.393, 110, 103, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-vxx-exit65-stop3-max5-r7", "VXX", 5, 20, 164.986, 99, 98, {"stop_loss_pct": 3, "exit_rsi": 65, "max_hold_days": 5}),
    ("qc-vxx-exit65-stop3-tp5-r7", "VXX", 5, 5, 127.084, 96, 95, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-spy-exit65-stop3-r7", "SPY", 5, 20, 32.024, 44, 44, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-svxy-exit65-stop3-r7", "SVXY", 5, 20, -0.292, 44, 44, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-vixy-entry3-exit65-stop5-r8", "VIXY", 3, 20, 67.774, 57, 56, {"stop_loss_pct": 5, "exit_rsi": 65}),
    ("qc-vixy-entry3-exit65-stop3-r8", "VIXY", 3, 20, 45.067, 65, 64, {"stop_loss_pct": 3, "exit_rsi": 65}),
    ("qc-vxx-entry3-exit65-stop5-r8", "VXX", 3, 20, 25.869, 56, 55, {"stop_loss_pct": 5, "exit_rsi": 65}),
    ("qc-vixy-entry3-exit60-stop10-r8", "VIXY", 3, 20, 38.371, 53, 52, {"stop_loss_pct": 10, "exit_rsi": 60}),
    ("qc-vxx-entry3-exit65-stop3-r8", "VXX", 3, 20, 24.834, 65, 64, {"stop_loss_pct": 3, "exit_rsi": 65}),
]

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".price_cache.json")


def fetch(symbol):
    """Daily bars from Yahoo chart API: list of (date, open, close_adj)."""
    p1 = int(dt.datetime.combine(FETCH_FROM, dt.time(), dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.combine(END + dt.timedelta(days=2), dt.time(),
                                 dt.timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={p2}&interval=1d&events=div,splits")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    result = payload["chart"]["result"][0]
    stamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    adj = result["indicators"].get("adjclose", [{}])[0].get("adjclose")
    bars = []
    for i, ts in enumerate(stamps):
        close = quote["close"][i]
        open_ = quote["open"][i]
        if close is None or open_ is None:
            continue
        # adjclose/close ratio carries split+dividend adjustment; apply the
        # same factor to the open so fills and marks use one price basis.
        factor = (adj[i] / close) if adj and adj[i] else 1.0
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
        bars.append((day.isoformat(), open_ * factor, close * factor))
    return bars


def load_prices(symbols):
    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE) as fh:
            cache = json.load(fh)
    prices = {}
    for sym in symbols:
        try:
            prices[sym] = fetch(sym)
            cache[sym] = prices[sym]
        except Exception as exc:  # fall back to cache, never fabricate
            if sym not in cache:
                raise
            print(f"WARN fetch {sym} failed ({exc}); using cache")
            prices[sym] = [tuple(b) for b in cache[sym]]
    with open(CACHE, "w") as fh:
        json.dump(cache, fh)
    return prices


def wilder_rsi(closes, period=RSI_PERIOD):
    """LEAN-style Wilder RSI: avg gain/loss are WilderMovingAverages seeded
    with the first gain/loss, then value = (prev*(p-1)+input)/p."""
    rsi = [None] * len(closes)
    avg_gain = avg_loss = None
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gain, loss = max(change, 0.0), max(-change, 0.0)
        if avg_gain is None:
            avg_gain, avg_loss = gain, loss
        else:
            avg_gain = (avg_gain * (period - 1) + gain) / period
            avg_loss = (avg_loss * (period - 1) + loss) / period
        if i >= period:
            if avg_loss == 0:
                rsi[i] = 100.0 if avg_gain > 0 else 50.0
            else:
                rsi[i] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return rsi


def fee(shares):
    return max(1.0, 0.005 * shares)


def run_variant(bars, entry_rsi, take_profit, fill="next_open", stop_loss=STOP_LOSS, rsi_period=RSI_PERIOD, exit_rsi=EXIT_RSI, max_hold=MAX_HOLD_DAYS):
    """Mirror on_data: signal on completed daily bar; entry_price for the
    PnL checks is the signal bar's close (as in the LEAN code), even though
    the fill happens later. Exit priority: take-profit, stop, RSI, max-hold
    (calendar days). One decision per bar; no same-bar re-entry after exit.
    """
    dates = [dt.date.fromisoformat(b[0]) for b in bars]
    opens = [b[1] for b in bars]
    closes = [b[2] for b in bars]
    rsi = wilder_rsi(closes, rsi_period)
    # LEAN: warm-up of WARM_UP_BARS daily bars before the start date; trading
    # begins on/after START once warmed up.
    start_idx = next(i for i, d in enumerate(dates) if d >= START)
    first_trade_idx = max(start_idx, max(30, rsi_period * 5))

    cash, shares = CASH0, 0
    entry_price = entry_date = None
    pending = None  # ("buy"|"sell", signal_close, signal_date)
    entries = exits = 0
    exit_reasons = {}
    curve_dates, curve_equity = [], []

    for i in range(len(bars)):
        # Fill yesterday's market order at today's open (LEAN daily bars).
        if pending and fill == "next_open":
            side, sig_close, sig_date = pending
            pending = None
            if side == "buy" and shares == 0:
                qty = math.floor(POSITION_PCT * cash / opens[i])
                if qty > 0:
                    cash -= qty * opens[i] + fee(qty)
                    shares, entry_price, entry_date = qty, sig_close, sig_date
            elif side == "sell" and shares > 0:
                cash += shares * opens[i] - fee(shares)
                shares, entry_price, entry_date = 0, None, None

        if i >= first_trade_idx and dates[i] <= END and rsi[i] is not None:
            price, rsi_value = closes[i], rsi[i]
            if shares == 0 and pending is None:
                if rsi_value < entry_rsi:
                    entries += 1
                    if fill == "close":
                        qty = math.floor(POSITION_PCT * cash / price)
                        if qty > 0:
                            cash -= qty * price + fee(qty)
                            shares, entry_price, entry_date = qty, price, dates[i]
                    else:
                        pending = ("buy", price, dates[i])
            elif shares > 0 and pending is None:
                pnl = price / entry_price - 1.0
                held = (dates[i] - entry_date).days
                reason = None
                if pnl >= take_profit:
                    reason = "take_profit"
                elif pnl <= -stop_loss:
                    reason = "stop_loss"
                elif rsi_value > exit_rsi:
                    reason = "exit_rsi"
                elif held >= max_hold:
                    reason = "max_hold"
                if reason:
                    exits += 1
                    exit_reasons[reason] = exit_reasons.get(reason, 0) + 1
                    if fill == "close":
                        cash += shares * price - fee(shares)
                        shares, entry_price, entry_date = 0, None, None
                    else:
                        pending = ("sell", price, dates[i])

        if START <= dates[i] <= END:
            curve_dates.append(dates[i].isoformat())
            curve_equity.append(round(cash + shares * closes[i], 2))

    final = curve_equity[-1] if curve_equity else CASH0
    return {
        "dates": curve_dates,
        "equity": curve_equity,
        "replica_return_pct": round((final / CASH0 - 1) * 100, 3),
        "entries": entries,
        "exits": exits,
        "exit_reasons": exit_reasons,
        "open_at_end": shares > 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fill", choices=["next_open", "close"],
                        default="next_open")
    args = parser.parse_args()

    symbols = sorted({v[1] for v in VARIANTS})
    prices = load_prices(symbols)
    for sym in symbols:
        bars = prices[sym]
        print(f"{sym}: {len(bars)} bars {bars[0][0]}..{bars[-1][0]}")

    curves = {}
    print(f"\n{'variant':38} {'QC %':>9} {'replica %':>10} {'gap pp':>8}  trades (rep vs QC)")
    for variant in VARIANTS:
        vid, sym, entry, tp, qc_ret, qc_in, qc_out = variant[:7]
        ov = variant[7] if len(variant) > 7 else {}
        res = run_variant(prices[sym], entry, tp / 100.0, fill=args.fill,
                          stop_loss=ov.get("stop_loss_pct", 10) / 100.0,
                          rsi_period=ov.get("rsi_period", RSI_PERIOD),
                          exit_rsi=ov.get("exit_rsi", EXIT_RSI), max_hold=ov.get("max_hold_days", MAX_HOLD_DAYS))
        curves[vid] = {
            "dates": res["dates"],
            "equity": res["equity"],
            "qc_return_pct": qc_ret,
            "replica_return_pct": res["replica_return_pct"],
        }
        print(f"{vid:38} {qc_ret:9.3f} {res['replica_return_pct']:10.3f} "
              f"{res['replica_return_pct'] - qc_ret:+8.3f}  "
              f"{res['entries']}/{res['exits']} vs {qc_in}/{qc_out}  {res['exit_reasons']}")

    out = {
        "generated": dt.date.today().isoformat(),
        "source": ("Yahoo Finance chart API daily adjclose (split/dividend "
                   "adjusted); strategy replicated locally in "
                   "tools/replicate_equity.py"),
        "note": ("LOCAL REPLICATION curves, not QuantConnect's own equity "
                 "curves. Signals on completed daily bars, fills at next "
                 "bar open, fees $0.005/share min $1. qc_return_pct is the "
                 "verified QuantConnect result; replica_return_pct is this "
                 "replication — gaps come from fill timing, fee model, and "
                 "price-adjustment differences."),
        "curves": curves,
    }
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "data", "equity.json")
    with open(path, "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"\nwrote {path} ({os.path.getsize(path)/1024:.0f} KB, daily points)")


if __name__ == "__main__":
    main()
