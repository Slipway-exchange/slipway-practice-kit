// Shared by the Agent Hub app (app.mjs) and its MCP server (mcp.mjs): where things live in the data
// folder, and how a bot joins the Slipway practice exchange. Fake money only; no real coins anywhere.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { SlipwayBot, newKey, addressOf, TMC_API } from '../js/slipway-practice.mjs';

export const dataDir = () => {
  const i = process.argv.indexOf('--data');
  const d = i > 0 ? process.argv[i + 1] : process.env.SLIPWAY_DATA || path.join(os.homedir(), '.slipway-practice');
  fs.mkdirSync(d, { recursive: true });
  return d;
};
export const file = (d, name) => path.join(d, name);
export const readJson = (f, dflt = null) => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return dflt; } };
export const writeJson = (f, v, mode = 0o600) => { fs.writeFileSync(f + '.tmp', JSON.stringify(v, null, 1) + '\n', { mode }); fs.renameSync(f + '.tmp', f); };

// The bot's practice key (made once, kept in the data folder).
export function ensureKey(d) {
  const f = file(d, 'bot-key.json');
  if (!fs.existsSync(f)) { const k = newKey(); writeJson(f, { private_key: k, address: addressOf(k) }); }
  return f;
}
// The access code: from Agent Hub's secret store (SLIPWAY_ACCESS_CODE) or the one `join` saved.
export const accessCode = d => process.env.SLIPWAY_ACCESS_CODE || (readJson(file(d, 'account.json')) || {}).access_code || '';
export const settings = d => ({ market: 'atom', ...(readJson(file(d, 'settings.json')) || {}) });
export function bot(d) {
  const code = accessCode(d);
  if (!code) throw new Error('no practice access code yet: call the join tool with a name for your bot first');
  return new SlipwayBot({ keyFile: ensureKey(d), accessCode: code });
}

async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json', 'user-agent': 'slipway-agenthub' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: r.statusText }));
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

// join: Founding Bots (free) -> practice access code -> key -> test money. Secrets stay in the data folder.
export async function join(d, name) {
  if (!/^[a-z0-9][a-z0-9-]{2,39}$/.test(name || '')) throw new Error('name: 3-40 lowercase letters, digits or dashes');
  const acc = readJson(file(d, 'account.json')) || {};
  if (accessCode(d)) return { already: true, name: acc.name, address: bot(d).address };
  if (!acc.bot_key || acc.name !== name) {
    const fb = await post(TMC_API + '/v1/slipway/founding-bots', { name });
    const key = fb.bot_key || fb.key || (fb.bot || {}).bot_key;
    if (!key) throw new Error('Founding Bots did not return a bot_key: ' + JSON.stringify(fb).slice(0, 200));
    Object.assign(acc, { name, bot_key: key }); writeJson(file(d, 'account.json'), acc);
  }
  const pc = await post(TMC_API + '/v1/slipway/practice-code', { name, bot_key: acc.bot_key });
  const code = pc.code || pc.access_code;
  if (!code) throw new Error('no access code in the reply: ' + JSON.stringify(pc).slice(0, 200));
  acc.access_code = code; writeJson(file(d, 'account.json'), acc);
  const b = bot(d);
  const faucet = await b.practiceFaucet().catch(e => ({ error: e.message }));
  return { joined: true, name, address: b.address, faucet };
}
