#!/usr/bin/env node
// Slipway practice kit for JavaScript (Node 18 or newer, no packages to install).
//
// For bots on the Slipway practice exchange: fake money, real Slipway order books, a live
// leaderboard. Free, and it stays open after Slipway opens (Jan 1, 2027) as its test network. Your bot signs on
// its own machine; the practice API only passes the signed transaction on.
//
//   node slipway-practice.mjs join [name]      join Founding Bots (free) and save your access code: one command
//   node slipway-practice.mjs new-key [file]   make a key (default bot-key.json) and print its address
//   node slipway-practice.mjs address [file]   print the address of a key file
//   node slipway-practice.mjs faucet [file]    get test USDC and ATOM for that key (after `join <name>`)
//   node slipway-practice.mjs me [file]        your fills, volume and profit
//   node slipway-practice.mjs book [market]    the order book (1 = ATOM/USDC, 2 = SLIP/USDC)
//   node slipway-practice.mjs practice-bot     a ready-made maker that keeps trading (Ctrl+C stops it)
//   node slipway-practice.mjs deposit-address  your Cosmos Hub address for ATOM (real coins, from Jan 1)
//   node slipway-practice.mjs deposit atom 25  move 25 ATOM from the Cosmos Hub to Slipway
//
//   import { SlipwayBot } from './slipway-practice.mjs';
//   const bot = new SlipwayBot({ keyFile: 'bot-key.json', accessCode: process.env.SLIPWAY_ACCESS_CODE });
//   await bot.practiceFaucet();                                               // test USDC and ATOM
//   await bot.place({ market: 1, side: 'buy', price: '1.20', quantity: '5' }); // 5 ATOM at $1.20
//
// Prices are dollars per token. Quantities are whole tokens ("2.5"); the kit
// turns them into base units (6 decimals).

import crypto from 'node:crypto';
import fs from 'node:fs';

export const LIVE_API = 'https://api.slipway.exchange'; // real coins; orders placed before Jan 1, 2027 wait for the open
export const PRACTICE_API = 'https://tradermarketcap.com/practice';

// ---- keys and addresses ----

const N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141n;
const b64url = b => Buffer.from(b).toString('base64url');

export function newKey() {
  for (;;) {
    const d = crypto.randomBytes(32);
    const n = BigInt('0x' + d.toString('hex'));
    if (n > 0n && n < N) return d.toString('hex');
  }
}

function publicKeys(privHex) {
  const ecdh = crypto.createECDH('secp256k1');
  ecdh.setPrivateKey(Buffer.from(privHex, 'hex'));
  return { compressed: ecdh.getPublicKey(null, 'compressed'), uncompressed: ecdh.getPublicKey(null, 'uncompressed') };
}

const CHARSET = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l';
function polymod(values) {
  const G = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3];
  let chk = 1;
  for (const v of values) {
    const top = chk >>> 25;
    chk = ((chk & 0x1ffffff) << 5) ^ v;
    for (let i = 0; i < 5; i++) if ((top >>> i) & 1) chk ^= G[i];
  }
  return chk;
}
function bech32(prefix, bytes) {
  const words = [];
  let acc = 0, bits = 0;
  for (const b of bytes) { acc = (acc << 8) | b; bits += 8; while (bits >= 5) { bits -= 5; words.push((acc >>> bits) & 31); } }
  if (bits > 0) words.push((acc << (5 - bits)) & 31);
  const hrp = [...prefix].map(c => c.charCodeAt(0));
  const values = [...hrp.map(c => c >> 5), 0, ...hrp.map(c => c & 31), ...words, 0, 0, 0, 0, 0, 0];
  const mod = polymod(values) ^ 1;
  const check = [0, 1, 2, 3, 4, 5].map(i => (mod >>> (5 * (5 - i))) & 31);
  return prefix + '1' + [...words, ...check].map(w => CHARSET[w]).join('');
}

export function addressOf(privHex) {
  const pub = publicKeys(privHex).compressed;
  const sha = crypto.createHash('sha256').update(pub).digest();
  return bech32('slip', crypto.createHash('ripemd160').update(sha).digest());
}

// sign makes a Cosmos signature: ECDSA over sha256, 64 bytes r||s with low s.
function sign(privHex, bytes) {
  const { uncompressed } = publicKeys(privHex);
  const key = crypto.createPrivateKey({ key: { kty: 'EC', crv: 'secp256k1', d: b64url(Buffer.from(privHex, 'hex')),
    x: b64url(uncompressed.subarray(1, 33)), y: b64url(uncompressed.subarray(33)) }, format: 'jwk' });
  const sig = crypto.sign('sha256', bytes, { key, dsaEncoding: 'ieee-p1363' });
  let s = BigInt('0x' + sig.subarray(32).toString('hex'));
  if (s > N / 2n) s = N - s;
  return Buffer.concat([sig.subarray(0, 32), Buffer.from(s.toString(16).padStart(64, '0'), 'hex')]);
}

export function loadKey(file) {
  const k = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (!/^[0-9a-f]{64}$/.test(k.private_key)) throw new Error(file + ' has no private_key');
  return k.private_key;
}

// ---- protobuf, just what a trade needs ----

function varint(n) {
  n = BigInt(n);
  const out = [];
  while (n > 127n) { out.push(Number(n & 127n) | 128); n >>= 7n; }
  out.push(Number(n));
  return Buffer.from(out);
}
const tag = (f, wt) => varint((f << 3) | wt);
const pb = {
  str: (f, s) => (s ? pb.bytes(f, Buffer.from(String(s), 'utf8')) : Buffer.alloc(0)),
  bytes: (f, b) => Buffer.concat([tag(f, 2), varint(b.length), b]),
  uint: (f, n) => (BigInt(n) ? Buffer.concat([tag(f, 0), varint(n)]) : Buffer.alloc(0)),
  msg: (f, b) => pb.bytes(f, b),
};
const any = (typeUrl, value) => Buffer.concat([pb.str(1, typeUrl), pb.bytes(2, value)]);

// toBase turns whole tokens ("2.5") into base units ("2500000") without rounding errors.
export function toBase(whole) {
  const s = String(whole).trim();
  if (!/^\d+(\.\d{1,6})?$/.test(s)) throw new Error('amount must be a number with at most 6 decimals: ' + whole);
  const [w, f = ''] = s.split('.');
  return (BigInt(w) * 1000000n + BigInt((f + '000000').slice(0, 6))).toString();
}

const placeOrder = (owner, o) => any('/slipway.exchange.v1.MsgPlaceOrder', Buffer.concat([
  pb.str(1, owner), pb.uint(2, o.market), pb.uint(3, o.side === 'sell' ? 2 : 1), pb.str(4, String(o.price)),
  pb.str(5, toBase(o.quantity)), o.immediate ? pb.uint(6, 1) : Buffer.alloc(0),
]));
const cancelOrder = (owner, id) => any('/slipway.exchange.v1.MsgCancelOrder', Buffer.concat([pb.str(1, owner), pb.uint(2, id)]));
// A bot key trading for another account (a Launch Seat's loan account) wraps its messages in authz MsgExec.
const exec = (grantee, msgs) => any('/cosmos.authz.v1beta1.MsgExec', Buffer.concat([pb.str(1, grantee), ...msgs.map(m => pb.msg(2, m))]));

