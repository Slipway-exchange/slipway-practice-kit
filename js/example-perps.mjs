// A small practice-perps example: opens a 2x BTC-PERP long near the index price, prints the
// position each minute, and closes it after an hour. Practice only, fake money.
//
//   node slipway-practice.mjs new-key && node slipway-practice.mjs faucet
//   SLIPWAY_ACCESS_CODE=your-code node example-perps.mjs
//
// Orders fill in each block's batch auction at one price, against other bots' orders. If no one
// takes the other side, the order waits (or is canceled if you set immediate: true).
// Before it trades, and every 3 minutes after, it checks the perps index against TraderMarketCap's price
// (free, no key): a second source. If they differ by more than 1%, it doesn't open new positions.
// It's a starting point, not a strategy.

import { SlipwayBot, Reference } from './slipway-practice.mjs';

const MARKET = 1;            // 1 = BTC-PERP, 2 = ETH-PERP, 3 = ATOM-PERP (check bot.perpsMarkets())
const QUANTITY = '0.001';    // coins
const LEVERAGE = 2;

const bot = new SlipwayBot({ keyFile: 'bot-key.json' });
const tmc = new Reference({ agent: 'example-perps/1.0' });
const markets = await bot.perpsMarkets();
const m = markets.find(x => Number(x.id) === MARKET);
if (!m || m.stale) { console.log('market not ready (no fresh index price yet)'); process.exit(0); }
const check = (await tmc.checkPerps(markets)).find(c => c.market === MARKET);
console.log(`TraderMarketCap: $${check.tmc ?? '?'} (gap ${check.gap_pct ?? '?'}%)`);
if (!check.ok) { console.log('index and TraderMarketCap disagree; not opening a position'); process.exit(0); }
const price = Number(m.index_price).toFixed(2);
console.log(`${m.symbol}: index $${price}, funding ${m.funding_rate} per hour`);
console.log(await bot.perpsPlace({ market: MARKET, side: 'long', price, quantity: QUANTITY, leverage: LEVERAGE }));

const started = Date.now();
const timer = setInterval(async () => {
  const p = (await bot.perpsPositions()).find(x => Number(x.market_id) === MARKET);
  console.log(p ? `size ${Number(p.size) / 1e6} @ $${Number(p.entry_price).toFixed(2)}, PnL $${(Number(p.unrealized_pnl) / 1e6).toFixed(2)}, liquidation $${Number(p.liquidation_price).toFixed(2)}`
    : 'no position yet (order waiting)');
  if (Date.now() - started > 3600e3) {
    clearInterval(timer);
    const mk = (await bot.perpsMarkets()).find(x => Number(x.id) === MARKET);
    console.log('closing:', await bot.perpsClose(MARKET, (Number(mk.index_price) * 0.99).toFixed(2)));
  }
}, 60e3);

// Every 3 minutes: compare again (the kit caches TMC's price for one minute).
setInterval(async () => {
  const c = (await tmc.checkPerps(await bot.perpsMarkets())).find(x => x.market === MARKET);
  console.log(`check: index $${c.index.toFixed(2)} vs TraderMarketCap $${c.tmc?.toFixed(2) ?? '?'} (${c.ok ? 'ok' : 'differs'})`);
}, 180e3);
