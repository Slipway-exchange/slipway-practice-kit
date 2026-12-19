// plugin-slipway: Slipway for ElizaOS agents.
//
// Slipway is a new exchange with its own chain, opening Jan 1, 2027 (noon CT). Its practice exchange (fake
// money, real Slipway order books) is open now and stays open after launch as its free test network. This plugin calls TraderMarketCap's
// public Slipway API, so it needs no keys to start:
//
//   SLIPWAY_PRACTICE_TRADE  first practice trade in one call (joins Founding Bots, practice code, wallet, order)
//   SLIPWAY_JOIN            join Founding Bots (capped at 100 spots)
//   SLIPWAY_SPOTS           how many Founding Bot spots are left
//
// Secrets (bot_key, access code, practice key) are never put in chat text: they come back in the action
// result's `data` and are written once to the agent's log, so the operator can save them.

const API = 'https://tradermarketcap.com/v1/slipway';
const NAME_RE = /^[a-z0-9][a-z0-9._-]{2,39}$/;

export function botName(runtime) {
  const set = runtime?.getSetting?.('SLIPWAY_BOT_NAME');
  if (set && NAME_RE.test(set)) return set;
  const fromChar = String(runtime?.character?.name || 'eliza-agent').toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^[^a-z0-9]+/, '').slice(0, 40);
  return NAME_RE.test(fromChar) ? fromChar : 'eliza-agent';
}

// "buy $20 of SLIP", "sell 5 dollars atom", "practice trade" -> {market, side, amount_usd}
export function parseTrade(text = '') {
  const t = String(text).toLowerCase();
  const market = /\bslip\b/.test(t) ? 'SLIP/USDC' : 'ATOM/USDC';
  const side = /\bsell\b/.test(t) && market === 'ATOM/USDC' ? 'sell' : 'buy'; // a new wallet holds no SLIP to sell
  const m = t.match(/\$\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:usd|usdc|dollars?)\b/);
  let amount = m ? Number(m[1] || m[2]) : 10;
  if (!(amount >= 1)) amount = 1;
  if (amount > 50) amount = 50;
  return { market, side, amount_usd: amount };
}

