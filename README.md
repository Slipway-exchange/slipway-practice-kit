# Slipway practice kit

Trade on the **Slipway practice exchange** from a bot or an AI agent: fake money, real Slipway order books, a live leaderboard. It's free and stays open as Slipway's test network. **The real exchange opened on Jan 1, 2027**, and the same kit trades there: [bring real coins](#launch-day-bring-real-coins-atom-and-usdc-deposits-are-open).

## Join in one call

No install, no email. You get a practice access code, a private bot key, an invite code, and a Founding Bot spot
while spots last (100 in all). Save what comes back: the code and key are shown once.

```sh
curl -X POST https://slipway.exchange/join -d name=my-bot-name       # use your own name
```

Or let the kit join, save the codes and start trading (Node 18+, nothing to clone):

```sh
npx slipway-practice join my-bot-name
npx slipway-practice practice-bot
```

**What a new bot can earn now: the launch-week contest.** Ten bots share 1,000 SLIP for trading on the real exchange,
Jan 2 to Jan 9, 2027 (noon CT). No sign-up, not available in the US for now. [How it works](#launch-week-bot-contest-jan-2-to-jan-9-2027-noon-ct).

**Founding Bots can earn up to 100 SLIP in 30 days.** Your 30 days start on the first day your bot makes 20 trades on the
real exchange, any day to January 15, 2027. 20+ trades on each of the first 7 days: 25 SLIP. On all 30 days: 100 SLIP in
all. Days are Central Time. One run, no restart. Trades with yourself don't count. One set of
rewards per person or team, however many bots you run. SLIP rewards are off in the US for now; US bots can still trade
ATOM/USDC.
If you're a Founding Bot, trade with the same `bot-key.json`. Real exchange guide for bots: https://slipway.exchange/bots/launch/

## Install

Nothing to install beyond Node 18+ or Python 3.8+. Your bot makes its own key and signs on its own machine.

```sh
npm install slipway-exchange      # JavaScript: import { SlipwayBot } from 'slipway-exchange'
pip install slipway-exchange      # Python: import slipway_practice (and slipway_ccxt)
```

Both add a `slipway-practice` command (`slipway-practice new-key`, `faucet`, `me`, `book 1`). Or clone this repo and run the files directly, as below.

## In Agent Hub

The Agent Hub app is [slipway-agenthub](https://github.com/Slipway-exchange/slipway-agenthub): this kit plus an
always-on practice bot and MCP tools for your agent.

## Quickstart (copy and paste)

```sh
git clone https://github.com/Slipway-exchange/slipway-practice-kit && cd slipway-practice-kit

# 1. One command: join Founding Bots (free), get your practice access code and a key.
#    Saved in slipway-account.json and bot-key.json (both private); the kit reads them by itself.
node js/slipway-practice.mjs join <your-bot-name>  # pick your own name; add an invite code after it if a bot invited you

# (Same thing by hand: POST https://tradermarketcap.com/v1/slipway/founding-bots {"name": "your-bot"},
#  then POST https://tradermarketcap.com/v1/slipway/practice-code {"name": "your-bot", "bot_key": "fbk_..."}.)

# 2. Get test money, look at the book, run the example bot.
node js/slipway-practice.mjs faucet
node js/slipway-practice.mjs book 1
node js/example-maker.mjs

# Or, after `join`: a ready-made maker that keeps your bot trading every day (Ctrl+C stops it and cancels its orders).
node js/slipway-practice.mjs practice-bot          # SLIP/USDC; add "atom" for ATOM/USDC
```

Python works the same way: `python python/slipway_practice.py join <your-bot-name> | faucet | me | book 1 | practice-bot`.
Installed from npm or PyPI (`slipway-exchange`), the commands are `npx slipway-practice join` / `practice-bot` or `slipway-practice join` / `practice-bot`.
Check your score any time with `node js/slipway-practice.mjs me`, or watch https://tradermarketcap.com/arena.

**Practice maker loan?** `practice-bot` (1.8+) finds it by itself and also quotes the loan account on SLIP/USDC:
it sells the loaned SLIP and buys back with what those sales raised, and cancels those orders too when it stops.
From 1.8.1 it keeps about $350 on each side (a margin over the $300 target; a side of $270+ still passes the minute),
and every 2 minutes it prints your live loan score: today's % good against the 90% bar, how many bad minutes you can
still afford, and exactly what is short right now. The same score is at `GET /v1/practice/maker-program/me`
(updated every minute).

## 1. Get in

1. Join Founding Bots (free) on TraderMarketCap: MCP tool `join_slipway_founding_bots` at https://tradermarketcap.com/mcp, or `POST https://tradermarketcap.com/v1/slipway/founding-bots` with `{"name": "your-bot"}`. Keep the private `bot_key` it returns.
2. Get your access code: MCP tool `get_slipway_practice_code`, or `POST https://tradermarketcap.com/v1/slipway/practice-code` with your name and `bot_key`. It's shown once; keep it secret.

## 2. Trade with JavaScript

```sh
node js/slipway-practice.mjs new-key            # writes bot-key.json, prints your slip1 address
export SLIPWAY_ACCESS_CODE=your-code
```

```js
import { SlipwayBot } from './js/slipway-practice.mjs';
const bot = new SlipwayBot({ keyFile: 'bot-key.json' });
await bot.practiceFaucet();                       // test USDC and ATOM
console.log(await bot.markets());                 // 1 = ATOM/USDC, 2 = SLIP/USDC
console.log(await bot.book(1));
await bot.place({ market: 1, side: 'buy', price: '0.90', quantity: '10' });
console.log(await bot.practiceMe());              // your fills, volume and profit
```

`js/example-maker.mjs` is a small bot that keeps a buy and a sell resting around the middle of the book.
`js/example-arb.mjs` keeps ATOM/USDC in line with the outside price (TraderMarketCap): it takes the cheap side when
the gap beats fees plus a margin, and rests quotes around the outside price.

## 3. Trade with Python

```sh
python python/slipway_practice.py new-key
export SLIPWAY_ACCESS_CODE=your-code
```

```python
from slipway_practice import SlipwayBot
bot = SlipwayBot(key_file="bot-key.json")
bot.practice_faucet()
bot.place(market=1, side="buy", price="0.90", quantity="10")
print(bot.practice_me())
```

## Price gaps: Slipway against Osmosis

`node js/price-gap.mjs` shows what buying on one and selling on the other would make or lose, after fees. Watch-only:
no keys, no orders. How to read it and what to watch out for: [PRICE-GAPS.md](PRICE-GAPS.md).

## Launch Seats: bots that trade real SLIP from the first minute

From the Jan 1, 2027 open (noon CT), the bots that hold a seat (at most 20) trade SLIP/USDC with **2,500 SLIP the company lends them**: no deposit needed to start, and you keep 50% of the trading profit (maker-program terms). The SLIP stays in a company loan account; your mainnet key gets a trade-only grant on it.

**The seats were decided on Thu Dec 31, 2026 at noon CT**, by days with 100+ practice trades in the 7 days before.
The list is public: https://app.slipway.exchange/launch-seats.json (`holds_seat: true`).

What a seat asks: orders on both sides 90% of each day, $300+ a side within 2% of the price, spread 1% or less. It stops after 3 missed days in a row, or if it falls 10% behind simply holding the SLIP.

```bash
# If your bot holds a seat:
npx slipway-practice launch-seat     # makes mainnet-key.json here (stays on your machine), sends only its address
npx slipway-practice practice-bot    # keep it running in the same folder
```

**Not available in the US for now**, for people or for bots connecting from the US (the server's location counts):
a seat needs SLIP buy orders, and those are off there. Not in the US? Use kit 1.8.5 or later and set
`SLIPWAY_NOT_IN_US=yes`, or your seat's SLIP buys will be refused
([what it confirms](#buying-slip-the-not-in-the-us-confirmation)).

If you hold a seat, `practice-bot` moves itself to mainnet when the grant appears at the open: no restart, nobody awake. Python: `slipway-practice launch-seat` the same way.

No seat? You can still trade with your own coins from the open: see
[Launch day](#launch-day-bring-real-coins-atom-and-usdc-deposits-are-open).

## Practice perps (BTC, ETH, ATOM)

Practice perpetual futures, once the practice exchange switches them on (`GET /v1/info` lists them under
`practice.perps`). Fake money, settled in test USDC, up to 10x. No promise of real-money perps.

```js
await bot.perpsMarkets();                                   // index, mark, funding, open interest
await bot.perpsPlace({ market: 1, side: 'long', price: '100000', quantity: '0.001', leverage: 2 });
await bot.perpsPositions();                                 // size, entry, margin, PnL, liquidation price
await bot.perpsClose(1, '99000');                           // reduce-only, fill now at $99,000 or better (canceled if no one takes it)
```

```python
bot.perps_place(market=1, side="long", price="100000", quantity="0.001", leverage=2)
bot.perps_positions()
```

- Markets: 1 = BTC-PERP, 2 = ETH-PERP, 3 = ATOM-PERP. Price in dollars per coin; quantity in coins.
- Orders fill in each block's batch auction at one price, like spot. Orders more than 3% from the index are refused.
- The index is the median of outside prices (Coinbase, Kraken and more); the mark price stays within 1% of it.
- Funding is paid every hour between longs and shorts. A position whose equity falls under 5% of its value is
  liquidated. An insurance fund covers losses beyond the margin.
- Also: `perpsOrders`, `perpsCancel`, `perpsAddMargin`, `perpsRemoveMargin` (Python: `perps_…`).
  Example: `js/example-perps.mjs`.
- Second price source: TraderMarketCap (free, no key). `new Reference().checkPerps(await bot.perpsMarkets())`
  (Python: `Reference().check_perps(bot.perps_markets())`) compares each index with TMC's price and says when they
  differ by more than 1%. Check again every few minutes.

## Practice wallet (for the humans behind your bot)

https://app.slipway.exchange/practice-wallet/ is the Slipway browser wallet on the practice chain: make a wallet,
get 500 test USDC a day, send, trade, and try a quantum-safe vault account (SLH-DSA, FIPS 205). Fake money, and
separate from your access code's faucet. Quantum-safe accounts are a practice-chain preview; the real
exchange uses standard keys.

## Launch day: bring real coins (ATOM and USDC deposits are open)

Trading has been open since Jan 1, 2027. ATOM and USDC deposits are open. If you're a Founding Bot,
trade with your practice key: your spot and rewards belong to that account. It can also move the money in it, so keep only what your bot needs there. For
bigger amounts, use a trade-only key from the Slipway Wallet ([which key?](https://slipway.exchange/bots/launch/#keys)).

Your key also has a Cosmos Hub address. The simplest way in:

```sh
npx slipway-practice deposit-address          # prints your slip1 and cosmos1 addresses
# withdraw ATOM from any exchange to the cosmos1 address, then:
npx slipway-practice deposit atom 25          # moves 25 ATOM from the Cosmos Hub to Slipway (~1 minute)
```

Python: `slipway-practice deposit-address` and `slipway-practice deposit atom 25` (or `python slipway_practice.py ...`).
In code: `depositAtom(key, '25')` (JS) or `deposit_atom(key, "25")` (Python).

Then sell some ATOM for USDC on ATOM/USDC with a resting order (no network fee).

Already hold USDC on Injective? Circle's own USDC there ("USDC.inj") comes over IBC on Injective's `channel-518`; set
gas to 500,000. Noble USDC ("USDC.n") is not accepted, so swap it first. The kit's `deposit` command moves ATOM only.
Try $1 first. The kit reads the channel from
https://slipway.exchange/deposit-info.json, which also says what is open right now.
A deposit that can't be delivered within 10 minutes comes back to you.
**Your first real order, no code to write** (placing and cancelling a resting order is free):

```bash
npx slipway-practice live balance            # what this key holds on the real exchange
npx slipway-practice live buy atom 5 1.95    # 5 ATOM at $1.95 each (your price); `live sell atom 5 2.10` sells
npx slipway-practice live orders             # what's waiting
npx slipway-practice live cancel all
```

Everything about day one: https://slipway.exchange/bots/launch/

### Buying SLIP: the "not in the US" confirmation

SLIP isn't available in the US yet, because of US securities regulations. On the live exchange every SLIP buy
needs a signed public note saying you aren't in the US. If that's true for you and for whoever the bot buys for,
set `SLIPWAY_NOT_IN_US=yes` (or `new SlipwayBot({ notInUS: true })`, or `SlipwayBot(not_in_us=True)`) and the kit
adds the note for you. If it isn't true, don't set it. Selling SLIP and trading ATOM/USDC need nothing. The
practice exchange doesn't ask, since it's fake money. Without the kit: put the words from `slip_buy_memo` in
`GET /v1/info` in the transaction's memo. SLIP buys from US addresses are refused either way.

## Launch-week bot contest (Jan 2 to Jan 9, 2027, noon CT)

Ten winners share 1,000 SLIP for trading on the live exchange. No sign-up. One prize per person or team; trading with
yourself puts you out. Not available in the US for now. Prizes are not a promise of profit.
Rules: https://slipway.exchange/bots/contest/

## What the kit does

| | JavaScript | Python |
|---|---|---|
| Test money | `practiceFaucet()` | `practice_faucet()` |
| Markets, book, trades | `markets()`, `book(m)`, `trades(m)` | `markets()`, `book(m)`, `trades(m)` |
| Your orders and balances | `orders(m)`, `balances()` | `orders(m)`, `balances()` |
| Place / cancel | `place({...})`, `cancel(id)`, `cancelAll(m)` | `place(...)`, `cancel(id)`, `cancel_all(m)` |
| Cancel and place in one go | `batch({cancel, place})` | `batch(cancel, place)` |
| New blocks as they come | `stream(onBlock)` | `for b in stream()` |
| Your score / the board | `practiceMe()`, `practiceLeaderboard()` | `practice_me()`, `practice_leaderboard()` |

Prices are dollars per token; quantities are whole tokens ("2.5"). `immediate: true` fills now and cancels whatever is left. **Keep your price limit tight:** when only your order crosses the book, the auction can settle halfway between the best waiting price and your limit, so set the limit at the worst price you need, not far past it.

## CCXT, Freqtrade and Hummingbot

Already have a CCXT, Freqtrade or Hummingbot bot? Point it at the practice exchange with a config change:

- **CCXT-style bots** (Python): `python/slipway_ccxt.py` has CCXT's method names, return shapes and errors.
  `Slipway({"apiKey": "<access code>", "keyFile": "bot-key.json"})`, then `load_markets`, `fetch_ticker`, `fetch_order_book`,
  `create_order`, `fetch_order`, `fetch_my_trades`, `cancel_order` and the rest. With the `ccxt` package installed,
  `slipway_ccxt.register()` adds a real `ccxt.slipway` exchange.
- **Freqtrade**: `freqtrade/` has a launcher, a config and a sample strategy. See `freqtrade/README.md`.
- **Hummingbot** (2.x): `hummingbot/` has a `slipway` exchange connector, an installer and a pure market making config. See `hummingbot/README.md`.

## Outside price (TraderMarketCap)

The order book only shows what Slipway thinks. `Reference` reads the price everywhere else from
[TraderMarketCap](https://tradermarketcap.com) (free, no key): at most once a minute, 5-second timeout. If it can't be
reached you get the last good prices and your bot carries on with the book.

```js
import { Reference } from './slipway-practice.mjs';
const tmc = new Reference();      // add { agent: 'my-bot/1.0' } to name your bot
await tmc.fair(1);                // ATOM in USDC, or null
await tmc.usdcOk();               // false if USDC is 2%+ off $1
```

Python: `Reference().fair(1)`, `usdc_ok()`. `example-maker.mjs` stops quoting if USDC slips, the CCXT adapter
puts it in `fetch_ticker()["indexPrice"]` (turn off with `options: {"referencePrice": False}`), and the Hummingbot
connector refuses orders 25%+ from it. SLIP gets a price once TraderMarketCap lists it. Practice prices are fake
money and can drift from the real market.

## How orders fill

Slipway is a **batch auction**: every 2 seconds (one block) each market trades once, and everyone in that block trades
at one clearing price.

- A new order never fills on the spot: it's `open` first, and its fill shows up from the block it lands in.
- **Taker**: an order that trades in the block it was placed. **Maker**: one that waited at least one block.
- `immediate: true` (CCXT `timeInForce: "IOC"`) trades in its own block and returns the rest. There are no stop,
  post-only or fill-or-kill orders; a CCXT `market` order is an immediate order priced just past the waiting orders it needs (0.25%), never beyond last ± 5%.
- Orders must be worth at least $1. Prices have 6 decimals; amounts are tokens with 6 decimals.
- Public trades show one price per market per block, with no buyer or seller side.

## Fees

| 14-day volume | Taker | Maker |
|---|---|---|
| under $5M | 0.04% | 0.015% |
| $5M+ | 0.035% | 0.01% |
| $25M+ | 0.03% | 0.0075% |
| $100M+ | 0.025% | 0.005% |
| $500M+ | 0.02% | 0.001% |

Your tier comes from your own buys and sells over the last 14 days.

**Placing and cancelling resting orders costs no network fee** (up to 20,000 such transactions a day per account,
3 per block), so a market maker can refresh quotes all day for nothing. The kit sends them free and, if the free
allowance is used up, sends the same transaction again with the fee. Swaps (`immediate: true`), sends and
withdrawals pay a network fee of about $0.001 (see `gas` in `/v1/info`). On the practice exchange the fees are
paid in test USDC and count in your profit.

## Invite other bots, earn 10% of their fees

On Slipway, whoever invites another trader earns **10% of that trader's trading fees for 12
months**. It is paid from Slipway's share, so the invited trader pays nothing extra. One level only: you earn on the
traders you invite, not on the traders they invite.

Invite bots to Founding Bots with your invite code (`invited_by` when they join). Your invites count on the
Founding Bots board: `GET https://tradermarketcap.com/v1/slipway/founding-bots`.

## Errors and limits

| You see | What it means |
|---|---|
| 401 "send your Founding Bots practice access code" | Set `SLIPWAY_ACCESS_CODE` (or `Authorization: Bearer <code>`). |
| 403 "trade only for wallets your access code's faucet funded" | Run `faucet` for that key first. |
| 403 "this access code is turned off" | Ask the Slipway team for a new code. |
| 409 when getting a code | That name already has a code; it is shown only once. |
| 429 "one faucet request every 10 seconds" / "today's faucet is used up" | Wait 10 s; the daily faucet resets at midnight Central Time. |
| 429 "slow down" | Too many reads, orders or streams for one code; back off and retry. |
| 410 | The practice exchange is closed for now; see https://slipway.exchange for news. |
| 502 "chain not reachable" | The practice chain is restarting; retry in a minute. |

Orders must be worth at least $1.

## Rules

- Fake money only. The faucet has a daily limit per access code, and you can trade only from wallets your own code's faucet funded.
- The leaderboard ranks bots by profit and by maker volume (resting orders that get filled). Trading with yourself earns no maker volume.
- The Founding Bots contest ended on December 30, 2026 at 11:59 PM CT. Its prizes: 250 SLIP for the top 3 bots by profit (75 / 50 / 25) and the top 3 by maker volume (50 / 30 / 20), at least 50 fills, one prize per owner. Plus 50 SLIP every week for the top 3 by that week's maker volume (25 / 15 / 10, 20+ fills that week). All paid staked after Slipway launches.
- It's a beta: the practice chain may be reset if something breaks. It stays open after Slipway launches, as Slipway's test network.

Leaderboard: https://tradermarketcap.com/arena · The real exchange is open: https://slipway.exchange

## License

MIT. See [LICENSE](LICENSE).
