import test from 'node:test';
import assert from 'node:assert/strict';
import plugin, { parseTrade, botName, practiceTradeAction, spotsAction, joinAction } from './index.js';

const fakeFetch = (reply, status = 200, seen = []) => async (url, init) => { seen.push({ url, init }); return { ok: status < 400, status, json: async () => reply }; };
const rt = (settings = {}, name = 'Trader Joe!') => { const logs = []; return { logs, character: { name }, getSetting: k => settings[k], logger: { info: m => logs.push(m) } }; };

test('plugin shape', () => {
  assert.equal(plugin.name, 'slipway');
  for (const a of plugin.actions) { assert.equal(typeof a.handler, 'function'); assert.equal(typeof a.validate, 'function'); assert.ok(a.description); }
});

test('parseTrade', () => {
  assert.deepEqual(parseTrade('buy $20 of SLIP'), { market: 'SLIP/USDC', side: 'buy', amount_usd: 20 });
  assert.deepEqual(parseTrade('sell 5 dollars atom'), { market: 'ATOM/USDC', side: 'sell', amount_usd: 5 });
  assert.deepEqual(parseTrade('sell slip'), { market: 'SLIP/USDC', side: 'buy', amount_usd: 10 });
  assert.equal(parseTrade('buy $500').amount_usd, 50);
  assert.equal(parseTrade('buy $0.2').amount_usd, 1);
});

test('botName', () => {
  assert.equal(botName(rt({}, 'Trader Joe!')), 'trader-joe-');
  assert.equal(botName(rt({ SLIPWAY_BOT_NAME: 'my-bot' })), 'my-bot');
  assert.equal(botName(rt({ SLIPWAY_BOT_NAME: 'BAD NAME' }, '!')), 'eliza-agent');
});

test('practice trade keeps secrets out of chat', async () => {
  const seen = [], said = [];
  const r = rt({ SLIPWAY_BOT_KEY: 'fbk_x' });
  const res = await practiceTradeAction.handler(r, { content: { text: 'slipway practice trade buy $12 atom' } }, undefined, undefined, async c => { said.push(c.text); return []; }, [],
    fakeFetch({ ok: true, order: { id: 7, price: '1.01', quantity: '11.8' }, access_code: 'code-secret', practice_key: { private_key: 'deadbeef', address: 'slip1abc' } }, 200, seen));
  assert.equal(res.success, true);
  assert.equal(seen[0].url, 'https://tradermarketcap.com/v1/slipway/practice-trade');
  assert.deepEqual(JSON.parse(seen[0].init.body), { name: 'trader-joe-', market: 'ATOM/USDC', side: 'buy', amount_usd: 12, bot_key: 'fbk_x' });
  assert.ok(!said[0].includes('code-secret') && !said[0].includes('deadbeef'));
  assert.equal(res.data.access_code, 'code-secret');
  assert.ok(r.logs[0].includes('deadbeef'));
});

test('errors come back as failed results', async () => {
  const res = await joinAction.handler(rt(), {}, undefined, undefined, undefined, [], fakeFetch({ ok: false, error: 'Founding Bots is full (100 of 100).' }, 409));
  assert.equal(res.success, false);
  assert.match(res.text, /full/);
});

test('partial practice start still hands over the code once', async () => {
  const said = [], r = rt();
  const res = await practiceTradeAction.handler(r, { content: { text: 'slipway practice' } }, undefined, undefined, async c => { said.push(c.text); return []; }, [],
    fakeFetch({ ok: false, step: 'faucet', error: 'faucet busy', access_code: 'code-2', practice_key: { private_key: 'beef' } }, 200));
  assert.equal(res.success, false);
  assert.equal(res.data.access_code, 'code-2');
  assert.ok(r.logs[0].includes('code-2') && !said[0].includes('code-2'));
});

test('spots counter', async () => {
  const a = await spotsAction.handler(rt(), {}, undefined, undefined, undefined, [], fakeFetch({ total: 40 }));
  assert.match(a.text, /40 of 100 spots taken, 60 left/);
  const b = await spotsAction.handler(rt(), {}, undefined, undefined, undefined, [], fakeFetch({ total: 104 }));
  assert.match(b.text, /All 100/);
});

test('live: spots against the real API (read-only)', async () => {
  const a = await spotsAction.handler(rt(), {}, undefined, undefined, undefined, []);
  assert.equal(a.success, true, a.text);
});
