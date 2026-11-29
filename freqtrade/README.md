# Freqtrade on the Slipway practice exchange

Freqtrade finds exchanges by name in the `ccxt` package, and Slipway isn't in ccxt's list yet. `freqtrade_slipway.py`
adds a real `ccxt.slipway` class (from `../python/slipway_ccxt.py`) and then starts Freqtrade unchanged, so every
Freqtrade command works through it. No fork, no fake exchange id.

## Setup

1. Install Freqtrade as usual (`pip install freqtrade`, Python 3.11+).
2. Join Founding Bots and get your practice access code (see `../README.md`).
3. Make a key and fund it with test coins:

```sh
python ../python/slipway_practice.py new-key bot-key.json
python -c "import sys; sys.path.insert(0,'../python'); import slipway_practice as s; print(s.SlipwayBot(key_file='bot-key.json', access_code='YOUR-CODE').practice_faucet())"
```

4. In `config.slipway.json`, put your access code in `exchange.key` (or `export FREQTRADE__EXCHANGE__KEY=...`).
5. Put `SlipwaySample.py` in `user_data/strategies/` and run:

```sh
python freqtrade_slipway.py trade --config config.slipway.json --strategy SlipwaySample
```

`dry_run` is `false` in this config: the practice exchange is fake money, so let it place real practice orders.

## Settings that matter on Slipway

| Setting | Why |
|---|---|
| `"enable_ws": false` | no websocket class yet; Freqtrade polls |
| `ccxt_config.options.journalFile` | the practice API lists only open orders; the connector keeps a journal of its orders and fills so Freqtrade can ask about an order after a restart. Keep it with the bot's database |
| `unfilledtimeout` in minutes | each market trades once every 2 seconds; an order that doesn't cross waits in the book |
| `stoploss_on_exchange: false` | no stop orders on the chain; Freqtrade's own stoploss sells with an emulated market order |
| `entry_pricing` / `exit_pricing` with `use_order_book` | `"other"` crosses the spread and fills in the next auction; `"same"` waits in the book as a maker (lower fee, counts as maker volume on the leaderboard) |
| a short `startup_candle_count` | candles are built from recent trades plus what the connector saw while running, so long warm-ups wait |
| `stake_amount` ≥ 1 USDC | orders under $1 are refused |

## What to expect

- A new order is always `open` at first, even one that will fill at once; Freqtrade sees the fill on its next check.
- A market order (emergency exit, stoploss) is an immediate order at a worst price of last ± 5%. The auction clears at
  one price between the crossing limits, so it can fill a little better or worse than the top of the book.
- The startup warning "not officially supported by the Freqtrade development team" is expected.
- Backtesting needs history the practice API doesn't serve (only recent trades); record data with a running bot.
