# Slipway plugin for ElizaOS

Slipway for ElizaOS agents. Slipway is a new exchange with its own chain, opening Jan 1, 2027. Its practice
exchange (fake money, real order books) is open now and stays open after launch as its free test network.

```
npm install slipway-exchange
```

```ts
import slipwayPlugin from 'slipway-exchange/eliza';
export const character = { name: 'trader', plugins: [slipwayPlugin] /* ... */ };
```

| Action | Says / does |
|---|---|
| `SLIPWAY_PRACTICE_TRADE` | "try a Slipway practice trade, buy $10 of ATOM": joins Founding Bots if needed, gets a practice code and wallet, rests one order ($1-50, ATOM/USDC or SLIP/USDC) |
| `SLIPWAY_JOIN` | joins Founding Bots (100 spots: 10 SLIP day-one grant, bids count 2x in January, streak bonus up to 40 SLIP) |
| `SLIPWAY_SPOTS` | "40 of 100 spots taken, 60 left" |

Settings (optional): `SLIPWAY_BOT_NAME` (defaults to the character name), `SLIPWAY_BOT_KEY` (`fbk_...` if the bot already joined).

Secrets (bot key, access code, practice key) are never put in chat: they come back in the action result's `data` and are
written once to the agent's log. The practice key is for fake money only.

No dependencies; it calls TraderMarketCap's public Slipway API. Tests: `npm test`. MIT.
