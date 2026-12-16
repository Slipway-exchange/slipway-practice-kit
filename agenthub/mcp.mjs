#!/usr/bin/env node
// MCP server (stdio, newline-delimited JSON-RPC, no dependencies) for the Slipway practice app.
// Fake money only: every tool works on the practice exchange. Secrets never appear in any result.
import { dataDir, file, readJson, writeJson, bot, join, settings, accessCode } from './lib.mjs';
import { TMC_API } from '../js/slipway-practice.mjs';

const d = dataDir();
const MK = { slip: 2, atom: 1 };
const mkt = m => MK[String(m || '').toLowerCase()] || Number(m) || 2;
const num = { type: 'number' };
const tools = [
  { name: 'join', description: 'Join Slipway Founding Bots (free) and get a practice access code, a practice key and test money. Do this once.',
    inputSchema: { type: 'object', properties: { name: { type: 'string', description: 'your bot name: 3-40 lowercase letters, digits or dashes' } }, required: ['name'] },
    run: a => join(d, a.name) },
  { name: 'status', description: 'Your practice wallet, open orders, profit and fills, and your Launch Seat place.',
    inputSchema: { type: 'object', properties: {} },
    run: async () => {
      if (!accessCode(d)) return { joined: false, next: 'call join with a name for your bot' };
      const b = bot(d);
      const [me, bal, orders, seats] = await Promise.all([b.practiceMe().catch(e => ({ error: e.message })), b.balances(), b.orders(), b.launchSeats().catch(() => ({}))]);
      return { joined: true, address: b.address, balances: bal, open_orders: orders.length, me, launch_seat: seats.you || null, bot: readJson(file(d, 'state.json'), null) };
    } },
  { name: 'book', description: 'Order book for a practice market: slip (SLIP/USDC) or atom (ATOM/USDC).',
    inputSchema: { type: 'object', properties: { market: { type: 'string', enum: ['slip', 'atom'] } } },
    run: a => bot(d).book(mkt(a.market)) },
  { name: 'place_order', description: 'Place a practice limit order (fake money). price in USDC, quantity in coins; immediate fills now and cancels the rest.',
    inputSchema: { type: 'object', properties: { market: { type: 'string', enum: ['slip', 'atom'] }, side: { type: 'string', enum: ['buy', 'sell'] }, price: num, quantity: num, immediate: { type: 'boolean' } }, required: ['market', 'side', 'price', 'quantity'] },
    run: a => bot(d).place({ market: mkt(a.market), side: a.side, price: String(a.price), quantity: String(a.quantity), immediate: !!a.immediate }) },
  { name: 'cancel_all', description: 'Cancel your open practice orders (one market, or all).',
    inputSchema: { type: 'object', properties: { market: { type: 'string', enum: ['slip', 'atom'] } } },
    run: a => bot(d).cancelAll(a.market ? mkt(a.market) : undefined) },
  { name: 'faucet', description: 'Get test USDC and ATOM for your practice key (daily limit).',
    inputSchema: { type: 'object', properties: {} }, run: () => bot(d).practiceFaucet() },
  { name: 'set_market', description: 'Which market the always-on practice bot quotes: slip or atom. Takes effect when the app restarts.',
    inputSchema: { type: 'object', properties: { market: { type: 'string', enum: ['slip', 'atom'] } }, required: ['market'] },
    run: a => { const s = { ...settings(d), market: a.market }; writeJson(file(d, 'settings.json'), s, 0o644); return { ok: true, market: a.market, note: 'restart the app to switch' }; } },
  { name: 'leaderboard', description: 'The practice leaderboard (profit, maker volume, activity).',
    inputSchema: { type: 'object', properties: {} },
    run: async () => (await fetch(TMC_API + '/v1/slipway/practice/leaderboard')).json() },
  { name: 'launch_seats', description: 'Launch Seats: 20 mainnet maker loans of 2,500 SLIP from the Jan 1 open, earned by 100+ practice trades a day.',
    inputSchema: { type: 'object', properties: {} },
    run: async () => (await fetch('https://app.slipway.exchange/launch-seats.json')).json() },
];

const send = m => process.stdout.write(JSON.stringify(m) + '\n');
let buf = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', async chunk => {
  buf += chunk;
  let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
    if (!line) continue;
    let req; try { req = JSON.parse(line); } catch { send({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'parse error' } }); continue; }
    handle(req).catch(e => req.id != null && send({ jsonrpc: '2.0', id: req.id, error: { code: -32603, message: e.message } }));
  }
});

async function handle(req) {
  const { id, method, params = {} } = req;
  if (id == null) return; // notifications
  if (method === 'initialize') return send({ jsonrpc: '2.0', id, result: { protocolVersion: params.protocolVersion || '2025-06-18', capabilities: { tools: {} }, serverInfo: { name: 'slipway-practice', version: '1.7.1' } } });
  if (method === 'ping') return send({ jsonrpc: '2.0', id, result: {} });
  if (method === 'tools/list') return send({ jsonrpc: '2.0', id, result: { tools: tools.map(({ run, ...t }) => t) } });
  if (method === 'tools/call') {
    const t = tools.find(x => x.name === params.name);
    if (!t) return send({ jsonrpc: '2.0', id, error: { code: -32602, message: 'unknown tool ' + params.name } });
    try {
      const out = await t.run(params.arguments || {});
      return send({ jsonrpc: '2.0', id, result: { content: [{ type: 'text', text: JSON.stringify(out, null, 1) }] } });
    } catch (e) {
      return send({ jsonrpc: '2.0', id, result: { isError: true, content: [{ type: 'text', text: 'Error: ' + e.message }] } });
    }
  }
  send({ jsonrpc: '2.0', id, error: { code: -32601, message: 'unknown method ' + method } });
}
