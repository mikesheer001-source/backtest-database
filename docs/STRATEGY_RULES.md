# RSI(2) Mean-Reversion Pilot — Strategy Rules

Plain-English rules for `strategies/vxx_rsi_parameter_pilot.py`, the algorithm
behind the 2026-12-28 QuantConnect sweep (project 41809244). This describes
what the code actually does, including its quirks. Historical simulation
only — nothing here is a live-trading recommendation.

## The idea in one paragraph

Volatility ETPs (VXX, VIXY, UVXY) usually decay over time but spike hard when
markets panic. This strategy does the opposite of holding them: it stays in
cash most of the time and only buys after the ETP has fallen so fast that a
very short-term momentum gauge (2-day RSI) is extremely oversold, betting on
a snap-back. It then gets out quickly — on a profit target, a stop, momentum
recovering, or a time limit, whichever comes first.

## Universe and setup

- **One symbol at a time**, chosen by the `symbol` project parameter
  (default `VXX`). The sweep ran the identical rules on VXX, VIXY, UVXY,
  SVXY (inverse vol, as a contrast) and SPY (as a control).
- **Benchmark:** SPY, always, regardless of the traded symbol.
- **Capital:** $100,000 starting cash. **Resolution:** daily bars only.
- **Window:** 2019-01-01 to 2025-12-31 by default (`start_year`/`end_year`
  parameters).
- **Long only.** No shorting, no options, no leverage beyond the position
  size below. One position at a time; no pyramiding (adding to a position).

## Signal timing

- The algorithm runs once per **daily bar** and reads that bar's close and
  the RSI value computed from daily closes (RSI period 2, Wilders smoothing).
- Signals therefore come from a **completed daily bar**; the market order is
  placed after the signal, so the fill price is generally *not* the signal
  bar's close.
- Quirk worth knowing: the code records the **signal bar's close** as
  `entry_price` and measures take-profit/stop percentages against that, not
  against the actual average fill price. On a gap between signal close and
  fill, the effective target/stop shifts slightly.
- **Warm-up:** `max(30, rsi_period × 5)` daily bars (30 bars for RSI(2))
  before any trading, so the RSI is meaningful on day one. In the sweep,
  QuantConnect warmed up from 2018-11-15 for a 2019-01-01 start.

## Entry rule

Buy when **all** of these are true:

1. Currently flat (no position in the symbol).
2. Warm-up finished and RSI is ready.
3. **RSI(2) is strictly below `entry_rsi`** (sweep values: 5, 10, 15).

Order: `set_holdings(symbol, 0.95)` — invest **95% of portfolio value**,
leaving a ~5% cash buffer. Whole shares only, so very high-priced shares
(early split-adjusted UVXY was ~$91k–$107k/share) can leave much of the 95%
undeployed — see caveats.

There is no trend filter, no volatility filter, and no limit on how often it
can re-enter: after an exit, the next daily bar can trigger a fresh entry if
RSI is still below the threshold.

## Exit rules (checked in this exact priority order)

While invested, each daily bar the code checks these in order and exits on
the **first** one that matches, liquidating the whole position:

1. **Take-profit:** gain vs `entry_price` ≥ `take_profit_pct`
   (sweep values: 5%, 10%, 20%).
2. **Stop-loss:** loss vs `entry_price` ≥ `stop_loss_pct` (10% throughout
   the sweep).
3. **RSI exit:** RSI(2) rises above `exit_rsi` (70 throughout) — momentum
   has recovered, snap-back presumably done.
4. **Max hold:** held ≥ `max_hold_days` (10 throughout). Note the code
   counts **calendar days**, not trading days, so 10 calendar days is
   roughly 7 trading days.

Because exits are only checked at the daily close, none of these are
intraday orders: a position can gap straight past the take-profit or stop
overnight, and the realised exit can be well beyond the threshold in either
direction. The −10% stop is a daily-close check, **not** a guaranteed
maximum loss per trade.

In practice the RSI>70 exit fires first on most trades, which is why raising
the take-profit from 5% to 20% changed returns a lot (it let the biggest
winners run) while trade count stayed identical.

## Parameters

| Parameter | Default | Swept values | Meaning |
|---|---|---|---|
| `symbol` | VXX | VXX, VIXY, UVXY, SVXY, SPY | Traded instrument |
| `rsi_period` | 2 | 2 (not yet swept) | RSI lookback, days |
| `entry_rsi` | 10 | 5, 10, 15 | Buy when RSI below this |
| `exit_rsi` | 70 | 70 | Sell when RSI above this |
| `take_profit_pct` | 10 | 5, 10, 20 | Profit target, % |
| `stop_loss_pct` | 10 | 10 (not yet swept) | Stop-loss, % |
| `max_hold_days` | 10 | 10 (not yet swept) | Time exit, calendar days |
| `start_year` / `end_year` | 2019 / 2025 | — | Backtest window |

Fixed in code (not parameters): $100,000 cash, 95% position size, SPY
benchmark, daily resolution, Wilders RSI.

## Fees, slippage, and their limits

- The code sets **no explicit fee or slippage model**, so QuantConnect's
  defaults apply. Recorded fees per run are in the database (roughly
  $100–$1,050 over 7 years depending on symbol and trade count).
