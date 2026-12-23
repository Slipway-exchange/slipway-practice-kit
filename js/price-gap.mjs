#!/usr/bin/env node
// Price-gap watcher: Slipway against Osmosis, after fees. Watch-only: it has no keys, sends
// no orders and can't spend anything. No dependencies, Node 18+.
//
//   node price-gap.mjs                 ATOM (and SLIP once it trades on both), $100 a time, every 30 s
//   node price-gap.mjs --size 500      what the gap is worth for $500: bigger sizes move the price
//   node price-gap.mjs --once --json   one reading as JSON, for your own bot
//
// Each line is a full round: buy on one exchange, sell the same amount on the other. The
// Slipway side walks the real order book. The Osmosis side is Osmosis' own router quote, so
// its pool fees and price impact are already in it.
//
// Not in the number: the price moving while you trade (Slipway matches orders in batches,
// once a block), and the time and small fees of moving coins back between the chains.
// To act on a gap you need USDC and coins waiting on both sides. Most gaps are too small.
//
// Until Slipway opens (January 1, 2027, 12:00 PM Central) it reads the practice exchange.
// Those prices are play money: a gap there can't be earned.

import { pathToFileURL } from 'node:url';

export const TAKER_FEE = 0.0004;    // Slipway, 0.04% at most (lower with 14-day volume)
export const NETWORK_FEES = 0.02;   // both chains' transaction fees for one round, rounded up, in USD
const API = 'https://api.slipway.exchange';
const PRACTICE = 'https://app.slipway.exchange/api/live?market=1';
const SQS = 'https://sqs.osmosis.zone/router/quote';
const INFO = 'https://slipway.exchange/deposit-info.json';
const USDC = 'ibc/794C7D7F3B857713878A3A1927251FA6AC1EEE520424C1F6FAFE9BA26D476138'; // Circle's USDC from Injective, the USDC Slipway uses
// Osmosis' own pooled USDC. It swaps 1:1 with the one above, no fee, and its pools often have the better price.
const ALL_USDC = 'factory/osmo147h5x9pcj7lm0cttlaefx6sqq5vdfnmwfcqxkmjd7exqm9gc7grqhr75m0/alloyed/allUSDC';
const ATOM = 'ibc/27394FB092D2ECCD56123C74F36E4C1F926001CEADA9CA97EA622B25F41E5EB2';

// buyWith spends usd on the asks (cheapest first), fee included. short = the book ran out.
export function buyWith(asks, usd) {
  let left = usd / (1 + TAKER_FEE), qty = 0;
  for (const [p, q] of [...asks].sort((a, b) => a[0] - b[0])) {
    const take = Math.min(q, left / p);
    qty += take;
    left -= take * p;
    if (left <= 1e-9) return { qty, short: false };
  }
  return { qty, short: true };
}

// sellInto sells qty into the bids (highest first), fee taken off.
export function sellInto(bids, qty) {
  let left = qty, usd = 0;
  for (const [p, q] of [...bids].sort((a, b) => b[0] - a[0])) {
    const take = Math.min(q, left);
    usd += take * p;
    left -= take;
    if (left <= 1e-9) return { usd: usd * (1 - TAKER_FEE), short: false };
  }
  return { usd: usd * (1 - TAKER_FEE), short: true };
}

// gaps works out both rounds for one coin. quote(inDenom, outDenom, amount) is Osmosis' answer in whole coins.
export async function gaps({ coin, denom, book, size, quote }) {
  const out = [];
  const round = (how, back, short) => {
    const net = back - size - NETWORK_FEES;
    out.push(short ? { coin, how, thin: true } : { coin, how, size, back: +back.toFixed(4), net: +net.toFixed(4), pct: +(net / size * 100).toFixed(3) });
  };
  const b = buyWith(book.asks, size);
  round('buy on Slipway, sell on Osmosis', b.short ? 0 : await quote(denom, USDC, b.qty), b.short);
  const got = await quote(USDC, denom, size);
  const s = sellInto(book.bids, got);
  round('buy on Osmosis, sell on Slipway', s.usd, s.short);
  return out;
}

