// Price-gap bot for ATOM/USDC: keeps Slipway's book in line with the outside price.
//
// ATOM trades on dozens of exchanges. When Slipway's book drifts away from that price,
// this bot (1) takes the cheap side once the gap beats fees plus a margin, and (2) leaves
// resting quotes around the outside price, so the book is deep where it should be.
// Resting orders cost no network fee on Slipway; fills count as maker volume.
//
//   node slipway-practice.mjs new-key
//   SLIPWAY_ACCESS_CODE=your-code node example-arb.mjs
//
// Outside price: TraderMarketCap (free, no key), a median of many exchanges.
// On the real exchange you would hedge each fill elsewhere (Osmosis, a centralized
// exchange) to stay flat; on practice the bot just holds what it buys.
// It's a starting point, not a strategy: change the sizes, edges and market.

import { SlipwayBot, Reference } from './slipway-practice.mjs';

const MARKET = 1;           // 1 = ATOM/USDC (SLIP has no outside price until it is listed)
const TAKER_FEE = 0.0004;   // 0.04% taker fee
const TAKE_EDGE = 0.004;    // take only when the gap is fees + 0.4% or more
const TAKE_SIZE = 5;        // ATOM per take
const QUOTE_SPREAD = 0.003; // resting quotes 0.3% each side of the outside price
const QUOTE_SIZE = '10';    // ATOM per resting quote
const EVERY_MS = 15000;

const bot = new SlipwayBot({ keyFile: 'bot-key.json' });
const tmc = new Reference();
console.log('address', bot.address);
if (!(await bot.balances()).length) console.log('faucet', await bot.practiceFaucet().catch(e => e.message));

const best = (levels, pick) => (levels || []).reduce((b, l) => (b == null ? Number(l.price) : pick(b, Number(l.price))), null);

async function step() {
  const open = (await bot.orders(MARKET)).map(o => o.id);
  const fair = await tmc.fair(MARKET);
  if (!fair || !(await tmc.usdcOk())) {
    if (open.length) await bot.batch({ cancel: open });
    return console.log('no fresh outside price (or USDC off $1): standing aside');
  }
  const book = await bot.book(MARKET);
  const ask = best(book.asks, Math.min), bid = best(book.bids, Math.max);
  const need = TAKER_FEE + TAKE_EDGE;

  // 1. Take the cheap side when the gap pays for itself.
  if (ask && ask < fair * (1 - need)) {
    const r = await bot.place({ market: MARKET, side: 'buy', price: ask.toFixed(4), quantity: String(TAKE_SIZE), immediate: true });
    console.log(`buy ${TAKE_SIZE} at ${ask} (outside ${fair.toFixed(4)}, ${((1 - ask / fair) * 100).toFixed(2)}% under)`, r.code ? 'error: ' + (r.log || r.code) : 'sent');
  } else if (bid && bid > fair * (1 + need)) {
    const r = await bot.place({ market: MARKET, side: 'sell', price: bid.toFixed(4), quantity: String(TAKE_SIZE), immediate: true });
    console.log(`sell ${TAKE_SIZE} at ${bid} (outside ${fair.toFixed(4)}, ${((bid / fair - 1) * 100).toFixed(2)}% over)`, r.code ? 'error: ' + (r.log || r.code) : 'sent');
  }

  // 2. Rest quotes around the outside price (free to place and move).
  const r = await bot.batch({
    cancel: open,
    place: [
      { market: MARKET, side: 'buy', price: (fair * (1 - QUOTE_SPREAD)).toFixed(4), quantity: QUOTE_SIZE },
      { market: MARKET, side: 'sell', price: (fair * (1 + QUOTE_SPREAD)).toFixed(4), quantity: QUOTE_SIZE },
    ],
  });
  console.log(new Date().toISOString(), `outside ${fair.toFixed(4)} book ${bid ?? '-'} / ${ask ?? '-'}`, r.code ? 'quote error: ' + (r.log || r.code) : 'quoted');
}

for (;;) {
  await step().catch(e => console.log('error:', e.message));
  await new Promise(res => setTimeout(res, EVERY_MS));
}