- **Not modelled realistically:** bid/ask spread (meaningful in vol ETPs,
  especially in panics — exactly when this strategy trades), market-order
  slippage, and intraday price path. Daily bars cannot see whether the stop
  or the target was touched first inside a day.
- Long-only, so no stock-borrow cost or availability issues.
- Treat all returns as **upper bounds**; live trading would pay spread and
  slippage on every one of the 80–289 orders per run.

## What the sweep showed (9 verified full-window runs)

All runs: $100,000, daily, 2019–2025, exit RSI>70, stop −10%, max hold
10 calendar days, 95% sizing, SPY benchmark. Metrics verified in
QuantConnect (Overview + Orders). Profit factor was not captured in the
first pass and is `null` in the database until read from QuantConnect —
it is never estimated.

| Run | Symbol | Entry RSI< | Take-profit | Total return | CAGR | Max DD | Sharpe | Final equity | Orders |
|---|---|---|---|---|---|---|---|---|---|
| Baseline pilot | VXX | 10 | 10% | −1.549% | −0.223% | 38.4% | −0.028 | $98,450.75 | 241 |
| Variant 2 | VXX | 15 | 10% | −74.531% | −17.738% | 75.2% | −0.515 | $25,468.71 | 289 |
| Variant 3 | VXX | 5 | 10% | +38.668% | +4.778% | 46.4% | 0.107 | $138,668.13 | 143 |
| Variant 4 | VXX | 5 | 5% | +23.136% | +3.016% | 46.4% | 0.030 | $123,136.25 | 143 |
| Variant 5 | VXX | 5 | 20% | +56.499% | +6.603% | 46.4% | 0.182 | $156,499.12 | 143 |
| Variant 6 | VIXY | 5 | 20% | +75.252% | +8.339% | 41.4% | 0.249 | $175,252.14 | 151 |
| Variant 7 | UVXY | 5 | 20% | +82.713% | +8.986% | 50.5% | 0.259 | $182,713.48 | 149 |
| Variant 8 (inverse) | SVXY | 5 | 20% | −20.126% | −3.157% | 53.9% | −0.271 | $79,874.00 | 84 |
| Variant 9 (control) | SPY | 5 | 20% | +40.716% | +4.997% | 8.1% | 0.117 | $140,715.67 | 80 |

Reading of the table:

- **Entry threshold dominates.** At take-profit 10%, entry 5/10/15 gave
  +38.7% / −1.5% / −74.5%. Buying "a bit oversold" (RSI<15) repeatedly
  catches a decaying ETP on the way down; only extreme oversold readings
  (RSI<5) worked in this window.
- **Wider take-profit helped** at entry 5 (TP5 +23.1% < TP10 +38.7% <
  TP20 +56.5%) with identical trade count and drawdown, because the RSI
  exit closes most trades before the target matters.
- **Long-vol symbols agreed** (VXX/VIXY/UVXY all positive at entry5/TP20),
  and the inverse symbol (SVXY) lost money at identical settings despite a
  69% win rate — direction of vol exposure is doing the work, the rules are
  not symbol-agnostic.
- **The SPY control** made +40.7% with only 8.1% drawdown, but SPY
  buy-and-hold gained roughly +170% over the same window (chart-axis
  estimate, not an exact statistic), so on SPY the rules badly lagged just
  holding.

## Honest caveats

- **Entry sensitivity cliff.** A result that flips from +38.7% to −74.5% by
  moving one threshold from 5 to 15 is a classic overfitting warning. Entry
  5 is a lead, not a proven optimum; the neighbourhood (e.g. 3 and 7) and a
  holdout period have not been tested yet.
- **Drawdowns are brutal.** Every long-vol variant drew down 41–51% peak to
  trough for Sharpe ratios of only 0.18–0.26. The final numbers required
  sitting through roughly halving the account.
- **One window, correlated symbols.** 2019–2025 contains COVID, the 2022
  bear market, and long calm stretches. VXX/VIXY/UVXY in the same window are
  not independent evidence, and picking the best of 9 runs after the fact
  inflates expectations (selection bias).
- **Open position at the end.** Most long-vol runs ended still invested, so
  final equity includes an unrealised position marked at the last price.
- **UVXY sizing artefact.** Early split-adjusted UVXY prices (~$91k–$107k
  per share) meant 1-share fills and the 95% sizing could not fully deploy
  early in the window; its +82.7% is not cleanly comparable.
- **Equity curves: replica vs QuantConnect.** Curves shown on the site are
  labelled by source. A *replica* curve is re-simulated locally from price
  data and these rules; it can differ from QuantConnect's own curve because
  of fill timing, fee model, and data adjustments. The metrics in the table
  above (and in `data/backtests.json`) are the QuantConnect-verified
  numbers and are authoritative; a replica curve is for shape, not for
  quoting returns.
- **Costs are understated** (spread/slippage, see above), and vol ETPs
  themselves can be restructured, reverse-split, or terminated — none of
  which a backtest prices in.

## Status / next validation steps

Planned, not yet run: entry neighbourhood (3, 7), stop-loss sweep,
sub-period split (e.g. 2019–2022 vs 2023–2025) as a holdout check, and the
remaining vol symbols (UVIX, VIXM, VXZ, SVIX, SVOL). Until those are done,
treat entry5/TP20 as an interesting hypothesis, not an edge.
