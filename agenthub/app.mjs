#!/usr/bin/env node
// Slipway practice app for Agent Hub: start (foreground, supervised by the hub) | stop | status | key-info.
// It runs the kit's practice-bot: small two-sided quotes on the practice SLIP/USDC (or ATOM/USDC) book,
// test money from the faucet, open orders cancelled on stop. Fake money only.
import fs from 'node:fs';
import { runPracticeBot } from '../js/slipway-practice.mjs';
import { dataDir, file, readJson, writeJson, bot, settings, ensureKey, accessCode } from './lib.mjs';
import { addressOf, loadKey } from '../js/slipway-practice.mjs';

const d = dataDir();
const cmd = process.argv[2];
const pidFile = file(d, 'app.pid'), stateFile = file(d, 'state.json');
const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };

if (cmd === 'start') {
  const s = settings(d);
  let b;
  try { b = bot(d); } catch (e) { console.error(e.message); process.exit(1); } // not joined yet: plain message
  fs.writeFileSync(pidFile, String(process.pid));
  const st = { started: new Date().toISOString(), address: b.address, market: s.market, quotes: 0, last: '' };
  const beat = () => { st.updated = new Date().toISOString(); writeJson(stateFile, st, 0o644); };
  beat();
  const ac = new AbortController();
  const quit = () => { ac.abort(); setTimeout(() => process.exit(0), 8000); };
  process.on('SIGTERM', quit); process.on('SIGINT', quit);
  const log = line => { console.log(line); st.last = String(line).slice(0, 200); if (/quoting/.test(line)) st.quotes++; beat(); };
  const hb = setInterval(beat, 30000);
  await runPracticeBot(b, { market: s.market === 'atom' ? 1 : 2, signal: ac.signal, log });
  clearInterval(hb); fs.rmSync(pidFile, { force: true });
  process.exit(0);
} else if (cmd === 'stop') {
  const pid = Number(fs.existsSync(pidFile) ? fs.readFileSync(pidFile, 'utf8') : 0);
  if (pid && alive(pid)) {
    process.kill(pid, 'SIGTERM');
    for (let i = 0; i < 40 && alive(pid); i++) await new Promise(r => setTimeout(r, 250));
  }
  fs.rmSync(pidFile, { force: true });
  console.log(JSON.stringify({ stopped: true }));
} else if (cmd === 'status') {
  const pid = Number(fs.existsSync(pidFile) ? fs.readFileSync(pidFile, 'utf8') : 0);
  const st = readJson(stateFile, {});
  const fresh = st.updated && Date.now() - Date.parse(st.updated) < 120000;
  const running = !!(pid && alive(pid) && fresh);
  console.log(JSON.stringify({ running, joined: !!accessCode(d), address: st.address || null, market: settings(d).market, quotes: st.quotes || 0, last: st.last || '', updated: st.updated || null }));
} else if (cmd === 'key-info') {
  // public part of the practice key only (never the private key)
  // read-only: never creates a key
  const f = process.argv.includes('--file') ? process.argv[process.argv.indexOf('--file') + 1] : file(d, 'bot-key.json');
  if (!fs.existsSync(f)) { console.log(JSON.stringify({ note: 'no practice key yet (the join tool makes one)' })); process.exit(0); }
  try { console.log(JSON.stringify({ address: addressOf(loadKey(f)), note: 'Slipway practice key (fake money)' })); }
  catch (e) { console.log(JSON.stringify({ ok: false, error: e.message })); process.exitCode = 1; }
} else {
  console.log('usage: node agenthub/app.mjs start|stop|status|key-info [--data DIR]');
}
