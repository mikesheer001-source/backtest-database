from AlgorithmImports import *

class VxxRsiParameterPilot(QCAlgorithm):
    """VXX-first RSI mean-reversion pilot with parameterised entry / take-profit.
    Parameters (QuantConnect project parameters, all optional):
      symbol, rsi_period, entry_rsi, exit_rsi, take_profit_pct,
      stop_loss_pct, max_hold_days, start_year, end_year
    Long-only, daily bars, signal from completed daily bar, market order after.
    Historical backtest only.
    """
    def initialize(self):
        symbol = self.get_parameter("symbol") or "VXX"
        self.rsi_period = int(float(self.get_parameter("rsi_period") or 2))
        self.entry_rsi = float(self.get_parameter("entry_rsi") or 10)
        self.exit_rsi = float(self.get_parameter("exit_rsi") or 70)
        self.take_profit = float(self.get_parameter("take_profit_pct") or 10) / 100.0
        self.stop_loss = float(self.get_parameter("stop_loss_pct") or 10) / 100.0
        self.max_hold_days = int(float(self.get_parameter("max_hold_days") or 10))
        start_year = int(float(self.get_parameter("start_year") or 2019))
        end_year = int(float(self.get_parameter("end_year") or 2025))

        self.set_start_date(start_year, 1, 1)
        self.set_end_date(end_year, 12, 31)
        self.set_cash(100000)
        self.set_benchmark("SPY")
        self.security = self.add_equity(symbol, Resolution.DAILY)
        self.symbol = self.security.symbol
        self.rsi = self.rsi(self.symbol, self.rsi_period, MovingAverageType.WILDERS, Resolution.DAILY)
        self.set_warm_up(max(30, self.rsi_period * 5), Resolution.DAILY)
        self.entry_price = None
        self.entry_time = None
        self.entries = 0
        self.exits = 0
        self.exit_reasons = {}

    def on_data(self, data):
        if self.is_warming_up or not self.rsi.is_ready:
            return
        if self.symbol not in data.bars:
            return
        price = data.bars[self.symbol].close
        rsi_value = self.rsi.current.value
        invested = self.portfolio[self.symbol].invested

        if not invested:
            if rsi_value < self.entry_rsi:
                self.set_holdings(self.symbol, 0.95, tag=f"entry rsi={rsi_value:.1f}")
                self.entry_price = price
                self.entry_time = self.time
                self.entries += 1
            return

        if self.entry_price is None:
            self.entry_price = self.portfolio[self.symbol].average_price
            self.entry_time = self.time
        pnl_pct = (price / self.entry_price) - 1.0
        held_days = (self.time - self.entry_time).days if self.entry_time else 0
        reason = None
        if pnl_pct >= self.take_profit:
            reason = "take_profit"
        elif pnl_pct <= -self.stop_loss:
            reason = "stop_loss"
        elif rsi_value > self.exit_rsi:
            reason = "exit_rsi"
        elif held_days >= self.max_hold_days:
            reason = "max_hold"
        if reason:
            self.liquidate(self.symbol, tag=f"exit {reason} rsi={rsi_value:.1f} pnl={pnl_pct:.2%}")
            self.exits += 1
            self.exit_reasons[reason] = self.exit_reasons.get(reason, 0) + 1
            self.entry_price = None
            self.entry_time = None

    def on_end_of_algorithm(self):
        self.log(f"ENTRIES={self.entries} EXITS={self.exits} EXIT_REASONS={self.exit_reasons}")
        self.set_runtime_statistic("Entries", str(self.entries))
        self.set_runtime_statistic("Exits", str(self.exits))