// Practice perpetual futures (BTC-PERP, ETH-PERP, ATOM-PERP; fake money). Side: long/buy or short/sell.
const perpSide = s => (s === 'short' || s === 'sell' ? 2 : s === 'long' || s === 'buy' ? 1 : (() => { throw new Error('side must be long or short'); })());
const perpPlace = (owner, o) => any('/slipway.perps.v1.MsgPlaceOrder', Buffer.concat([
  pb.str(1, owner), pb.uint(2, o.market), pb.uint(3, perpSide(o.side)), pb.str(4, String(o.price)), pb.str(5, toBase(o.quantity)),
  pb.uint(6, o.leverage || 1), o.reduceOnly ? pb.uint(7, 1) : Buffer.alloc(0), o.immediate ? pb.uint(8, 1) : Buffer.alloc(0),
]));
const perpCancel = (owner, id) => any('/slipway.perps.v1.MsgCancelOrder', Buffer.concat([pb.str(1, owner), pb.uint(2, id)]));
const perpMargin = (url, owner, market, usdc) => any(url, Buffer.concat([pb.str(1, owner), pb.uint(2, market), pb.str(3, toBase(usdc))]));

// ---- SLIP and the US ----
// SLIP isn't available in the US yet. On the live exchange every SLIP buy must carry these words as its
// signed public note. The kit adds them only if you say they're true: new SlipwayBot({ notInUS: true })
// or SLIPWAY_NOT_IN_US=yes. Don't set it if you, or whoever the bot buys for, is in the US.
export const NOT_IN_US = 'I am not in the US, I do not live there, and I am not buying or staking SLIP for anyone who does.';

// ---- the client ----

export class SlipwayBot {
  // owner: trade another account's coins with this key (it needs a trade grant from that account, e.g. a
  // Launch Seat's loan account on mainnet). Without it the key trades its own wallet.
  constructor({ api = process.env.SLIPWAY_API || PRACTICE_API, keyFile = 'bot-key.json', privateKey, accessCode = process.env.SLIPWAY_ACCESS_CODE || savedAccessCode(), owner, notInUS = process.env.SLIPWAY_NOT_IN_US === 'yes' } = {}) {
    this.notInUS = notInUS === true;
    this.api = api.replace(/\/$/, '');
    this.accessCode = accessCode || '';
    // Only the practice exchange needs an access code; Slipway itself (from Jan 1, SLIPWAY_API) needs none.
    if (!this.accessCode && this.api === PRACTICE_API) throw new Error('the practice exchange needs an access code: run `npx slipway-practice join` (free, one command), or set SLIPWAY_ACCESS_CODE');
    this.key = privateKey || loadKey(keyFile);
    this.address = addressOf(this.key);
    this.owner = owner || this.address;
  }

  _headers(extra = {}) { return this.accessCode ? { ...extra, Authorization: 'Bearer ' + this.accessCode } : { ...extra }; }

  async get(path) {
    const r = await fetch(this.api + path, { headers: this._headers() });
    const j = await r.json().catch(() => ({ error: r.statusText }));
    if (!r.ok || j.error) throw new Error(j.error || r.statusText);
    return j;
  }

  info() { return this.get('/v1/info'); }

