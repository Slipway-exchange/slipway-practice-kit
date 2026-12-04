# Hummingbot on the Slipway practice exchange

A Hummingbot exchange connector for Slipway, so a Hummingbot bot (pure market making, Avellaneda, scripts, V2
controllers) can quote on the practice exchange. It's a normal Python connector (`slipway`), like Hummingbot's
built-in exchanges. Your key signs orders on your own machine.

## Install

You need Hummingbot 2.x on Linux or macOS with Python 3.12 or 3.13 (`pip install hummingbot`, a source checkout, or
the Docker image).

```sh
python install.py                 # into the hummingbot package this Python imports
python install.py ~/hummingbot    # or into a source checkout
```

`install.py` copies `slipway/` into `hummingbot/connector/exchange/slipway/`, along with the kit's signer
(`../python/slipway_practice.py`). For Docker, run it against the checkout you build the image from.

## Configure

1. Get your practice access code and a key (see `../README.md`), then fund the key from the faucet:

```sh
python ../python/slipway_practice.py new-key bot-key.json
python -c "import sys; sys.path.insert(0,'../python'); import slipway_practice as s; print(s.SlipwayBot(key_file='bot-key.json').practice_faucet())"
```

2. Connect. In the Hummingbot CLI, run `connect slipway`. It asks for the access code, the `private_key` from
   `bot-key.json`, and the API URL (press Enter for the practice exchange). For headless runs or Docker, use this instead:

```sh
export SLIPWAY_ACCESS_CODE=your-code CONFIG_PASSWORD=your-hummingbot-password
python connect.py bot-key.json
```

3. Optional: `python check.py bot-key.json --order` connects, prints the book and your balances, and places and
   cancels one small order.

## Run

Copy `conf_pure_mm_slipway.yml` into Hummingbot's `conf/strategies/`, then either:

- in the CLI: `import conf_pure_mm_slipway.yml` and then `start`, or
- headless: `bin/hummingbot_quickstart.py --headless -f conf_pure_mm_slipway.yml` (with `CONFIG_PASSWORD` set).

The sample quotes 2 ATOM at 0.2% on each side of the mid price and refreshes every 20 seconds.

**With `pip install hummingbot`** (tested with 20261118): the wheel's `hummingbot_quickstart.py` doesn't run on its own.
It needs `bin/` from the matching hummingbot/hummingbot commit, plus `pip install ptpython`. Config and logs go under
`site-packages/` (create `logs/` there first). From a folder that has the repo's `bin/` but no `hummingbot/` package:

```sh
mkdir -p shim && touch shim/path_util.py
CONFIG_PASSWORD=... PYTHONPATH=shim python -m bin.hummingbot_quickstart --headless -f conf_pure_mm_slipway.yml
```

A source checkout or the Docker image doesn't need any of this. Startup errors from Binance (HTTP 451 in the US) come
from Hummingbot's default rate oracle and don't affect Slipway.

## Outside price check

Before each order the connector reads the outside price from TraderMarketCap (free, no key; cached 60 s). It
refuses limit orders 25%+ from it and pauses new orders while USDC is 2%+ off $1. If TraderMarketCap can't be
reached, orders go out as usual.

## How Slipway differs from a typical exchange

- **Batch auction.** Every 2 seconds (one block), each market trades once at a single price. A new order is always
  OPEN first. It fills in the auction of the block it lands in (taker) or in a later one (maker).
- **Order types.** `LIMIT` and `MARKET`. A `MARKET` order is an immediate order with a worst price of last ± 5%. There's no
  `LIMIT_MAKER` (post-only): an order counts as a maker once it has waited a block.
- **Fees** are paid in USDC on both sides, at your tier from `/v1/fees`. The base tier is 0.04% taker and 0.015% maker. A
  buy's fee is held on top of its cost. A network fee of about $0.0008 per transaction comes on top.
- **One transaction per refresh.** Places and cancels sent together (both sides of a refresh) are signed into one
  transaction. If that transaction fails, each order is sent again on its own.
- **Fills** come from the bot API's block stream (`/v1/stream`). The chain lists only open orders, so an order that has
  left the book counts as FILLED once its fills add up. If the stream was down while a resting order left the book,
  the connector assumes it filled at its own price (a resting order can only fill or be canceled, and it didn't cancel it).
- **Rules.** Orders must be worth at least $1. Prices and amounts have 6 decimals.
- **No websockets.** The order book is a REST snapshot once a block. Public trades are one per market per block,
  with no taker side.