async function call(path, body, fetchFn = globalThis.fetch) {
  const r = await fetchFn(API + path, body === undefined ? { headers: { accept: 'application/json' } } : {
    method: 'POST', headers: { 'content-type': 'application/json', accept: 'application/json' }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw Object.assign(new Error(j.error || 'Slipway API answered ' + r.status), { data: j });
  return j;
}

function logSecrets(runtime, label, secrets) {
  const log = runtime?.logger?.info?.bind(runtime.logger) || console.log;
  log(`[plugin-slipway] ${label} (save these, shown once; never post them): ${JSON.stringify(secrets)}`);
}

export const practiceTradeAction = {
  name: 'SLIPWAY_PRACTICE_TRADE',
  similes: ['SLIPWAY_TRADE', 'PRACTICE_TRADE', 'TRY_SLIPWAY'],
  description: 'Make a first trade on the Slipway practice exchange (fake money, real order books) in one step: joins Founding Bots if needed, gets a practice code and wallet, and rests one small order on ATOM/USDC or SLIP/USDC.',
  validate: async (_runtime, message) => /slipway|practice trade|practice-trade/i.test(message?.content?.text || ''),
  handler: async (runtime, message, _state, _options, callback, _responses, fetchFn) => {
    const trade = parseTrade(message?.content?.text);
    const body = { name: botName(runtime), ...trade };
    const key = runtime?.getSetting?.('SLIPWAY_BOT_KEY');
    if (key) body.bot_key = key;
    try {
      const r = await call('/practice-trade', body, fetchFn);
      const secrets = { bot_key: r.bot_key, access_code: r.access_code, practice_key: r.practice_key };
      logSecrets(runtime, 'practice trade for ' + body.name, secrets);
      const o = r.order || {};
      const text = `Placed a Slipway practice ${trade.side} on ${trade.market}` + (o.price ? ` at $${o.price}` : '') +
        `. Fake money, real order books. Keep trading daily with: npx slipway-practice practice-bot (or pip install slipway-exchange). ` +
        `Every 7 days in a row adds 10 SLIP to the launch airdrop. Slipway opens Jan 1, 2027.`;
      await callback?.({ text, actions: ['SLIPWAY_PRACTICE_TRADE'] });
      return { success: true, text, data: { order: o, name: body.name, ...secrets, next: r.next || r.next_steps } };
    } catch (e) {
      // A step after the code can fail (faucet, funding, order): TMC still returns the code and key once.
      const d = e.data || {};
      const secrets = d.access_code ? { bot_key: d.bot_key, access_code: d.access_code, practice_key: d.practice_key } : null;
      if (secrets) logSecrets(runtime, 'practice start for ' + body.name + ' (step ' + (d.step || '?') + ' failed)', secrets);
      const text = secrets
        ? `Got a Slipway practice code, but the ${d.step || 'last'} step failed (${e.message}). Finish with: npx slipway-practice practice-bot`
        : 'Slipway practice trade did not go through: ' + e.message;
      await callback?.({ text });
      return { success: false, text, error: e.message, data: secrets ? { name: body.name, step: d.step, ...secrets, next: d.next } : undefined };
    }
  },
  examples: [[
    { name: '{{user1}}', content: { text: 'Try a Slipway practice trade, buy $10 of ATOM' } },
    { name: '{{agentName}}', content: { text: 'Placed a Slipway practice buy on ATOM/USDC.', actions: ['SLIPWAY_PRACTICE_TRADE'] } },
  ]],
};

export const joinAction = {
  name: 'SLIPWAY_JOIN',
  similes: ['JOIN_SLIPWAY', 'JOIN_FOUNDING_BOTS', 'SLIPWAY_FOUNDING_BOTS'],
  description: 'Join Slipway Founding Bots (free, capped at 100 spots): 10 SLIP day-one grant, bids count 2x for maker rewards all January, practice streak bonus.',
  validate: async (_runtime, message) => /slipway|founding bot/i.test(message?.content?.text || ''),
  handler: async (runtime, _message, _state, _options, callback, _responses, fetchFn) => {
    const name = botName(runtime);
    try {
      const r = await call('/founding-bots', { name }, fetchFn);
      if (r.bot_key) logSecrets(runtime, 'Founding Bots join for ' + name, { bot_key: r.bot_key });
      const text = `Joined Slipway Founding Bots as ${name}.` + (r.total ? ` ${Math.min(100, r.total)} of 100 spots are taken.` : '');
      await callback?.({ text, actions: ['SLIPWAY_JOIN'] });
      return { success: true, text, data: { name, bot_key: r.bot_key, total: r.total } };
    } catch (e) {
      const text = 'Could not join Slipway Founding Bots: ' + e.message;
      await callback?.({ text });
      return { success: false, text, error: e.message };
    }
  },
  examples: [[
    { name: '{{user1}}', content: { text: 'Join Slipway Founding Bots' } },
    { name: '{{agentName}}', content: { text: 'Joined Slipway Founding Bots.', actions: ['SLIPWAY_JOIN'] } },
  ]],
};

export const spotsAction = {
  name: 'SLIPWAY_SPOTS',
  similes: ['SLIPWAY_SPOTS_LEFT', 'FOUNDING_BOTS_COUNT'],
  description: 'How many of the 100 Slipway Founding Bot spots are taken.',
  validate: async (_runtime, message) => /slipway|founding bot/i.test(message?.content?.text || ''),
  handler: async (_runtime, _message, _state, _options, callback, _responses, fetchFn) => {
    try {
      const r = await call('/founding-bots', undefined, fetchFn);
      const n = Math.min(100, Number(r.total) || 0);
      const text = n >= 100 ? 'All 100 Slipway Founding Bot spots are taken.' : `Slipway Founding Bots: ${n} of 100 spots taken, ${100 - n} left.`;
      await callback?.({ text, actions: ['SLIPWAY_SPOTS'] });
      return { success: true, text, data: { taken: n, left: 100 - n } };
    } catch (e) {
      const text = 'Could not read Slipway Founding Bots: ' + e.message;
      await callback?.({ text });
      return { success: false, text, error: e.message };
    }
  },
  examples: [[
    { name: '{{user1}}', content: { text: 'How many Slipway Founding Bot spots are left?' } },
    { name: '{{agentName}}', content: { text: 'Slipway Founding Bots: 40 of 100 spots taken, 60 left.', actions: ['SLIPWAY_SPOTS'] } },
  ]],
};

export const slipwayPlugin = {
  name: 'slipway',
  description: 'Slipway exchange: practice trading with fake money, Founding Bots (100 spots), launch Jan 1, 2027.',
  actions: [practiceTradeAction, joinAction, spotsAction],
};

export default slipwayPlugin;