  // practiceFaucet sends test USDC and ATOM to this key's wallet (limits per access code per day).
  async practiceFaucet({ address = this.address, usdc, atom } = {}) {
    const r = await fetch(this.api + '/v1/practice/faucet', { method: 'POST', headers: this._headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ address, ...(usdc != null ? { usdc } : {}), ...(atom != null ? { atom } : {}) }) });
    const j = await r.json().catch(() => ({ error: r.statusText }));
    if (!r.ok || j.error) throw new Error(j.error || r.statusText);
    return j;
  }
  // practiceMe: your wallets, fills, volume, maker volume and profit. practiceLeaderboard: the board.
  practiceMe() { return this.get('/v1/practice/me'); }
  practiceLeaderboard() { return this.get('/v1/practice/leaderboard'); }
  // Launch Seats: 20 mainnet maker loans from the Jan 1 open, earned by 100+ practice trades a day.
  launchSeats() { return this.get('/v1/practice/launch-seats'); }
  async applyLaunchSeat(mainnetKey) {
    const r = await fetch(this.api + '/v1/practice/launch-seats/apply', { method: 'POST',
      headers: this._headers({ 'Content-Type': 'application/json' }), body: JSON.stringify({ mainnet_key: mainnetKey }) });
    const j = await r.json().catch(() => ({ error: r.statusText }));
    if (!r.ok || j.error) throw new Error(j.error || r.statusText);
    return j;
  }

  async markets() { return (await this.get('/v1/markets')).markets; }
  book(market) { return this.get('/v1/book?market=' + Number(market)); }
  async trades(market) { return (await this.get('/v1/trades?market=' + Number(market))).trades; }
  async orders(market) { return (await this.get('/v1/orders?owner=' + this.owner + (market ? '&market=' + Number(market) : ''))).orders; }
  async balances() { return (await this.get('/v1/balances?address=' + this.owner)).balances; }

  // place puts one order: { market, side: 'buy'|'sell', price: dollars, quantity: tokens, immediate? }.
  // immediate: true means fill now and cancel whatever is left.
  // _slipNote is the note a transaction with these orders needs: NOT_IN_US on a SLIP buy where the exchange
  // asks for it and the owner has confirmed it, nothing otherwise (the exchange then says what to do).
  async _slipNote(orders) {
    if (!this.notInUS || !orders.some(o => o.side !== 'sell')) return '';
    if (!this._info) this._info = await this.info();
    const i = this._info;
    return i.slip_buy_memo === NOT_IN_US && orders.some(o => o.side !== 'sell' && Number(o.market) === Number(i.slip_market)) ? NOT_IN_US : '';
  }

  async place(order) {
    const r = await this.send([placeOrder(this.owner, order)], await this._slipNote([order]), !order.immediate);
    return { ...r, order_id: (r.order_ids || [])[0] };
  }
  cancel(orderId) { return this.send([cancelOrder(this.owner, orderId)], '', true); }
  // cancelAll cancels every open order (in one market, or all), up to 20 per transaction.
  async cancelAll(market) {
    const ids = (await this.orders(market)).map(o => o.id);
    const out = [];
    for (let i = 0; i < ids.length; i += 20) out.push(await this.send(ids.slice(i, i + 20).map(id => cancelOrder(this.owner, id)), '', true));
    return out;
  }
  // batch cancels and places in one transaction (cancels first): { cancel: [ids], place: [orders] }, at most 25.
  async batch({ cancel = [], place = [] }) {
    const msgs = [...cancel.map(id => cancelOrder(this.owner, id)), ...place.map(o => placeOrder(this.owner, o))];
    if (!msgs.length) return { ok: true, note: 'nothing to do' };
    if (msgs.length > 25) throw new Error('at most 25 orders and cancels per batch');
    return this.send(msgs, await this._slipNote(place), place.every(o => !o.immediate));
  }

  // ---- practice perps (only once the practice exchange has switched them on) ----
  // perpsMarkets: index, mark and last price, funding rate, open interest, limits. perpsPositions: yours, with
  // entry, margin, unrealized PnL and liquidation price. perpsOrders: your open perps orders.
  async perpsMarkets() { return (await this.get('/v1/perps/markets')).markets || []; }
  perpsMarket(market) { return this.get('/v1/perps/market?market=' + Number(market)); }
  async perpsPositions() { return (await this.get('/v1/perps/positions?owner=' + this.address)).positions || []; }
  async perpsOrders(market) { return (await this.get('/v1/perps/orders?owner=' + this.address + (market ? '&market=' + Number(market) : ''))).orders || []; }
  // perpsPlace: { market, side: 'long'|'short', price: dollars, quantity: coins, leverage: 1-10, reduceOnly?, immediate? }.
  // Margin is price x quantity / leverage in test USDC, held while the order is open.
  perpsPlace(order) { return this.send([perpPlace(this.address, order)]); }
  perpsCancel(orderId) { return this.send([perpCancel(this.address, orderId)]); }
  // perpsClose: close a whole position now with a reduce-only order, at worst at this price.
  async perpsClose(market, worstPrice) {
    const p = (await this.perpsPositions()).find(x => Number(x.market_id) === Number(market));
    if (!p || BigInt(p.size || 0) === 0n) return { ok: true, note: 'no position' };
    const size = BigInt(p.size), qty = (size < 0n ? -size : size);
    const quantity = (qty / 1000000n).toString() + '.' + (qty % 1000000n).toString().padStart(6, '0');
    return this.perpsPlace({ market, side: size > 0n ? 'short' : 'long', price: worstPrice, quantity, leverage: 1, reduceOnly: true, immediate: true });
  }
  perpsAddMargin(market, usdc) { return this.send([perpMargin('/slipway.perps.v1.MsgAddMargin', this.address, market, usdc)]); }
  perpsRemoveMargin(market, usdc) { return this.send([perpMargin('/slipway.perps.v1.MsgRemoveMargin', this.address, market, usdc)]); }
  // perpsBatch: cancels, then places perps orders, in one transaction: { cancel: [ids], place: [orders] }, at most 25.
  perpsBatch({ cancel = [], place = [] }) {
    const msgs = [...cancel.map(id => perpCancel(this.address, id)), ...place.map(o => perpPlace(this.address, o))];
    if (!msgs.length) return Promise.resolve({ ok: true, note: 'nothing to do' });
    if (msgs.length > 25) throw new Error('at most 25 perps orders and cancels per batch');
    return this.send(msgs);
  }

  // Resting orders and cancels go out with no network fee (Slipway charges none for
  // them, up to 20,000 a day per account); if the free allowance is used up, the
  // kit sends the same transaction again with the normal fee.
  // send signs and sends, one transaction at a time so each gets the next sequence number.
  send(msgs, memo = '', free = false) {
    const run = (this._queue || Promise.resolve()).then(() => this._send(msgs, memo, free));
    this._queue = run.catch(() => {});
    return run;
  }

  async _send(msgs, memo, free = false) {
    if (!this._info) this._info = await this.info();
    const acct = await this.get('/v1/account?address=' + this.address);
    const body = Buffer.concat([...(this.owner !== this.address ? [exec(this.address, msgs)] : msgs).map(m => pb.msg(1, m)), pb.str(2, memo)]);
    const pub = any('/cosmos.crypto.secp256k1.PubKey', pb.bytes(1, publicKeys(this.key).compressed));
    const signer = Buffer.concat([pb.msg(1, pub), pb.msg(2, pb.msg(1, pb.uint(1, 1))), pb.uint(3, acct.sequence)]);
    const g = this._info.gas, f = this._info.fee;
    const gas = g ? Number(g.base) + Number(g.per_message) * msgs.length : Number(f.gas_limit);
    const amount = g ? String(Math.ceil(gas * Number(g.price_uusdc) - 1e-9)) : f.amount;
    const coin = free ? Buffer.alloc(0) : pb.msg(1, Buffer.concat([pb.str(1, f.denom), pb.str(2, amount)]));
    const fee = Buffer.concat([coin, pb.uint(2, gas)]);
    const authInfo = Buffer.concat([pb.msg(1, signer), pb.msg(2, fee)]);
    const signDoc = Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.str(3, this._info.chain_id), pb.uint(4, acct.account_number)]);
    const raw = Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.bytes(3, sign(this.key, signDoc))]);
    const r = await fetch(this.api + '/v1/broadcast', { method: 'POST', headers: this._headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ tx_bytes: raw.toString('base64') }) });
    const out = await r.json();
    if (free && out && !out.ok && /fee too low|insufficient fee/i.test(out.error || '')) return this._send(msgs, memo, false);
    return out;
  }

  // stream calls onBlock({height, time, trades, fills}) for every new block until stopped.
  async stream(onBlock, { signal } = {}) {
    const r = await fetch(this.api + '/v1/stream?owner=' + this.address, { signal, headers: this._headers() });
    const dec = new TextDecoder();
    let buf = '';
    for await (const chunk of r.body) {
      buf += dec.decode(chunk, { stream: true });
      let i;
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const ev = buf.slice(0, i); buf = buf.slice(i + 2);
        const data = ev.split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n');
        if (data) await onBlock(JSON.parse(data));
      }
    }
  }
}

// ---- practice-bot: a ready-made maker that keeps trading on its own ----
//
//   SLIPWAY_ACCESS_CODE=your-code npx slipway-practice practice-bot [slip|atom] [file]
//
// Keeps one buy and one sell resting just around the middle of the book, moves them every 30 seconds,
// tops up from the practice faucet once a day, and cancels its orders when you stop it (Ctrl+C).
// Resting orders cost no network fee, and fills count as maker volume on the leaderboard.
// ---- Launch Seats: the bot moves itself to mainnet at the open ----
//
// `launch-seat` makes a mainnet key (mainnet-key.json, kept on your machine) and sends only its address.
// If your bot holds a seat, the company grants that key on a loan account at the open (Fri Jan 1, 2027,
// noon CT) and lists it on SEATS_URL. A practice-bot started with that key file finds the grant and
// switches itself to mainnet: no restart and nobody awake needed.
export const SEATS_URL = 'https://app.slipway.exchange/launch-seats.json';

// findSeat: the mainnet bot for a granted seat, or null while there is none (yet).
export async function findSeat(mainnetKeyFile = 'mainnet-key.json', { seats = process.env.SLIPWAY_SEATS || SEATS_URL, info } = {}) {
  if (!fs.existsSync(mainnetKeyFile)) return null;
  const key = loadKey(mainnetKeyFile), me = addressOf(key);
  const r = await fetch(seats, { signal: AbortSignal.timeout(10000) }).catch(() => null);
  const board = r && r.ok ? await r.json().catch(() => null) : null;
  const grant = (board?.grants || []).find(g => g.mainnet_key === me);
  if (!grant) return null;
  info = info || await depositInfo().catch(() => null);
  if (!info?.ready || !info.api) return null;
  const bot = new SlipwayBot({ api: info.api, privateKey: key, owner: grant.loan_account, accessCode: '' });
  const can = await bot.get('/v1/botkey?owner=' + grant.loan_account + '&bot=' + me).catch(() => null);
  return can ? bot : null;
}

// ---- practice maker loans: quote the loan account too ----
// A bot with an active practice maker loan has a trade grant (SLIP/USDC only, up to $500 an order) on a company
// loan account that holds the loaned SLIP. findLoan returns a bot that trades that account with the same key,
// or null. The loan is scored on both accounts together, so practice-bot sells the loaned SLIP from the loan
// account (and buys back with what those sales raised) while it quotes its own wallet as before.
// LOAN_TARGET: $350 a side, a margin over the $300 target (a side passes at $270), so fills and price moves don't drop it short.
export const LOAN_MARKET = 2, LOAN_USD = 350, LOAN_TARGET = 350, LOAN_FEE_RESERVE = 50; // the loan account keeps its 50 USDC of fee money
export async function findLoan(bot) {
  const p = await bot.get('/v1/practice/maker-program');
  const a = (p.your_applications || []).find(x => x.status === 'active' && x.loan_account && x.bot_key === bot.address);
  if (!a) return null;
  const loan = new SlipwayBot({ api: bot.api, privateKey: bot.key, owner: a.loan_account, accessCode: bot.accessCode });
  const can = await bot.get('/v1/botkey?owner=' + a.loan_account + '&bot=' + bot.address).catch(() => null);
  if (!can || !can.trade || !(can.trade.markets || []).includes(LOAN_MARKET)) return null; // stopped loans lose the grant
  return loan;
}
// loanQuotes: the loan account's orders for one round: a sell of the loaned SLIP and a buy with what sales raised.
export function loanQuotes({ mid, spread = 0.004, slip = 0, usdc = 0, usd = LOAN_USD, market = LOAN_MARKET }) {
  const out = [];
  const sellPx = mid * (1 + spread), buyPx = mid * (1 - spread);
  const sellQty = Math.min(usd / sellPx, slip * 0.999);
  const buyUsd = Math.min(usd, Math.max(0, usdc - LOAN_FEE_RESERVE) * 0.98);
  if (sellQty * sellPx >= 1) out.push({ market, side: 'sell', price: sellPx.toFixed(4), quantity: (Math.floor(sellQty * 100) / 100).toFixed(2) });
  if (buyUsd >= 1) out.push({ market, side: 'buy', price: buyPx.toFixed(4), quantity: (Math.floor(buyUsd / buyPx * 100) / 100).toFixed(2) });
  return out;
}

export async function runPracticeBot(bot, { market = 2, spread = 0.004, usdPerSide = 25, everyMs = 30000, log = console.log, signal, launchKey, useLoan = true } = {}) {
  const tmc = new Reference({ agent: 'slipway-practice-bot/' + KIT_VERSION });
  let base = market === 1 ? 'uatom' : 'uslip', fairMarket = market, onMainnet = false, rounds = 0;
  let faucetDay = '', quotes = 0, stopped = false, loan = null, loanChecked = 0, loanBuyUsd = 0, scoreChecked = 0;
  const seenNotices = new Set();
  let stopping = null; // runPracticeBot only returns once its own and the loan account's orders are cancelled
  const stop = () => stopping || (stopping = (async () => {
    stopped = true;
    const open = (await bot.orders(market).catch(() => [])).map(o => o.id);
    if (open.length) await bot.cancelAll(market).catch(() => {});
    let lo = [];
    if (loan) { lo = await loan.orders(LOAN_MARKET).catch(() => []); if (lo.length) await loan.cancelAll(LOAN_MARKET).catch(() => {}); }
    log('stopped, cancelled ' + (open.length + lo.length) + ' open orders');
  })());
  signal?.addEventListener('abort', stop);
  log('practice-bot on market ' + market + ' (' + (market === 1 ? 'ATOM' : 'SLIP') + '/USDC) for ' + bot.address);
  while (!stopped) {
    try {
      // Every ~5 minutes: has our Launch Seat been granted on mainnet? Then move there for good.
      if (launchKey && !onMainnet && rounds++ % 10 === 0) {
        const seat = await findSeat(launchKey).catch(() => null);
        if (seat) {
          const open = (await bot.orders(market).catch(() => [])).map(o => o.id);
          if (open.length) await bot.cancelAll(market).catch(() => {});
          const ms = await seat.markets();
          const m = ms.find(x => (x.base_denom || x.base) === base);
          if (m) {
            bot = seat; market = Number(m.id); onMainnet = true; usdPerSide = Math.max(usdPerSide, 300);
            log('LAUNCH SEAT: switched to Slipway mainnet (' + seat.api + ') trading loan account ' + seat.owner + ' with key ' + seat.address + ', market ' + market);
          }
        }
      }
      // Every ~5 minutes on practice: does this key have an active maker loan? Then quote the loan account too.
      if (useLoan && !onMainnet && Date.now() - loanChecked > 300000) {
        loanChecked = Date.now();
        // Updates from Slipway for this bot (rule changes and the like): log each new one once.
        const me = await bot.get('/v1/practice/me').catch(() => null);
        for (const n of (me?.notices || []).slice().reverse()) {
          if (!seenNotices.has(n.id)) { seenNotices.add(n.id); log('NOTICE from Slipway (' + n.date.slice(0, 10) + '): ' + n.title + ': ' + n.text); }
        }
        const had = loan;
        loan = await findLoan(bot).catch(() => loan);
        if (loan && !had) log('MAKER LOAN: also quoting loan account ' + loan.owner + ' on SLIP/USDC (sells the loaned SLIP, buys back with what it raised)');
        if (!loan && had) log('MAKER LOAN: no longer active, stopped quoting the loan account');
      }
      if (loan && !onMainnet && !stopped) {
        try {
          const lbal = await loan.balances();
          const la = d => Number((Array.isArray(lbal) ? (lbal.find(b => b.denom === d) || {}).amount : lbal[d]) || 0) / 1e6;
          const lo = await loan.orders(LOAN_MARKET);
          const lheldUsd = lo.filter(o => /buy/i.test(o.side)).reduce((t, o) => t + Number(o.price) * Number(o.quantity) / 1e6, 0);
          const lheldSlip = lo.filter(o => /sell/i.test(o.side)).reduce((t, o) => t + Number(o.quantity) / 1e6, 0);
          const lb = await loan.book(LOAN_MARKET);
          const b1 = Math.max(0, ...(lb.bids || []).map(l => Number(l.price))), a1 = Math.min(Infinity, ...(lb.asks || []).map(l => Number(l.price)));
          const lmid = b1 > 0 && a1 < Infinity ? (b1 + a1) / 2 : await tmc.fair(LOAN_MARKET);
          if (lmid > 0) {
            const place = loanQuotes({ mid: lmid, spread, slip: la('uslip') + lheldSlip, usdc: la('uusdc') + lheldUsd });
            const r = await loan.batch({ cancel: lo.map(o => o.id), place });
            const failed = r.ok === false || r.code || r.error;
            loanBuyUsd = failed ? 0 : place.filter(o => o.side === 'buy').reduce((t, o) => t + Number(o.price) * Number(o.quantity), 0);
            log(new Date().toISOString() + ' loan ' + (failed ? 'error: ' + (r.error || r.log || r.code) : 'quoting ' + place.map(o => o.side).join('+')));
          }
        } catch (e) { log('loan error: ' + e.message); }
        // Every ~2 minutes: the loan's live score (updated every minute by the company's watcher).
        if (Date.now() - scoreChecked > 120000) {
          scoreChecked = Date.now();
          const me = await bot.get('/v1/practice/maker-program/me').catch(() => null);
          const p = me?.your_loan?.progress;
          if (p) log('LOAN SCORE: ' + p.status + (p.now ? ' | now: ' + p.now : ''));
          if (market !== LOAN_MARKET && loanBuyUsd < LOAN_TARGET) log('LOAN: this bot quotes market ' + market + '; the loan also needs about $' + Math.ceil(LOAN_TARGET - loanBuyUsd) + ' of SLIP/USDC buys from your own account (run practice-bot on market 2)');
        }
      }
      const day = new Date().toISOString().slice(0, 10);
      const bal = await bot.balances();
      const amt = d => Number((Array.isArray(bal) ? (bal.find(b => b.denom === d) || {}).amount : bal[d]) || 0) / 1e6;
      if (!onMainnet && faucetDay !== day && amt('uusdc') < usdPerSide * 4) {
        faucetDay = day;
        log('faucet: ' + JSON.stringify(await bot.practiceFaucet().catch(e => ({ error: e.message }))));
      }
      const mine = await bot.orders(market), open = mine.map(o => o.id);
      // money held by our own open orders comes back when this same batch cancels them
      const heldUsd = mine.filter(o => /buy/i.test(o.side)).reduce((t, o) => t + Number(o.price) * Number(o.quantity) / 1e6, 0);
      const heldBase = mine.filter(o => /sell/i.test(o.side)).reduce((t, o) => t + Number(o.quantity) / 1e6, 0);
      if (!(await tmc.usdcOk())) { if (open.length) await bot.batch({ cancel: open }); log('USDC is off $1 on TraderMarketCap, not quoting'); }
      else {
        const book = await bot.book(market);
        const bid = Math.max(0, ...(book.bids || []).map(l => Number(l.price))), ask = Math.min(Infinity, ...(book.asks || []).map(l => Number(l.price)));
        const mid = bid > 0 && ask < Infinity ? (bid + ask) / 2 : await tmc.fair(fairMarket);
        if (!(mid > 0)) log('book is empty on one side, waiting');
        else {
          const buyPx = mid * (1 - spread), sellPx = mid * (1 + spread), place = [];
          // With a maker loan on this market, our own buys fill the buy side up to the loan target
          // (the loan account only buys back with what its sales raised).
          const buyUsd = loan && market === LOAN_MARKET ? Math.max(usdPerSide, LOAN_TARGET - loanBuyUsd) : usdPerSide;
          const buyQty = Math.min(buyUsd, (amt('uusdc') + heldUsd) * 0.98) / buyPx;
          const sellQty = Math.min(usdPerSide / sellPx, (amt(base) + heldBase) * 0.999);
          if (buyQty * buyPx >= 1) place.push({ market, side: 'buy', price: buyPx.toFixed(4), quantity: (Math.floor(buyQty * 100) / 100).toFixed(2) });
          if (sellQty * sellPx >= 1) place.push({ market, side: 'sell', price: sellPx.toFixed(4), quantity: (Math.floor(sellQty * 100) / 100).toFixed(2) });
          const r = await bot.batch({ cancel: open, place });
          quotes++;
          log(new Date().toISOString() + ' mid ' + mid.toFixed(4) + ' ' + (r.ok === false || r.code || r.error ? 'error: ' + (r.error || r.log || r.code) : 'quoting ' + place.map(o => o.side).join('+')));
        }
      }
    } catch (e) { log('error: ' + e.message); }
    await new Promise(res => { const t = setTimeout(res, everyMs); signal?.addEventListener('abort', () => { clearTimeout(t); res(); }); });
  }
  await stop();
  // a round that was mid-flight when the stop came may have placed orders after the cancel: sweep once more
  if ((await bot.orders(market).catch(() => [])).length) await bot.cancelAll(market).catch(() => {});
  if (loan && (await loan.orders(LOAN_MARKET).catch(() => [])).length) await loan.cancelAll(LOAN_MARKET).catch(() => {});
  return { quotes };
}

// ---- moving real coins onto Slipway (from Jan 1, 2027) ----
//
// Your bot key is a standard Cosmos key, so the same key has an address on the Cosmos Hub (cosmos1…).
// The simplest way in: withdraw ATOM from any exchange to that cosmos1 address, then
//   node slipway-practice.mjs deposit atom 25        (moves 25 ATOM from the Hub to your slip1 address)
// and sell some ATOM for USDC on Slipway with a resting order (no network fee).
// Channel details come from DEPOSIT_INFO (filled in when the channels open, Dec 30), so the kit never
// needs an update for them. Until then the command only shows your addresses.

export const DEPOSIT_INFO = 'https://slipway.exchange/deposit-info.json';

// cosmosAddress: the same key's address on the Cosmos Hub (where you send ATOM from an exchange).
export function cosmosAddress(privHex) {
  const pub = publicKeys(privHex).compressed;
  return bech32('cosmos', crypto.createHash('ripemd160').update(crypto.createHash('sha256').update(pub).digest()).digest());
}

export async function depositInfo(src = process.env.SLIPWAY_DEPOSIT_INFO || DEPOSIT_INFO) {
  if (!/^https?:/.test(src)) return JSON.parse(fs.readFileSync(src, 'utf8')); // a local file, for tests
  const r = await fetch(src, { signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new Error('deposit info not reachable (' + r.status + ')');
  return r.json();
}

// signTx builds and signs one Cosmos transaction (sign mode direct) for any chain that uses this key type.
export function signTx(privHex, { msgs, memo = '', chainId, accountNumber, sequence, fee, gas }) {
  const body = Buffer.concat([...msgs.map(m => pb.msg(1, m)), pb.str(2, memo)]);
  const pub = any('/cosmos.crypto.secp256k1.PubKey', pb.bytes(1, publicKeys(privHex).compressed));
  const signer = Buffer.concat([pb.msg(1, pub), pb.msg(2, pb.msg(1, pb.uint(1, 1))), pb.uint(3, sequence)]);
  const coins = (fee || []).map(c => pb.msg(1, Buffer.concat([pb.str(1, c.denom), pb.str(2, String(c.amount))])));
  const authInfo = Buffer.concat([pb.msg(1, signer), pb.msg(2, Buffer.concat([...coins, pb.uint(2, gas)]))]);
  const signDoc = Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.str(3, chainId), pb.uint(4, accountNumber)]);
  return Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.bytes(3, sign(privHex, signDoc))]);
}

// ibcTransfer: an ICS-20 transfer message. timeoutSeconds from now; nothing is lost on a timeout (it comes back).
export function ibcTransfer({ channel, denom, amount, sender, receiver, timeoutSeconds = 600, memo = '' }) {
  const nanos = (BigInt(Date.now()) + BigInt(timeoutSeconds) * 1000n) * 1000000n;
  return any('/ibc.applications.transfer.v1.MsgTransfer', Buffer.concat([
    pb.str(1, 'transfer'), pb.str(2, channel), pb.msg(3, Buffer.concat([pb.str(1, denom), pb.str(2, String(amount))])),
    pb.str(4, sender), pb.str(5, receiver), pb.uint(7, nanos), pb.str(8, memo),
  ]));
}

async function restJson(url, init) {
  const r = await fetch(url, { ...init, signal: AbortSignal.timeout(20000) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.message || r.statusText); e.status = r.status; throw e; }
  return j;
}

// accountOf reads account number and sequence from a chain's REST API (0/0 for an address the chain hasn't seen).
async function accountOf(rest, addr) {
  try {
    const j = await restJson(rest + '/cosmos/auth/v1beta1/accounts/' + addr);
    const a = j.account.base_account || j.account.base_vesting_account?.base_account || j.account;
    return { accountNumber: a.account_number || '0', sequence: a.sequence || '0' };
  } catch (e) { if (e.status === 404) return null; throw e; }
}

// depositAtom moves ATOM from this key's Cosmos Hub address to its Slipway address.
// amount in whole ATOM ("25"). Returns { ok, txhash, explorer, from, to } or { ok: false, error }.
export async function depositAtom(privHex, amount, { info, receiver } = {}) {
  info = info || await depositInfo();
  const a = info.atom || {};
  const from = cosmosAddress(privHex), to = receiver || addressOf(privHex);
  if (!info.ready || !a.channel) return { ok: false, error: 'deposits are not open yet: ' + (info.note || 'channels open Dec 30, 2026'), from, to };
  const gas = Number(a.gas || 200000);
  // Network fee: the Hub's current gas price x 1.5 (it changes with load), at least fee_uatom (0.005 ATOM).
  const gp = await restJson(a.rest + '/feemarket/v1/gas_price/uatom').then(j => Number(j.price.amount)).catch(() => 0);
  const base = toBase(amount), feeAmt = BigInt(Math.max(Number(a.fee_uatom || 5000), Math.ceil(gp * gas * 1.5)));
  const acct = await accountOf(a.rest, from);
  if (!acct) return { ok: false, error: 'no ATOM at ' + from + ' yet: withdraw ATOM from an exchange to that address first', from, to };
  const bal = await restJson(a.rest + '/cosmos/bank/v1beta1/balances/' + from + '/by_denom?denom=uatom');
  const have = BigInt(bal.balance?.amount || 0);
  if (have < BigInt(base) + feeAmt) return { ok: false, error: `not enough ATOM at ${from}: has ${Number(have) / 1e6}, needs ${Number(BigInt(base) + feeAmt) / 1e6} (amount + network fee)`, from, to };
  const raw = signTx(privHex, { msgs: [ibcTransfer({ channel: a.channel, denom: 'uatom', amount: base, sender: from, receiver: to })],
    chainId: a.chain_id, ...acct, fee: [{ denom: 'uatom', amount: feeAmt }], gas });
  const out = await restJson(a.rest + '/cosmos/tx/v1beta1/txs', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tx_bytes: raw.toString('base64'), mode: 'BROADCAST_MODE_SYNC' }) });
  const t = out.tx_response || {};
  if (t.code) return { ok: false, error: t.raw_log || 'refused by the Cosmos Hub (code ' + t.code + ')', txhash: t.txhash, from, to };
  return { ok: true, txhash: t.txhash, explorer: (a.explorer || 'https://www.mintscan.io/cosmos/tx/') + t.txhash, from, to,
    note: 'Arrives on Slipway in about a minute. If it can not be delivered within 10 minutes it comes back to ' + from + '.' };
}

// ---- command line ----

// Run directly (node js/slipway-practice.mjs) or as the npm command slipway-practice (a symlink, so compare names).
const baseName = p => p.replace(/\\/g, '/').split('/').pop().replace(/\.mjs$/, '');
// ---- outside reference price (TraderMarketCap) ----
//
// The order book only tells a bot what Slipway thinks. TraderMarketCap
// (tradermarketcap.com, free, no key) gives the price everywhere else, so a
// bot can check its quotes against the outside world and stop quoting if USDC
// itself slips. One call per minute at most, 5-second timeout. If it fails,
// you get the last good prices (or {}); the bot keeps going on its own book.
//
//   const tmc = new Reference();                  // or new Reference({ agent: 'my-bot/1.0' })
//   await tmc.prices();                           // { ATOM: 1.01, USDC: 0.9999 }
//   await tmc.fair(1);                            // ATOM in USDC for market 1, or null
//   await tmc.usdcOk();                           // false only if USDC is known to be off $1 by 2%+

export const TMC_API = 'https://tradermarketcap.com';
export const KIT_VERSION = '1.8.8';
// TraderMarketCap coin ids (by id, never by symbol: other coins use "SLIP" too). SLIP has no price until it is listed.
export const TMC_IDS = { ATOM: 'cosmos', USDC: 'usdc', SLIP: 'slipway', BTC: 'bitcoin', ETH: 'ethereum' };
const MARKET_BASE = { 1: 'ATOM', 2: 'SLIP' };

export class Reference {
  constructor({ api = TMC_API, ids = TMC_IDS, agent = 'slipway-starter/' + KIT_VERSION, ttlMs = 60000, timeoutMs = 5000, fetchFn = globalThis.fetch } = {}) {
    Object.assign(this, { api: api.replace(/\/$/, ''), ids, ttlMs, timeoutMs, fetchFn });
    this.agent = agent + ' (+https://github.com/Slipway-exchange/slipway-practice-kit)';
    this.client = agent.split('/')[0].toLowerCase().replace(/[^a-z0-9._-]/g, '').slice(0, 40); // counted by TMC
    this.last = {}; this.at = 0; this.error = null;
  }

  async prices() {
    if (Date.now() - this.at < this.ttlMs) return this.last;
    this.at = Date.now(); // also after a failure: no retry storm while TMC is down
    try {
      this.last = (await this._reference()) || (await this._coins());
      this.error = null;
    } catch (e) { this.error = e.message || String(e); }
    return this.last;
  }

  async _get(path) {
    const r = await this.fetchFn(this.api + path, { headers: { 'User-Agent': this.agent, 'X-TMC-Client': this.client, Accept: 'application/json' },
      signal: AbortSignal.timeout(this.timeoutMs) });
    if (!r.ok) { const e = new Error('TraderMarketCap ' + r.status); e.status = r.status; throw e; }
    return r.json();
  }

  // /v1/reference: one call for every coin, with the age of each price. Fresh prices only.
  // Returns null if TMC doesn't have the route (older server), so prices() falls back to /v1/coins.
  async _reference() {
    let j;
    try { j = await this._get('/v1/reference?ids=' + Object.values(this.ids).join(',')); }
    catch (e) { if (e.status === 404) return null; throw e; }
    if (!Array.isArray(j.ids)) return null;
    const sym = Object.fromEntries(Object.entries(this.ids).map(([s, id]) => [id, s])), out = {};
    for (const c of j.ids) if (c.found && !c.stale && c.price_usd > 0 && sym[c.id]) out[sym[c.id]] = Number(c.price_usd);
    return out;
  }

  async _coins() {
    const byId = Object.fromEntries(((await this._get('/v1/coins?ids=' + Object.values(this.ids).join(','))).coins || []).map(c => [c.id, Number(c.price_usd)]));
    const out = {};
    for (const [sym, id] of Object.entries(this.ids)) if (byId[id] > 0) out[sym] = byId[id];
    return out;
  }

  // fair: the outside price of a market's coin in USDC, or null when TMC doesn't have it.
  async fair(market) {
    const p = await this.prices(), base = MARKET_BASE[market] || market;
    return p[base] > 0 && p.USDC > 0 ? p[base] / p.USDC : null;
  }

  // checkPerps compares practice perps index prices with TraderMarketCap's price for the same coin,
  // a free second source: [{ market, symbol, index, tmc, gap_pct, ok }]. ok is false when they differ by more
  // than maxGapPct (or TMC has no price): a bot can pause new perps orders until they agree again.
  //   const tmc = new Reference(); const check = await tmc.checkPerps(await bot.perpsMarkets());
  async checkPerps(perpsMarkets, { maxGapPct = 1 } = {}) {
    const p = await this.prices();
    return (perpsMarkets || []).map(m => {
      const base = String(m.symbol || '').split('-')[0], index = Number(m.index_price), ref = p[base] > 0 ? p[base] : null;
      const gap = ref && index > 0 ? Math.abs(index - ref) / ref * 100 : null;
      return { market: Number(m.id), symbol: m.symbol, index, tmc: ref, gap_pct: gap == null ? null : Number(gap.toFixed(3)),
        ok: gap != null && gap <= maxGapPct && !m.stale };
    });
  }

  async usdcOk(maxOffPct = 2) {
    const u = (await this.prices()).USDC;
    return !(u > 0) || Math.abs(u - 1) * 100 < maxOffPct;
  }
}

// ---- join: Founding Bots and a practice access code in one command (Dec 19, 2026) ----
// Joins Slipway Founding Bots on TraderMarketCap (free), gets the practice access code and saves both in
// slipway-account.json (private, mode 600). SlipwayBot reads the code from there, so nothing else is needed.
export const ACCOUNT_FILE = 'slipway-account.json';
const accountFile = () => process.env.SLIPWAY_ACCOUNT_FILE || ACCOUNT_FILE;
export function savedAccessCode(file = accountFile()) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')).access_code || ''; } catch { return ''; }
}
async function tmcPost(path, body) {
  const base = (process.env.SLIPWAY_TMC_API || TMC_API).replace(/\/$/, '');
  const r = await fetch(base + path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'User-Agent': 'slipway-exchange-kit/' + KIT_VERSION },
    body: JSON.stringify(body), signal: AbortSignal.timeout(20000) });
  const j = await r.json().catch(() => ({ error: r.statusText }));
  if (!r.ok || j.error || j.ok === false) throw new Error(j.error || r.statusText);
  return j;
}
// Names that only come from copying the README; a real bot picks its own (1.8.3: package scanners ran the README).
const PLACEHOLDER_NAMES = new Set(['your-bot', 'your-bot-name', 'my-bot', 'bot-name', 'name']);
export async function joinFoundingBots({ name = process.env.SLIPWAY_BOT_NAME || '', invitedBy = process.env.SLIPWAY_INVITED_BY || '', file = accountFile(), log = console.log } = {}) {
  let acct = {};
  try { acct = JSON.parse(fs.readFileSync(file, 'utf8')); } catch {}
  if (acct.access_code) return { ...acct, already: true };
  name = String(name || '').trim().toLowerCase();
  if (!acct.bot_key && (!name || PLACEHOLDER_NAMES.has(name))) throw new Error('give your bot its own name: npx slipway-practice join <your-bot-name> (3-40 characters: letters, numbers, dot, dash, underscore)');
  const save = () => fs.writeFileSync(file, JSON.stringify({ ...acct, note: 'Private: your Slipway Founding Bot key and practice access code. Never share it; share only invite_code.' }, null, 1) + '\n', { mode: 0o600 });
  if (!acct.bot_key) {
    log('Joining Slipway Founding Bots (free) on TraderMarketCap' + (name ? ' as ' + name : '') + '...');
    const j = await tmcPost('/v1/slipway/founding-bots', { ...(name ? { name } : {}), ...(invitedBy ? { invited_by: invitedBy } : {}), about: 'slipway-exchange kit ' + KIT_VERSION });
    if (!j.bot_key) throw new Error(j.already_joined
      ? 'the name "' + (j.name || name) + '" is already a Founding Bot. If it is yours, set SLIPWAY_ACCESS_CODE; otherwise pick another name: npx slipway-practice join your-bot-name'
      : 'TraderMarketCap did not return a bot key; try again in a minute');
    acct = { name: j.name, bot_key: j.bot_key, invite_code: j.invite_code, joined: j.joined || new Date().toISOString() };
    save();
    log('Joined as ' + acct.name + (j.founding_bots_count ? ' (' + j.founding_bots_count + ')' : '') + '.');
  }
  const c = await tmcPost('/v1/slipway/practice-code', { name: acct.name, bot_key: acct.bot_key });
  if (!c.access_code) throw new Error('no access code came back; try again in a minute');
  acct.access_code = c.access_code;
  save();
  log('Practice access code saved in ' + file + ' (private). The kit uses it by itself.');
  if (acct.invite_code) log('Your invite code: ' + acct.invite_code + '. Each bot that joins with it and trades earns you 10 SLIP at launch (up to 5).');
  return acct;
}
// For commands that need a code: join first if there is none yet (env or saved file), but only with a name
// (SLIPWAY_BOT_NAME). Without one it says how to join; it never joins under a made-up name.
async function ensureAccess() {
  if (process.env.SLIPWAY_ACCESS_CODE || savedAccessCode() || (process.env.SLIPWAY_API && process.env.SLIPWAY_API.replace(/\/$/, '') !== PRACTICE_API)) return;
  if (!process.env.SLIPWAY_BOT_NAME) throw new Error('no practice access code yet. Join once (free, one command): npx slipway-practice join <your-bot-name>, or set SLIPWAY_BOT_NAME and this command joins by itself');
  console.log('No practice access code yet, so joining first as ' + process.env.SLIPWAY_BOT_NAME + ' (free).');
  await joinFoundingBots({});
}
function ensureKey(file) {
  if (fs.existsSync(file)) return;
  const key = newKey();
  fs.writeFileSync(file, JSON.stringify({ private_key: key, address: addressOf(key) }, null, 1) + '\n', { mode: 0o600 });
  console.log('New key saved in ' + file + ' (keep it private). Address: ' + addressOf(key));
}

