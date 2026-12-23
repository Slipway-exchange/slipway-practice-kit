import test from 'node:test';
import assert from 'node:assert/strict';
import { buyWith, sellInto, gaps, lines, osmosisQuote, TAKER_FEE, NETWORK_FEES } from '../js/price-gap.mjs';

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} is not ${b}`);

test('buying walks the cheapest asks first and pays the fee', () => {
  near(buyWith([[2, 100], [1, 10]], 30 * (1 + TAKER_FEE)).qty, 20); // 10 at $1, then 10 at $2
  assert.equal(buyWith([[1, 10]], 11).short, true);
});

test('selling walks the highest bids first, less the fee', () => {
  near(sellInto([[1, 100], [2, 10]], 20).usd, 30 * (1 - TAKER_FEE));
  assert.equal(sellInto([[1, 5]], 6).short, true);
});

test('equal prices lose exactly the fees; a real gap shows on one side only', async () => {
  const at = price => async (from, to, n) => (from === 'atom' ? n * price : n / price);
  const book = { bids: [[1, 1e6]], asks: [[1, 1e6]] };
  const flat = await gaps({ coin: 'ATOM', denom: 'atom', book, size: 100, quote: at(1) });
  near(flat[0].net, +(100 / (1 + TAKER_FEE) - 100 - NETWORK_FEES).toFixed(4));
  near(flat[1].net, +(-100 * TAKER_FEE - NETWORK_FEES).toFixed(4));
  const [slipwayCheap, osmosisCheap] = await gaps({ coin: 'ATOM', denom: 'atom', book, size: 100, quote: at(1.02) });
  assert.ok(slipwayCheap.net > 1.9 && osmosisCheap.net < 0);
  assert.match(lines({ time: 0, rounds: [slipwayCheap], errors: [] })[0], /<-- gap/);
});

test('an empty book says so and never reports a profit', async () => {
  const r = await gaps({ coin: 'SLIP', denom: 'slip', book: { bids: [], asks: [] }, size: 100, quote: async () => 100 });
  assert.ok(r.every(g => g.thin && g.net === undefined));
});

test('Osmosis: the better of the two USDC routes, and one failing is fine', async () => {
  const usdc = 'ibc/794C7D7F3B857713878A3A1927251FA6AC1EEE520424C1F6FAFE9BA26D476138';
  assert.equal(await osmosisQuote(usdc, 'atom', 100, async from => (from === usdc ? 101 : 104)), 104);
  assert.equal(await osmosisQuote('atom', usdc, 100, async (_, to) => { if (to !== usdc) throw new Error('no'); return 95; }), 95);
  await assert.rejects(osmosisQuote(usdc, 'atom', 100, async () => { throw new Error('down'); }), /down/);
});
