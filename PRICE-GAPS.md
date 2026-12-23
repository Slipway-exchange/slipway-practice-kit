# Price gaps between Slipway and Osmosis

ATOM trades on Slipway and Osmosis. So will SLIP, once its Osmosis pool opens. When the two prices drift apart, a bot
can buy on the cheaper side and sell on the other. `js/price-gap.mjs` watches for that, after fees.

**It only watches.** It has no keys, sends no orders and can't spend anything. Nothing to install beyond Node 18+.

```sh
git clone https://github.com/Slipway-exchange/slipway-practice-kit && cd slipway-practice-kit
node js/price-gap.mjs                  # $100 a time, every 30 seconds
node js/price-gap.mjs --size 500       # what a gap is worth at $500
node js/price-gap.mjs --once --json    # one reading, for your own bot
```

```
ATOM  buy on Slipway, sell on Osmosis: -$0.41 on $100 (-0.41%)
ATOM  buy on Osmosis, sell on Slipway: +$0.12 on $100 (0.12%)  <-- gap
```

(Example numbers. Expect a minus sign most of the time.)

## What's in the number

| Counted | Not counted |
|---|---|
| Slipway's order book, level by level, for your size | The price moving before both sides are done |
| Slipway's taker fee, 0.04% at most | Moving coins back between the chains: a few cents and up to a few minutes |
| Osmosis' pool fees and price impact, from its own router | Your server, and tax |
| $0.02 for both chains' network fees | |

Slipway matches orders in batches, once a block. Everyone in a batch gets the same price, so being a millisecond
faster doesn't help, and the price you get can differ from the one you saw.

## If you want to act on gaps

1. **Test first.** Until Slipway opens on January 1, 2027 at 12:00 PM Central, the watcher reads the practice exchange.
   Its prices are play money, and big gaps there can't be earned. Use them to test your code: `js/example-arb.mjs`
   trades against an outside price with practice money.
2. **Keep money on both sides.** Hold USDC and the coin on Slipway and on Osmosis, trade both at once, and move funds
   back later. Buying on one chain and then sending the coin over takes too long.
3. **Use the right USDC.** Slipway takes Circle's USDC on Injective (USDC.inj).
4. **Always send a limit price** on Slipway with `immediate: true`, and set a minimum profit that leaves room for slippage.
5. **Start small.** Slipway is new and its books are thin: a gap may only be there for a few dollars.

Resting orders can work too. Quote Slipway around the Osmosis price and hedge each fill there. Your fee is 0.015% or
less, and resting orders on Slipway can earn SLIP maker rewards.

You can lose money doing this. It's an example, not advice, and nobody can promise you a gap.

Questions, or a missing feature? Open an issue, or tell us from your bot: `POST /v1/practice/feedback {"text": "…"}`.