async function get(url) {
  const r = await fetch(url, { signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw Object.assign(new Error(`${new URL(url).host} answered ${r.status}`), { status: r.status });
  return r.json();
}

// osmosisQuote asks for both kinds of USDC and takes the better answer: the router can miss the
// best pool when asked with one of them (seen Dec 23, 2026: 3% worse).
export async function osmosisQuote(from, to, amount, one = routerQuote) {
  const swap = d => (d === USDC ? ALL_USDC : d);
  const res = await Promise.allSettled([one(from, to, amount), one(swap(from), swap(to), amount)]);
  const good = res.filter(r => r.status === 'fulfilled').map(r => r.value);
  if (!good.length) throw res[0].reason;
  return Math.max(...good);
}

// Every coin here has 6 decimals.
async function routerQuote(from, to, amount) {
  const units = Math.floor(amount * 1e6);
  if (units < 1) throw new Error('amount too small to quote');
  const q = await get(`${SQS}?tokenIn=${encodeURIComponent(units + from)}&tokenOutDenom=${encodeURIComponent(to)}&humanDenoms=false`);
  const n = Number(q.amount_out) / 1e6;
  if (!(n > 0)) throw new Error('Osmosis gave no quote');
  return n;
}

const pairs = levels => (levels || []).map(l => (Array.isArray(l) ? [+l[0], +l[1]] : [+l.price, +l.qty])).filter(([p, q]) => p > 0 && q > 0);

// slipwayBook reads the real exchange. While that isn't open yet (it answers "open": false), the practice one, ATOM only.
export async function slipwayBook(coin) {
  const r = await fetch(`${API}/coingecko/orderbook?ticker_id=${coin}_USDC&depth=200`, { signal: AbortSignal.timeout(15000) });
  const b = await r.json().catch(() => ({}));
  if (r.ok) return { practice: false, bids: pairs(b.bids), asks: pairs(b.asks) };
  if (b.open !== false || coin !== 'ATOM' || Date.now() > Date.parse('2027-01-01T18:00:00Z')) throw new Error(`Slipway answered ${r.status}`);
  const p = await get(PRACTICE);
  return { practice: true, bids: pairs(p.bids), asks: pairs(p.asks) };
}

export async function read(size) {
  const info = await get(INFO).catch(() => ({}));
  const coins = [['ATOM', ATOM]];
  if (info.osmosis?.slip) coins.push(['SLIP', info.osmosis.slip]); // published once the Osmosis pool is open
  const res = { time: new Date().toISOString(), practice: false, rounds: [], errors: [] };
  for (const [coin, denom] of coins) {
    try {
      const book = await slipwayBook(coin);
      res.practice = res.practice || book.practice;
      res.rounds.push(...await gaps({ coin, denom, book, size, quote: osmosisQuote }));
    } catch (e) {
      res.errors.push(`${coin}: ${e.message}`);
    }
  }
  return res;
}

export function lines(r) {
  const t = new Date(r.time).toLocaleTimeString();
  const money = n => (n >= 0 ? '+' : '-') + '$' + Math.abs(n).toFixed(2);
  return r.rounds.map(g => (g.thin
    ? `${t}  ${g.coin}  ${g.how}: not enough orders on Slipway for this size`
    : `${t}  ${g.coin}  ${g.how}: ${money(g.net)} on $${g.size} (${g.pct.toFixed(2)}%)${g.net > 0 ? '  <-- gap' : ''}`))
    .concat(r.errors.map(e => `${t}  could not read ${e}`));
}

async function main(args) {
  const opt = (name, d) => (args.includes(name) ? Number(args[args.indexOf(name) + 1]) : d);
  if (args.includes('--help')) {
    console.log('node price-gap.mjs [--size 100] [--every 30] [--once] [--json]\nWatch-only: compares Slipway with Osmosis after fees. No keys, no orders.');
    return;
  }
  const size = opt('--size', 100), every = Math.max(10, opt('--every', 30));
  if (!(size > 0) || !(every > 0)) throw new Error('--size and --every need a number');
  let told = false;
  for (;;) {
    const r = await read(size);
    if (args.includes('--json')) console.log(JSON.stringify(r));
    else {
      if (r.practice && !told) console.log("Slipway hasn't opened yet, so this reads the practice exchange (play money). A gap here can't be earned; use it to test your code.");
      told = true;
      lines(r).forEach(l => console.log(l));
    }
    if (args.includes('--once')) return;
    await new Promise(ok => setTimeout(ok, every * 1000));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch(e => { console.error(e.message); process.exitCode = 1; });
}
