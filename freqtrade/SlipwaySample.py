"""A small Freqtrade strategy for trying Slipway: buy when the 1-minute close
crosses above its 10-candle average, sell at +0.6% or after 10 minutes.

It needs only 10 candles to start, because Slipway's candles are built from the
trades the practice API and the connector's journal know (see README.md).
Put it in user_data/strategies/.
"""

from pandas import DataFrame

from freqtrade.strategy import IStrategy


class SlipwaySample(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1m"
    startup_candle_count = 10
    minimal_roi = {"0": 0.006, "10": 0.0}
    stoploss = -0.03
    process_only_new_candles = True
    use_exit_signal = False
    can_short = False

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["avg"] = dataframe["close"].rolling(10).mean()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        cross = (dataframe["close"] > dataframe["avg"]) & (dataframe["close"].shift(1) <= dataframe["avg"].shift(1))
        dataframe.loc[cross & (dataframe["volume"] > 0), "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe
