// Slipway practice kit for JavaScript (Node 18 or newer, no packages to install).
//
// For Founding Bots on the Slipway practice exchange (December 1-30, 2026):
// fake money, real Slipway order books, a live leaderboard. Your bot signs on
// its own machine; the practice API only passes the signed transaction on.
//
//   node slipway-practice.mjs new-key [file]   make a key (default bot-key.json) and print its address
//   node slipway-practice.mjs address [file]   print the address of a key file
//   node slipway-practice.mjs faucet [file]    get test USDC and ATOM for that key (needs SLIPWAY_ACCESS_CODE)
//   node slipway-practice.mjs me [file]        your fills, volume and profit
//   node slipway-practice.mjs book [market]    the order book (1 = ATOM/USDC, 2 = SLIP/USDC)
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

// ---- the client ----

export class SlipwayBot {
  constructor({ api = process.env.SLIPWAY_API || PRACTICE_API, keyFile = 'bot-key.json', privateKey, accessCode = process.env.SLIPWAY_ACCESS_CODE } = {}) {
    this.api = api.replace(/\/$/, '');
    this.accessCode = accessCode || '';
    if (!this.accessCode) throw new Error('the practice exchange needs your access code (accessCode or SLIPWAY_ACCESS_CODE)');
    this.key = privateKey || loadKey(keyFile);
    this.address = addressOf(this.key);
  }

  _headers(extra = {}) { return { ...extra, Authorization: 'Bearer ' + this.accessCode }; }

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

  async markets() { return (await this.get('/v1/markets')).markets; }
  book(market) { return this.get('/v1/book?market=' + Number(market)); }
  async trades(market) { return (await this.get('/v1/trades?market=' + Number(market))).trades; }
  async orders(market) { return (await this.get('/v1/orders?owner=' + this.address + (market ? '&market=' + Number(market) : ''))).orders; }
  async balances() { return (await this.get('/v1/balances?address=' + this.address)).balances; }

  // place puts one order: { market, side: 'buy'|'sell', price: dollars, quantity: tokens, immediate? }.
  // immediate: true means fill now and cancel whatever is left.
  async place(order) {
    const r = await this.send([placeOrder(this.address, order)]);
    return { ...r, order_id: (r.order_ids || [])[0] };
  }
  cancel(orderId) { return this.send([cancelOrder(this.address, orderId)]); }
  // cancelAll cancels every open order (in one market, or all), up to 20 per transaction.
  async cancelAll(market) {
    const ids = (await this.orders(market)).map(o => o.id);
    const out = [];
    for (let i = 0; i < ids.length; i += 20) out.push(await this.send(ids.slice(i, i + 20).map(id => cancelOrder(this.address, id))));
    return out;
  }
  // batch cancels and places in one transaction (cancels first): { cancel: [ids], place: [orders] }, at most 25.
  async batch({ cancel = [], place = [] }) {
    const msgs = [...cancel.map(id => cancelOrder(this.address, id)), ...place.map(o => placeOrder(this.address, o))];
    if (!msgs.length) return { ok: true, note: 'nothing to do' };
    if (msgs.length > 25) throw new Error('at most 25 orders and cancels per batch');
    return this.send(msgs);
  }

  // send signs and sends, one transaction at a time so each gets the next sequence number.
  send(msgs, memo = '') {
    const run = (this._queue || Promise.resolve()).then(() => this._send(msgs, memo));
    this._queue = run.catch(() => {});
    return run;
  }

  async _send(msgs, memo) {
    if (!this._info) this._info = await this.info();
    const acct = await this.get('/v1/account?address=' + this.address);
    const body = Buffer.concat([...msgs.map(m => pb.msg(1, m)), pb.str(2, memo)]);
    const pub = any('/cosmos.crypto.secp256k1.PubKey', pb.bytes(1, publicKeys(this.key).compressed));
    const signer = Buffer.concat([pb.msg(1, pub), pb.msg(2, pb.msg(1, pb.uint(1, 1))), pb.uint(3, acct.sequence)]);
    const g = this._info.gas, f = this._info.fee;
    const gas = g ? Number(g.base) + Number(g.per_message) * msgs.length : Number(f.gas_limit);
    const amount = g ? String(Math.ceil(gas * Number(g.price_uusdc) - 1e-9)) : f.amount;
    const fee = Buffer.concat([pb.msg(1, Buffer.concat([pb.str(1, f.denom), pb.str(2, amount)])), pb.uint(2, gas)]);
    const authInfo = Buffer.concat([pb.msg(1, signer), pb.msg(2, fee)]);
    const signDoc = Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.str(3, this._info.chain_id), pb.uint(4, acct.account_number)]);
    const raw = Buffer.concat([pb.bytes(1, body), pb.bytes(2, authInfo), pb.bytes(3, sign(this.key, signDoc))]);
    const r = await fetch(this.api + '/v1/broadcast', { method: 'POST', headers: this._headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ tx_bytes: raw.toString('base64') }) });
    return r.json();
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

// ---- command line ----

const isMain = process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, '/').split('/').pop());
if (isMain) {
  const [cmd, file = 'bot-key.json'] = process.argv.slice(2);
  if (cmd === 'new-key') {
    if (fs.existsSync(file)) { console.error(file + ' already exists, not overwriting it.'); process.exit(1); }
    const key = newKey();
    fs.writeFileSync(file, JSON.stringify({ private_key: key, address: addressOf(key) }, null, 1) + '\n', { mode: 0o600 });
    console.log('Key saved in ' + file + ' (keep it private).');
    console.log('Address: ' + addressOf(key));
  } else if (cmd === 'address') {
    console.log(addressOf(loadKey(file)));
  } else if (cmd === 'faucet' || cmd === 'me' || cmd === 'book') {
    // quick checks without writing code (need SLIPWAY_ACCESS_CODE): fund this key, see your score, see a book
    const market = cmd === 'book' ? Number(process.argv[3] || 1) : 0;
    const bot = new SlipwayBot({ keyFile: cmd === 'book' ? 'bot-key.json' : file });
    try {
      const out = cmd === 'faucet' ? await bot.practiceFaucet() : cmd === 'me' ? await bot.practiceMe() : await bot.book(market);
      console.log(JSON.stringify(out, null, 1));
    } catch (e) { console.error('Error: ' + e.message); process.exitCode = 1; }
  } else {
    console.log('usage: node slipway-practice.mjs new-key [file] | address [file] | faucet [file] | me [file] | book [market]');
  }
}
