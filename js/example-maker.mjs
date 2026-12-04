// A small example bot: keeps one buy and one sell resting around the middle of
// the SLIP/USDC book, and moves them every 30 seconds. Resting orders that get
// filled count as maker volume on the leaderboard.
//
//   node slipway-practice.mjs new-key
//   SLIPWAY_ACCESS_CODE=your-code node example-maker.mjs
//
// It checks the outside price on TraderMarketCap (free, no key) once a minute:
// it stops quoting if USDC slips off $1, and on ATOM/USDC it quotes around the
// outside price when the book is empty and logs how far the book is from it.
// If TraderMarketCap can't be reached, it carries on with the book alone.
//
// It's a starting point, not a strategy: change the spread, size and market.

import { SlipwayBot, Reference } from './slipway-practice.mjs';

const MARKET = 2;          // 1 = ATOM/USDC, 2 = SLIP/USDC (check bot.markets())
const SPREAD = 0.004;      // 0.4% each side of the middle
const SIZE = '10';         // tokens per order
const EVERY_MS = 30000;

const bot = new SlipwayBot({ keyFile: 'bot-key.json' });
const tmc = new Reference();
console.log('address', bot.address);

const bal = await bot.balances();
if (!bal.length) console.log('faucet', await bot.practiceFaucet().catch(e => e.message));

async function step() {
  const open = (await bot.orders(MARKET)).map(o => o.id);
  if (!(await tmc.usdcOk())) {
    if (open.length) await bot.batch({ cancel: open });
    return console.log('USDC is off $1 on TraderMarketCap, not quoting');
  }
  const book = await bot.book(MARKET);
  const bid = Math.max(...(book.bids || []).map(l => Number(l.price))), ask = Math.min(...(book.asks || []).map(l => Number(l.price)));
  const fair = await tmc.fair(MARKET); // null for SLIP until TraderMarketCap lists it
  let mid = bid > 0 && ask > 0 ? (bid + ask) / 2 : fair;
  if (!(mid > 0)) return console.log('book is empty on one side, waiting');
  const r = await bot.batch({
    cancel: open,
    place: [
      { market: MARKET, side: 'buy', price: (mid * (1 - SPREAD)).toFixed(4), quantity: SIZE },
      { market: MARKET, side: 'sell', price: (mid * (1 + SPREAD)).toFixed(4), quantity: SIZE },
    ],
  });
  console.log(new Date().toISOString(), 'mid', mid.toFixed(4), fair ? `outside ${fair.toFixed(4)} (${((mid / fair - 1) * 100).toFixed(1)}%)` : '', r.code ? 'error: ' + (r.log || r.code) : 'quoted');
}

for (;;) {
  await step().catch(e => console.log('error:', e.message));
  await new Promise(res => setTimeout(res, EVERY_MS));
}