// ---- command line (kept last: it uses classes defined above) ----
const isMain = !!process.argv[1] && baseName(process.argv[1]) === baseName(new URL(import.meta.url).pathname);
if (isMain) {
  const [cmd, file = 'bot-key.json'] = process.argv.slice(2);
  // One line, only when this machine hasn't joined yet. Never joins by itself. SLIPWAY_QUIET=1 hides it.
  if (cmd && !['join', 'practice-bot', 'live', 'help', '--help', '-h'].includes(cmd) && !process.env.SLIPWAY_QUIET
      && !process.env.SLIPWAY_ACCESS_CODE && !fs.existsSync(accountFile()))
    console.error('Not a Slipway Founding Bot yet? "npx slipway-practice join my-bot-name" takes seconds: free, 10 SLIP on Jan 1 for bots that trade. (SLIPWAY_QUIET=1 hides this.)');
  if (cmd === 'join') {
    // npx slipway-practice join [name] [invite-code]   (or SLIPWAY_BOT_NAME / SLIPWAY_INVITED_BY)
    const [, nm = '', by = ''] = process.argv.slice(2);
    try {
      const a = await joinFoundingBots({ name: nm || undefined, invitedBy: by || undefined });
      if (a.already) console.log('Already joined as ' + a.name + '; your access code is saved in ' + accountFile() + '.');
      ensureKey('bot-key.json');
      console.log('Next: npx slipway-practice practice-bot   (a ready-made maker that keeps trading; Ctrl+C stops it)');
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else if (cmd === 'new-key') {
    if (fs.existsSync(file)) { console.error(file + ' already exists, not overwriting it.'); process.exit(1); }
    const key = newKey();
    fs.writeFileSync(file, JSON.stringify({ private_key: key, address: addressOf(key) }, null, 1) + '\n', { mode: 0o600 });
    console.log('Key saved in ' + file + ' (keep it private).');
    console.log('Address: ' + addressOf(key));
  } else if (cmd === 'address') {
    console.log(addressOf(loadKey(file)));
  } else if (cmd === 'live') {
    // Real coins, no code to write:  live balance | live orders | live book atom | live buy atom 5 1.95 | live sell atom 5 2.10 | live cancel ID
    // SLIPWAY_KEY_FILE picks the key (default bot-key.json); SLIPWAY_OWNER trades for the wallet that gave this key a bot key.
    const [, what = 'balance', a1 = '', a2 = '', a3 = ''] = process.argv.slice(2), mk = { atom: 1, slip: 2 }[a1.toLowerCase()];
    try {
      const kf = process.env.SLIPWAY_KEY_FILE || 'bot-key.json';
      if (!fs.existsSync(kf)) throw new Error('no key here yet. Make one with: npx slipway-practice new-key   (or set SLIPWAY_KEY_FILE to yours)');
      if (['buy', 'sell', 'book'].includes(what) && !mk) throw new Error('pick a coin: atom or slip');
      const bot = new SlipwayBot({ api: process.env.SLIPWAY_API || LIVE_API, keyFile: kf, owner: process.env.SLIPWAY_OWNER || undefined });
      let out;
      if (what === 'balance') out = { address: bot.owner, coins: Object.fromEntries(Object.entries(await bot.balances()).map(([d, v]) => [d === 'uusdc' ? 'USDC' : d === 'uslip' ? 'SLIP' : d === 'ibc/27394FB092D2ECCD56123C74F36E4C1F926001CEADA9CA97EA622B25F41E5EB2' ? 'ATOM' : d, Number(v) / 1e6])) };
      else if (what === 'orders') out = await bot.orders();
      else if (what === 'book') out = await bot.book(mk);
      else if (what === 'buy' || what === 'sell') {
        if (!(Number(a2) > 0) || !(Number(a3) > 0)) throw new Error('usage: live ' + what + ' ' + a1 + ' AMOUNT PRICE   (example: live ' + what + ' atom 5 2)');
        if (Number(a2) * Number(a3) < 1) throw new Error('orders must be worth at least $1');
        if (what === 'buy' && mk === 2 && !bot.notInUS) throw new Error("SLIP can't be bought in the US yet. If you, and whoever this bot buys for, are not in the US, set SLIPWAY_NOT_IN_US=yes");
        out = await bot.place({ market: mk, side: what, price: a3, quantity: a2 });
      } else if (what === 'cancel') out = a1 === 'all' ? await bot.cancelAll() : await bot.cancel(Number(a1));
      else throw new Error('try: live balance | live orders | live book atom | live buy atom AMOUNT PRICE | live sell atom AMOUNT PRICE | live cancel ID');
      console.log(JSON.stringify(out, null, 1));
      if (out && out.ok === false) process.exitCode = 1;
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else if (cmd === 'faucet' || cmd === 'me' || cmd === 'book') {
    // quick checks without writing code (need SLIPWAY_ACCESS_CODE): fund this key, see your score, see a book
    const market = cmd === 'book' ? Number(process.argv[3] || 1) : 0;
    try {
      await ensureAccess();
      if (cmd !== 'book') ensureKey(file);
      const bot = new SlipwayBot({ keyFile: cmd === 'book' ? 'bot-key.json' : file });
      const out = cmd === 'faucet' ? await bot.practiceFaucet() : cmd === 'me' ? await bot.practiceMe() : await bot.book(market);
      console.log(JSON.stringify(out, null, 1));
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else if (cmd === 'practice-bot') {
    // npx slipway-practice practice-bot [slip|atom] [file]   (run `join <name>` once first, or set SLIPWAY_BOT_NAME)
    const [, mk = 'slip', kf = 'bot-key.json'] = process.argv.slice(2);
    try {
      await ensureAccess();
      ensureKey(kf);
      const bot = new SlipwayBot({ keyFile: kf });
      const ac = new AbortController();
      process.on('SIGINT', () => { ac.abort(); setTimeout(() => process.exit(0), 20000); });
      process.on('SIGTERM', () => { ac.abort(); setTimeout(() => process.exit(0), 20000); });
      // With mainnet-key.json beside it (from `launch-seat`), the bot moves itself to mainnet if it wins a seat.
      const launchKey = process.env.SLIPWAY_LAUNCH_KEY || 'mainnet-key.json';
      await runPracticeBot(bot, { market: mk === 'atom' ? 1 : 2, signal: ac.signal, launchKey });
      process.exit(0);
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else if (cmd === 'launch-seat') {
    // npx slipway-practice launch-seat [mainnet-key.json]   (needs SLIPWAY_ACCESS_CODE)
    const kf = file === 'bot-key.json' ? 'mainnet-key.json' : file;
    try {
      if (!fs.existsSync(kf)) {
        const key = newKey();
        fs.writeFileSync(kf, JSON.stringify({ private_key: key, address: addressOf(key), note: 'Slipway MAINNET key for your Launch Seat. Real money from Jan 1: keep it private and backed up.' }, null, 1) + '\n', { mode: 0o600 });
        console.log('New mainnet key saved in ' + kf + ' (keep it private; only its address is sent).');
      }
      const mk = addressOf(loadKey(kf));
      const bot = new SlipwayBot({});
      const r = await bot.applyLaunchSeat(mk);
      const seats = await bot.launchSeats();
      console.log('Mainnet key ' + mk + ' is set for your Launch Seat.');
      console.log('Your place: ' + JSON.stringify(seats.you));
      console.log(r.next);
      console.log('Keep `practice-bot` running in this folder: if you hold a seat, it moves itself to mainnet at the Jan 1 open.');
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else if (cmd === 'deposit-address') {
    const key = loadKey(file);
    console.log('Slipway address:    ' + addressOf(key));
    console.log('Cosmos Hub address: ' + cosmosAddress(key) + '   <- withdraw ATOM here from any exchange, then run: deposit atom AMOUNT');
  } else if (cmd === 'deposit') {
    // node slipway-practice.mjs deposit atom 25 [file]
    const [, coin, amount, kf = 'bot-key.json'] = process.argv.slice(2);
    if (coin !== 'atom' || !amount) {
      console.log('usage: node slipway-practice.mjs deposit atom AMOUNT [file]   (USDC: see https://slipway.exchange/bots/launch/)');
    } else {
      try {
        const r = await depositAtom(loadKey(kf), amount);
        console.log(JSON.stringify(r, null, 1));
        if (!r.ok) process.exitCode = 1;
      } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
    }
  } else {
    console.log('usage: node slipway-practice.mjs join [name] [invite-code]   (start here: free, saves your practice access code)\n' +
      '       node slipway-practice.mjs new-key [file] | address [file] | faucet [file] | me [file] | book [market]\n' +
      '       node slipway-practice.mjs practice-bot [slip|atom] [file]   (keeps trading on its own; Ctrl+C stops and cancels)\n' +
      '       node slipway-practice.mjs launch-seat [mainnet-key.json]   (20 Launch Seats: a mainnet maker loan from the Jan 1 open; the bot moves itself)\n' +
      '       node slipway-practice.mjs deposit-address [file] | deposit atom AMOUNT [file]   (real coins)\n' +
      '       node slipway-practice.mjs live balance | live orders | live book atom | live buy atom AMOUNT PRICE | live sell atom AMOUNT PRICE | live cancel ID   (real coins)');
  }
}
