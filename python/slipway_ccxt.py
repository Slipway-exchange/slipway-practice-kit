"""Slipway practice exchange for CCXT-style bots (Python 3.8 or newer; nothing to install).

The same method names and return shapes as a CCXT exchange, so a bot written
for CCXT can trade on the Slipway practice exchange (fake money; free, and
open after launch too) with a config change:

    from slipway_ccxt import Slipway
    ex = Slipway({"apiKey": "<your practice access code>", "keyFile": "bot-key.json"})
    ex.load_markets()
    o = ex.create_order("SLIP/USDC", "limit", "buy", 5, 1.02)   # status "open"
    ex.fetch_order(o["id"], "SLIP/USDC")                        # filled a block later

camelCase names work too (ex.createOrder, ex.fetchOrder, ...).

With the ccxt package installed, register() also adds "slipway" to ccxt and
ccxt.async_support as a real ccxt exchange class, which is how Freqtrade (and
any bot that does getattr(ccxt, name)) finds it. See ../freqtrade/.

Slipway is a batch auction: every 2 seconds each market trades once, all at
one price. An order never fills inside create_order: it comes back with status
"open" and filled 0, and fills show up through fetch_order, fetch_my_trades and
fetch_open_orders from the block the order lands in. Public trades have no
taker side (side None) and there is one per market per block.

The practice API lists only open orders, so this class keeps a journal of the
orders it places and the fills it sees on the block stream. Pass journalFile
to keep it across restarts (Freqtrade needs that).
"""

import http.client
import json
import math
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import slipway_practice as slipway_bot

# ---- errors: ccxt's own classes when ccxt is installed, look-alikes when not ----
try:
    from ccxt.base.errors import (BaseError, ExchangeError, AuthenticationError, PermissionDenied, ArgumentsRequired,
                                  BadRequest, BadSymbol, InsufficientFunds, InvalidOrder, OrderNotFound, NotSupported,
                                  NetworkError, ExchangeNotAvailable, RequestTimeout, DDoSProtection, RateLimitExceeded)
    HAVE_CCXT = True
except ImportError:  # pragma: no cover - exercised when ccxt isn't installed
    HAVE_CCXT = False

    class BaseError(Exception): pass
    class ExchangeError(BaseError): pass
    class AuthenticationError(ExchangeError): pass
    class PermissionDenied(AuthenticationError): pass
    class ArgumentsRequired(ExchangeError): pass
    class BadRequest(ExchangeError): pass
    class BadSymbol(BadRequest): pass
    class InsufficientFunds(ExchangeError): pass
    class InvalidOrder(ExchangeError): pass
    class OrderNotFound(InvalidOrder): pass
    class NotSupported(ExchangeError): pass
    class NetworkError(BaseError): pass
    class ExchangeNotAvailable(NetworkError): pass
    class RequestTimeout(NetworkError): pass
    class DDoSProtection(NetworkError): pass
    class RateLimitExceeded(DDoSProtection): pass

UNIT = 1_000_000           # 1 token = 1,000,000 base units
MAX_TAKER_FEE = 0.0004     # reserve held on top of a buy for its fee
TIMEFRAMES = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}


def _from_base(q):
    return int(q) / UNIT if q is not None else 0.0


def _iso(ms):
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (ms % 1000)


def _parse_time(s):
    """RFC 3339 (with nanoseconds, as CometBFT writes it) -> milliseconds."""
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if "." in s:
        head, rest = s.split(".", 1)
        frac, tz = (rest[:rest.index("+")], rest[rest.index("+"):]) if "+" in rest else (rest, "")
        s = head + "." + (frac + "000000")[:6] + tz
    try:
        return int(datetime.fromisoformat(s).timestamp() * 1000)
    except ValueError:
        return None


def map_error(msg):
    """A chain or bot API error -> the CCXT error a bot expects."""
    import re
    m = str(msg or "unknown error")
    if re.search(r"insufficient funds|smaller than", m, re.I):
        return InsufficientFunds(m)
    if re.search(r"no order \d+|not found", m, re.I) and "order" in m.lower():
        return OrderNotFound(m)
    if re.search(r"authorization|unauthorized|only the order's owner", m, re.I):
        return PermissionDenied(m)
    if re.search(r"at least \$1|orders open in this market|price must|quantity must|side must|no market|halted|closed|can't trade", m, re.I):
        return InvalidOrder(m)
    if re.search(r"access code|opens to Founding Bots", m, re.I):
        return AuthenticationError(m)
    if re.search(r"too many|slow down|rate", m, re.I):
        return RateLimitExceeded(m)
    if re.search(r"not reachable", m, re.I):
        return ExchangeNotAvailable(m)
    return ExchangeError(m)


def _camel(name):
    head, *rest = name.split("_")
    return head + "".join(w[:1].upper() + w[1:] for w in rest)


def _trim(s):
    return s.rstrip("0").rstrip(".") if "." in s else s


class Slipway:
    """The CCXT-style client. Config keys follow CCXT: apiKey (your practice access code), privateKey (key hex)
    or keyFile (bot-key.json from slipway_practice.py new-key), plus apiUrl, journalFile, options."""

    id = "slipway"
    name = "Slipway"
    version = "v1"

    def __init__(self, config=None):
        config = dict(config or {})
        self.urls = {"api": (config.get("apiUrl") or (config.get("urls") or {}).get("api") or os.environ.get("SLIPWAY_API")
                             or slipway_bot.PRACTICE_API).rstrip("/"), "www": "https://slipway.exchange"}
        self.rateLimit = 50
        self.enableRateLimit = config.get("enableRateLimit", True)
        self.precisionMode = 4  # ccxt TICK_SIZE
        self.timeframes = {t: t for t in TIMEFRAMES}
        self.has = {
            "spot": True, "margin": False, "swap": False, "future": False, "option": False,
            "fetchMarkets": True, "loadMarkets": True, "fetchCurrencies": False,
            "fetchTicker": True, "fetchTickers": True, "fetchOrderBook": True, "fetchL2OrderBook": True,
            "fetchTrades": True, "fetchOHLCV": True, "fetchBalance": True, "fetchTradingFees": True,
            "createOrder": True, "createLimitOrder": True,
            "createMarketOrder": True,  # an immediate (IOC) order with a worst price; see create_order
            "createPostOnlyOrder": False, "createStopOrder": False, "createTriggerOrder": False, "createReduceOnlyOrder": False,
            "editOrder": False, "cancelOrder": True, "cancelAllOrders": True, "cancelOrders": True,
            "fetchOrder": True, "fetchOrders": True, "fetchOpenOrders": True, "fetchClosedOrders": True,
            "fetchCanceledOrders": True, "fetchMyTrades": True, "fetchBidsAsks": False,
            "withdraw": False, "deposit": False, "fetchDepositAddress": False, "transfer": False,
            "ws": False, "watchOHLCV": False, "watchOrderBook": False, "watchTrades": False,
        }
        self.options = {
            # Built here (strict bots like Freqtrade only accept True in has, so these are True there):
            # market orders (IOC + worst price), candles (from trades), order status and my trades (the journal).
            "emulated": ["createMarketOrder", "fetchOHLCV", "fetchOrder", "fetchOrders", "fetchClosedOrders", "fetchCanceledOrders", "fetchMyTrades"],
            "blockSeconds": 2,
            "instantFills": False,
            "marketSlippage": 0.05,    # market orders never go past last price +/- 5%
            "pricePrecision": 0.000001,
            "minOrderValue": 1,        # the chain refuses orders under $1
            "watchFills": True,        # follow the block stream for fills
            "fillEmptyCandles": True,  # flat zero-volume candles for minutes with no trade, up to now
            "referencePrice": True,    # fetch_ticker adds indexPrice: the outside price from TraderMarketCap (cached 60 s)
        }
        self.options.update(config.get("options") or {})
        self._tmc = slipway_bot.Reference(agent="slipway-ccxt/" + slipway_bot.KIT_VERSION)
        self.walletAddress = None  # the key trades its own wallet
        self.privateKey = config.get("privateKey")
        self.keyFile = config.get("keyFile")
        self.apiKey = config.get("apiKey") or config.get("accessCode") or os.environ.get("SLIPWAY_ACCESS_CODE", "")
        self.journalFile = config.get("journalFile")
        self.timeout = config.get("timeout", 30000)
        self.markets = None
        self.markets_by_id = None
        self.symbols = []
        self.ids = []
        self._bot = None
        self._last = 0.0
        self._lock = threading.RLock()
        self._journal = {"orders": {}, "fills": [], "trades": {}}
        self._load_journal()
        self._watch = None
        self._save_timer = None
        for n in dir(self):  # camelCase aliases, as ccxt has
            if not n.startswith("_") and "_" in n and callable(getattr(self, n)):
                setattr(self, _camel(n), getattr(self, n))

    # ---- plumbing ----

    @property
    def bot(self):
        if self._bot is None:
            if not self.privateKey and not self.keyFile:
                raise AuthenticationError("this call needs your key: pass privateKey (hex) or keyFile")
            key = bytes.fromhex(self.privateKey) if self.privateKey else None
            self._bot = slipway_bot.SlipwayBot(api=self.urls["api"], key_file=self.keyFile or "bot-key.json", private_key=key,
                                               access_code=self.apiKey)
        return self._bot

    @property
    def owner(self):
        if self.privateKey or self.keyFile:
            return self.bot.address
        return None

    def _need_owner(self):
        o = self.owner
        if not o:
            raise ArgumentsRequired("pass your key (privateKey or keyFile)")
        return o

    def _headers(self):
        return {"Authorization": "Bearer " + self.apiKey} if self.apiKey else {}

    def _throttle(self):
        if not self.enableRateLimit:
            return
        with self._lock:
            wait = self._last + self.rateLimit / 1000 - time.time()
            self._last = time.time() + max(0.0, wait)
        if wait > 0:
            time.sleep(wait)

    def request(self, path):
        self._throttle()
        req = urllib.request.Request(self.urls["api"] + path, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout / 1000) as r:
                j = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                err = json.load(e).get("error") or str(e)
            except Exception:
                err = str(e)
            if e.code == 429:
                raise RateLimitExceeded(err)
            if e.code in (401, 403):
                raise AuthenticationError(err)
            raise map_error(err)
        except (urllib.error.URLError, OSError) as e:
            if "timed out" in str(e):
                raise RequestTimeout("slipway GET %s timed out" % path)
            raise NetworkError("slipway GET %s: %s" % (path, e))
        if isinstance(j, dict) and j.get("error"):
            raise map_error(j["error"])
        return j

    def milliseconds(self):
        return int(time.time() * 1000)

    def iso8601(self, ms):
        return _iso(ms)

    # ---- markets ----

    def fetch_markets(self, params=None):
        markets = self.request("/v1/markets")["markets"]
        tier = None
        try:
            tiers = self.request("/v1/fees").get("tiers") or []
            tier = tiers[0] if tiers else None
        except BaseError:
            pass
        return [self._parse_market(m, tier) for m in markets]

    def _parse_market(self, m, tier):
        tick = self.options["pricePrecision"]
        return {
            "id": str(m["id"]), "numericId": int(m["id"]), "symbol": m["symbol"] + "/USDC", "base": m["symbol"], "quote": "USDC",
            "settle": None, "baseId": m["base_denom"], "quoteId": "uusdc", "settleId": None,
            "type": "spot", "spot": True, "margin": False, "swap": False, "future": False, "option": False, "contract": False,
            "linear": None, "inverse": None, "contractSize": None, "expiry": None, "expiryDatetime": None, "strike": None, "optionType": None,
            "active": m.get("status") != "halted",  # closed markets take orders that wait for the open
            "taker": tier["taker_millionths"] / 1e6 if tier and "taker_millionths" in tier else 0.0004,
            "maker": tier["maker_millionths"] / 1e6 if tier and "maker_millionths" in tier else 0.00015,
            "percentage": True, "tierBased": True, "feeSide": "quote",
            "precision": {"amount": 1 / UNIT, "price": tick, "cost": 1 / UNIT, "base": 1 / UNIT, "quote": 1 / UNIT},
            "limits": {"amount": {"min": 1 / UNIT, "max": None}, "price": {"min": tick, "max": None},
                       "cost": {"min": self.options["minOrderValue"], "max": None}, "leverage": {"min": None, "max": None}},
            "created": None, "margin_modes": {"cross": False, "isolated": False},
            "info": m,
        }

    def load_markets(self, reload=False, params=None):
        if self.markets and not reload:
            return self.markets
        lst = self.fetch_markets()
        self.markets = {m["symbol"]: m for m in lst}
        self.markets_by_id = {m["id"]: [m] for m in lst}
        self.symbols = sorted(self.markets)
        self.ids = [m["id"] for m in lst]
        return self.markets

    def market(self, symbol):
        if not self.markets:
            raise ExchangeError("markets not loaded; call load_markets() first")
        m = self.markets.get(symbol) or (self.markets_by_id.get(str(symbol)) or [None])[0]
        if not m:
            raise BadSymbol("slipway does not have market symbol %s" % symbol)
        return m

    def _by_id(self, mid):
        return ((self.markets_by_id or {}).get(str(mid)) or [None])[0]

    def amount_to_precision(self, symbol, amount):
        s = "%.12f" % float(amount)
        w, f = s.split(".")
        return _trim(w + "." + f[:6])  # truncate to 6 decimals

    def price_to_precision(self, symbol, price):
        tick = self.market(symbol)["precision"]["price"]
        dec = max(0, round(-math.log10(tick)))
        return _trim(("%." + str(dec) + "f") % (round(float(price) / tick) * tick))

    # ---- public data ----

    def fetch_order_book(self, symbol, limit=None, params=None):
        self.load_markets()
        m = self.market(symbol)
        b = self.request("/v1/book?market=%d" % m["numericId"])
        side = lambda ls: [[float(l["price"]), _from_base(l["quantity"])] for l in (ls[:limit] if limit else ls)]
        now = self.milliseconds()
        return {"symbol": m["symbol"], "bids": side(b.get("bids") or []), "asks": side(b.get("asks") or []),
                "timestamp": now, "datetime": _iso(now), "nonce": None}

    def fetch_l2_order_book(self, symbol, limit=None, params=None):
        return self.fetch_order_book(symbol, limit)

    def _parse_trade(self, t, m):
        ms = _parse_time(t.get("time"))
        price, amount = float(t["price"]), _from_base(t["volume"])
        return {"id": str(t["height"]), "order": None, "info": t, "timestamp": ms, "datetime": _iso(ms), "symbol": m["symbol"],
                "type": None, "side": None,  # a batch auction has no taker side
                "takerOrMaker": None, "price": price, "amount": amount, "cost": price * amount, "fee": None, "fees": []}

    def fetch_trades(self, symbol, since=None, limit=None, params=None):
        """One trade per block (the batch): the bot API's recent ones plus any this class saw on the stream."""
        self.load_markets()
        m = self.market(symbol)
        self._remember_trades(m["numericId"], self.request("/v1/trades?market=%d" % m["numericId"])["trades"])
        out = [self._parse_trade(t, m) for t in self._trades_of(m["numericId"])]
        if since is not None:
            out = [t for t in out if t["timestamp"] is not None and t["timestamp"] >= since]
        return out[-limit:] if limit else out

    def _remember_trades(self, market, trades):
        with self._lock:
            have = self._journal["trades"].setdefault(str(market), [])
            seen = {t["height"] for t in have}
            added = False
            for t in trades:
                if t["height"] not in seen:
                    have.append({"height": t["height"], "time": t.get("time"), "price": t["price"], "volume": t["volume"]})
                    seen.add(t["height"])
                    added = True
            if added:
                have.sort(key=lambda t: t["height"])
                del have[:-50000]
                self._save_journal()

    def _trades_of(self, market):
        with self._lock:
            return list(self._journal["trades"].get(str(market), []))

    def fetch_ohlcv(self, symbol, timeframe="1m", since=None, limit=None, params=None):
        """Candles built from the batch trades this class knows; minutes with no trade get a flat candle at the last price."""
        sec = TIMEFRAMES.get(timeframe)
        if not sec:
            raise NotSupported("slipway timeframes: " + ", ".join(TIMEFRAMES))
        step = sec * 1000
        candles = {}
        for t in self.fetch_trades(symbol):
            if t["timestamp"] is None:
                continue
            k = t["timestamp"] // step * step
            c = candles.get(k)
            if not c:
                candles[k] = [k, t["price"], t["price"], t["price"], t["price"], t["amount"]]
            else:
                c[2], c[3], c[4] = max(c[2], t["price"]), min(c[3], t["price"]), t["price"]
                c[5] += t["amount"]
        out = [candles[k] for k in sorted(candles)]
        if out and self.options.get("fillEmptyCandles", True):
            filled, now_k = [out[0]], self.milliseconds() // step * step
            for c in out[1:] + [None]:
                nxt = c[0] if c else now_k + step
                k = filled[-1][0] + step
                while k < nxt and len(filled) < 100000:
                    close = filled[-1][4]
                    filled.append([k, close, close, close, close, 0.0])
                    k += step
                if c:
                    filled.append(c)
            out = filled
        if since is not None:
            out = [c for c in out if c[0] >= since]
        if limit:
            out = out[:limit] if since is not None else out[-limit:]
        return out

    def fetch_ticker(self, symbol, params=None):
        self.load_markets()
        m = self.market(symbol)
        book = self.fetch_order_book(symbol, 1)
        trades = self.fetch_trades(symbol)
        row = next((x for x in self.request("/v1/markets")["markets"] if str(x["id"]) == m["id"]), m["info"])
        now = self.milliseconds()
        day = [t for t in trades if t["timestamp"] is not None and t["timestamp"] >= now - 86400000]
        last = float(row["last_price"]) or None
        opn = day[0]["price"] if day else None
        base_vol = sum(t["amount"] for t in day)
        quote_vol = sum(t["cost"] for t in day)
        return {
            "symbol": m["symbol"], "timestamp": now, "datetime": _iso(now),
            "high": max((t["price"] for t in day), default=None), "low": min((t["price"] for t in day), default=None),
            "bid": book["bids"][0][0] if book["bids"] else None, "bidVolume": book["bids"][0][1] if book["bids"] else None,
            "ask": book["asks"][0][0] if book["asks"] else None, "askVolume": book["asks"][0][1] if book["asks"] else None,
            "vwap": quote_vol / base_vol if base_vol else None, "open": opn, "close": last, "last": last, "previousClose": None,
            "change": last - opn if opn is not None and last is not None else None,
            "percentage": (last - opn) / opn * 100 if opn and last is not None else None,
            "average": (opn + last) / 2 if opn is not None and last is not None else None,
            "baseVolume": base_vol, "quoteVolume": quote_vol,
            # indexPrice: the coin's price everywhere else (TraderMarketCap), None if unknown or unreachable.
            "indexPrice": self._index_price(m), "markPrice": None,
            # 24h figures come from the trades the bot API and this journal hold.
            "info": dict(row, trades_counted=len(day)),
        }

    def _index_price(self, m):
        if not self.options.get("referencePrice", True):
            return None
        try:
            return self._tmc.fair(m["base"])
        except Exception:  # noqa: BLE001 - the ticker never fails because of the outside price
            return None

    def fetch_tickers(self, symbols=None, params=None):
        self.load_markets()
        return {s: self.fetch_ticker(s) for s in (symbols or self.symbols)}

    # ---- account ----

    def fetch_trading_fees(self, params=None):
        self.load_markets()
        f = self.request("/v1/fees?address=" + self._need_owner())
        first = self.markets[self.symbols[0]] if self.symbols else {"taker": 0.0004, "maker": 0.00015}

        def pct(v, d):
            try:
                return round(float(str(v).rstrip("%")) / 100, 12)
            except (TypeError, ValueError):
                return d
        yours = f.get("yours") or {}
        taker, maker = pct(yours.get("taker"), first["taker"]), pct(yours.get("maker"), first["maker"])
        return {s: {"info": f, "symbol": s, "maker": maker, "taker": taker, "percentage": True, "tierBased": True} for s in self.symbols}

    def fetch_balance(self, params=None):
        self.load_markets()
        owner = self._need_owner()
        balances = self.request("/v1/balances?address=" + owner)["balances"]
        orders = self.request("/v1/orders?owner=" + owner)["orders"]

        def name_of(d):
            if d == "uusdc":
                return "USDC"
            return next((m["base"] for m in self.markets.values() if m["baseId"] == d), d)
        acc = {}

        def add(code, k, v):
            acc.setdefault(code, {"free": 0.0, "used": 0.0, "total": 0.0})[k] += v
        for d, a in balances.items():
            add(name_of(d), "free", _from_base(a))
        # Funds held by open orders have left the wallet (the exchange holds them), so they show as used.
        for o in orders:
            m = self._by_id(o["market"])
            if not m:
                continue
            if o["side"] == "sell":
                add(m["base"], "used", _from_base(o["quantity"]))
            else:
                cost = math.ceil(float(o["price"]) * int(o["quantity"]))
                add("USDC", "used", _from_base(cost + math.ceil(cost * MAX_TAKER_FEE)))
        out = {"info": {"balances": balances, "orders": orders}, "free": {}, "used": {}, "total": {}}
        for code, b in acc.items():
            b["total"] = b["free"] + b["used"]
            out[code] = b
            out["free"][code], out["used"][code], out["total"][code] = b["free"], b["used"], b["total"]
        out["timestamp"] = self.milliseconds()
        out["datetime"] = _iso(out["timestamp"])
        return out

    # ---- orders ----

    def create_order(self, symbol, type, side, amount, price=None, params=None):
        """A limit order (or an emulated market order). Returns status "open": it trades in its block's auction.
        params["timeInForce"]: "GTC" (default) or "IOC" (this block only; the rest is returned).
        type "market": IOC at a worst price of price (if given) or just past the
        waiting orders it needs (0.25%), never beyond last +/- options["marketSlippage"]."""
        params = params or {}
        self.load_markets()
        m = self.market(symbol)
        if side not in ("buy", "sell"):
            raise InvalidOrder("side must be buy or sell")
        if params.get("postOnly") or params.get("timeInForce") == "PO":
            raise NotSupported("slipway has no post-only orders: an order is a maker when it waited at least one block")
        if params.get("timeInForce") == "FOK":
            raise NotSupported("slipway has no fill-or-kill orders; use IOC")
        if any(params.get(k) for k in ("stopPrice", "triggerPrice", "stopLossPrice", "takeProfitPrice")):
            raise NotSupported("slipway has no stop or trigger orders")
        if params.get("reduceOnly"):
            raise NotSupported("slipway is spot only")
        immediate = params.get("timeInForce") == "IOC"
        if type == "market":
            immediate = True
            if price is None:
                row = next((x for x in self.request("/v1/markets")["markets"] if str(x["id"]) == m["id"]), None)
                last = float(row["last_price"]) if row else 0
                if not last:
                    raise InvalidOrder("no last price yet in %s; a market order needs a price (the worst you accept)" % symbol)
                slip = self.options["marketSlippage"]
                far = last * (1 + slip) if side == "buy" else last * (1 - slip)
                # Only as far as the book needs: an order alone in its block can settle halfway to its limit, so a loose one costs money.
                price, need = far, float(amount)
                for level, size in self.fetch_order_book(symbol)["asks" if side == "buy" else "bids"]:
                    need -= size
                    if need <= 1e-9:
                        tight = level * (1.0025 if side == "buy" else 0.9975)
                        price = min(far, tight) if side == "buy" else max(far, tight)
                        break
        elif type != "limit":
            raise NotSupported("slipway order types: limit, market (emulated as IOC with a worst price)")
        if price is None:
            raise ArgumentsRequired("a limit order needs a price")
        qty, px = self.amount_to_precision(symbol, amount), self.price_to_precision(symbol, price)
        if not float(qty) > 0:
            raise InvalidOrder("amount rounds to 0 (6 decimals)")
        if float(qty) * float(px) < self.options["minOrderValue"]:
            raise InvalidOrder("orders must be worth at least $%s" % self.options["minOrderValue"])
        self._start_watch()  # see the fills of the block this order lands in
        before = None
        if not (self._watch and self._watch["connected"]):
            before = {o["id"] for o in self.request("/v1/orders?owner=%s&market=%d" % (self._need_owner(), m["numericId"]))["orders"]}
        try:
            r = self.bot.place(m["numericId"], side, px, qty, immediate)
        except slipway_bot.SlipwayError as e:
            raise map_error(str(e))
        except urllib.error.URLError as e:
            raise NetworkError(str(e))
        if r.get("ok") is False or r.get("error"):
            raise map_error(r.get("error") or r.get("log"))
        oid = r.get("order_id")
        if oid is None:
            oid = self._find_new_order(m, side, px, slipway_bot.to_base(qty), before, r.get("hash"))
        rec = {"id": str(oid), "market": m["numericId"], "side": side, "type": type, "price": px, "amount": slipway_bot.to_base(qty),
               "immediate": immediate, "placed_height": r.get("height"), "timestamp": self.milliseconds(), "canceled": False,
               "watched": bool(self._watch and self._watch["connected"]), "hash": r.get("hash"), "clientOrderId": params.get("clientOrderId")}
        with self._lock:
            self._journal["orders"][rec["id"]] = rec
            self._save_journal()
        return self._order_from(rec, "open", rec["amount"])

    def create_limit_order(self, symbol, side, amount, price, params=None):
        return self.create_order(symbol, "limit", side, amount, price, params)

    def create_market_order(self, symbol, side, amount, price=None, params=None):
        return self.create_order(symbol, "market", side, amount, price, params)

    def _find_new_order(self, m, side, px, qty, before, tx_hash):
        """The transaction went out but its block wasn't seen in the bot API's wait: find the order it made."""
        for _ in range(5):
            time.sleep(self.options["blockSeconds"])
            for o in self.request("/v1/orders?owner=%s&market=%d" % (self._need_owner(), m["numericId"]))["orders"]:
                if (before is None or o["id"] not in before) and o["side"] == side and float(o["price"]) == float(px) \
                        and o["quantity"] == qty and str(o["id"]) not in self._journal["orders"]:
                    return o["id"]
        raise RequestTimeout("order sent (tx %s) but its id is not known yet; check fetch_open_orders" % tx_hash)

    def _open_orders(self, market=None):
        q = "/v1/orders?owner=" + self._need_owner() + ("&market=%d" % market if market else "")
        return self.request(q)["orders"]

    def cancel_order(self, id, symbol=None, params=None):
        self.load_markets()
        sid = str(id)
        o = next((x for x in self._open_orders() if str(x["id"]) == sid), None)
        if not o:
            raise OrderNotFound("no open order %s (it may already be filled or canceled)" % sid)
        try:
            r = self.bot.cancel(int(id))
        except slipway_bot.SlipwayError as e:
            raise map_error(str(e))
        if r.get("ok") is False or r.get("error"):
            raise map_error(r.get("error") or r.get("log"))
        with self._lock:
            rec = self._journal["orders"].get(sid) or self._rec_from_open(o)
            rec.update(canceled=True, remaining_at_cancel=o["quantity"], canceled_at=self.milliseconds())
            self._journal["orders"][sid] = rec
            self._save_journal()
        return self._order_from(rec, "canceled", o["quantity"])

    def cancel_orders(self, ids, symbol=None, params=None):
        return [self.cancel_order(i, symbol, params) for i in ids]

    def cancel_all_orders(self, symbol=None, params=None):
        self.load_markets()
        market = self.market(symbol)["numericId"] if symbol else None
        open_ = self._open_orders(market)
        for r in self.bot.cancel_all(market):
            if r.get("ok") is False or r.get("error"):
                raise map_error(r.get("error") or r.get("log"))
        out = []
        with self._lock:
            for o in open_:
                rec = self._journal["orders"].get(str(o["id"])) or self._rec_from_open(o)
                rec.update(canceled=True, remaining_at_cancel=o["quantity"], canceled_at=self.milliseconds())
                self._journal["orders"][rec["id"]] = rec
                out.append(self._order_from(rec, "canceled", o["quantity"]))
            self._save_journal()
        return out

    @staticmethod
    def _rec_from_open(o):
        return {"id": str(o["id"]), "market": o["market"], "side": o["side"], "type": "limit", "price": o["price"], "amount": None,
                "immediate": False, "placed_height": o.get("placed_height"), "timestamp": None, "canceled": False, "watched": False}

    def fetch_open_orders(self, symbol=None, since=None, limit=None, params=None):
        self.load_markets()
        market = self.market(symbol)["numericId"] if symbol else None
        out = [self._order_from(self._journal["orders"].get(str(o["id"])) or self._rec_from_open(o), "open", o["quantity"],
                                placed_height=o.get("placed_height")) for o in self._open_orders(market)]
        if since is not None:
            out = [o for o in out if o["timestamp"] is None or o["timestamp"] >= since]
        return out[:limit] if limit else out

    def fetch_order(self, id, symbol=None, params=None):
        """Open orders come from the chain; for the rest the journal says what happened."""
        self.load_markets()
        sid = str(id)
        o = next((x for x in self._open_orders() if str(x["id"]) == sid), None)
        rec = self._journal["orders"].get(sid)
        if o:
            return self._order_from(rec or self._rec_from_open(o), "open", o["quantity"], placed_height=o.get("placed_height"))
        if rec:
            return self._closed_order(rec)
        fills = self._fills_of(sid)
        if fills:
            f = fills[0]
            r = {"id": sid, "market": f["market"], "side": f["side"], "type": "limit", "price": f["price"],
                 "amount": str(sum(int(x["quantity"]) for x in fills)), "immediate": False, "canceled": False, "watched": True}
            return self._order_from(r, "closed", "0")
        raise OrderNotFound("order %s is not open and this journal has no record of it%s" %
                            (sid, "" if self.journalFile else " (pass journalFile to keep orders across restarts)"))

    def _settled(self, rec):
        """An order just left the book, but the bot API publishes a block's fills a moment after the chain
        state changes. Wait until the stream has passed one more block (at most 10 s) before saying how it ended."""
        w = self._watch
        if not w or not w["connected"] or rec.get("canceled"):
            return True
        if rec.get("missing_at") is None:
            rec["missing_at"], rec["missing_ms"] = w.get("height", 0), self.milliseconds()
        return w.get("height", 0) > rec["missing_at"] or self.milliseconds() - rec["missing_ms"] > 10000

    def _closed_order(self, rec):
        filled = sum(int(f["quantity"]) for f in self._fills_of(rec["id"]))
        amount = int(rec["amount"]) if rec.get("amount") is not None else None
        if not rec.get("canceled") and not (amount is not None and filled >= amount) and not self._settled(rec):
            return self._order_from(rec, "open", str(max(0, (amount if amount is not None else filled) - filled)), filled_base=filled,
                                    reason="left the book; waiting one block for its fills")
        if rec.get("canceled"):
            done = amount - int(rec["remaining_at_cancel"]) if amount is not None and rec.get("remaining_at_cancel") is not None else filled
            return self._order_from(rec, "canceled", str((amount if amount is not None else done) - done), filled_base=done)
        if amount is not None and filled >= amount:
            return self._order_from(rec, "closed", "0", filled_base=filled)
        rest = str((amount if amount is not None else filled) - filled)
        if rec.get("immediate"):
            return self._order_from(rec, "canceled", rest, filled_base=filled,
                                    reason="immediate order: the unfilled rest was returned after its block")
        if rec.get("watched") and not rec.get("gap"):
            return self._order_from(rec, "canceled", rest, filled_base=filled,
                                    reason="left the book without a fill seen here; canceled outside this bot")
        # Not watched the whole time: a resting order only leaves the book by filling or a cancel, and we didn't cancel it.
        return self._order_from(rec, "closed", "0", filled_base=amount if amount is not None else filled, inferred=True)

    def _fills_of(self, oid):
        with self._lock:
            return [f for f in self._journal["fills"] if str(f["order"]) == str(oid)]

    def _order_from(self, rec, status, remaining, filled_base=None, placed_height=None, reason=None, inferred=False):
        m = self._by_id(rec["market"])
        fills = self._fills_of(rec["id"])
        fq = sum(int(f["quantity"]) for f in fills)
        amount_base = int(rec["amount"]) if rec.get("amount") is not None else int(remaining or 0) + fq
        filled = filled_base if filled_base is not None else max(0, amount_base - int(remaining or 0))
        fcost = sum(int(f["quantity"]) * float(f["price"]) for f in fills)
        average = fcost / fq if fq else (float(rec["price"]) if filled else None)
        fee_cost = _from_base(sum(int(f.get("fee") or 0) for f in fills))
        last_fill = _parse_time(fills[-1].get("time")) if fills else None
        info = dict(rec, batch_auction=True)
        if placed_height is not None:
            info["placed_height"] = placed_height
        if reason:
            info["reason"] = reason
        if inferred:
            info["inferred"] = True
        return {
            "id": rec["id"], "clientOrderId": rec.get("clientOrderId"), "timestamp": rec.get("timestamp"), "datetime": _iso(rec.get("timestamp")),
            "lastTradeTimestamp": last_fill, "lastUpdateTimestamp": last_fill or rec.get("canceled_at"), "status": status,
            "symbol": m["symbol"] if m else None, "type": rec.get("type") or "limit", "timeInForce": "IOC" if rec.get("immediate") else "GTC",
            "postOnly": False, "reduceOnly": False, "side": rec["side"], "price": float(rec["price"]), "triggerPrice": None, "stopPrice": None,
            "amount": _from_base(amount_base), "filled": _from_base(filled), "remaining": _from_base(int(remaining or 0)),
            "cost": fcost / UNIT if fq else _from_base(filled) * float(rec["price"]), "average": average,
            "fee": {"cost": fee_cost, "currency": "USDC"}, "fees": [{"cost": fee_cost, "currency": "USDC"}],
            "trades": [self._my_trade(f, rec) for f in fills], "info": info,
        }

    def _my_trade(self, f, rec=None):
        m = self._by_id(f["market"])
        ms = _parse_time(f.get("time"))
        price, amount = float(f["price"]), _from_base(f["quantity"])
        placed = (rec or self._journal["orders"].get(str(f["order"])) or {}).get("placed_height")
        tm = None if placed is None or f.get("height") is None else ("maker" if f["height"] > placed else "taker")
        fee = {"cost": _from_base(f.get("fee") or 0), "currency": "USDC"}
        return {"id": "%s-%s" % (f.get("height"), f["order"]), "order": str(f["order"]), "info": f, "timestamp": ms, "datetime": _iso(ms),
                "symbol": m["symbol"] if m else None, "type": (rec or {}).get("type") or "limit", "side": f["side"],
                "takerOrMaker": tm, "price": price, "amount": amount, "cost": price * amount, "fee": fee, "fees": [fee]}

    def fetch_orders(self, symbol=None, since=None, limit=None, params=None):
        self.load_markets()
        market = self.market(symbol)["numericId"] if symbol else None
        open_ = self.fetch_open_orders(symbol)
        ids = {o["id"] for o in open_}
        with self._lock:
            recs = [r for r in self._journal["orders"].values() if r["id"] not in ids and (not market or r["market"] == market)]
        out = open_ + [self._closed_order(r) for r in recs]
        if since is not None:
            out = [o for o in out if o["timestamp"] is None or o["timestamp"] >= since]
        out.sort(key=lambda o: o["timestamp"] or 0)
        return out[-limit:] if limit else out

    def fetch_closed_orders(self, symbol=None, since=None, limit=None, params=None):
        return [o for o in self.fetch_orders(symbol, since, limit) if o["status"] == "closed"]

    def fetch_canceled_orders(self, symbol=None, since=None, limit=None, params=None):
        return [o for o in self.fetch_orders(symbol, since, limit) if o["status"] == "canceled"]

    def fetch_my_trades(self, symbol=None, since=None, limit=None, params=None):
        """Your fills seen on the block stream (kept in the journal)."""
        params = params or {}
        self.load_markets()
        self._start_watch()
        market = self.market(symbol)["numericId"] if symbol else None
        with self._lock:
            fills = [f for f in self._journal["fills"] if not market or f["market"] == market]
        out = [self._my_trade(f) for f in fills]
        if params.get("orderId") is not None:
            out = [t for t in out if t["order"] == str(params["orderId"])]
        if since is not None:
            out = [t for t in out if t["timestamp"] is not None and t["timestamp"] >= since]
        return out[-limit:] if limit else out

    def fetch_order_trades(self, id, symbol=None, since=None, limit=None, params=None):
        return self.fetch_my_trades(symbol, since, limit, dict(params or {}, orderId=id))

    # ---- not on Slipway ----
    def edit_order(self, *a, **k):
        raise NotSupported("slipway has no edit: cancel and place in one transaction with the kit's batch")

    def withdraw(self, *a, **k):
        raise NotSupported("the practice kit can't send or withdraw")

    def fetch_deposit_address(self, *a, **k):
        raise NotSupported("practice coins come from the faucet: slipway_practice.SlipwayBot.practice_faucet()")

    def set_leverage(self, *a, **k):
        raise NotSupported("slipway is spot only")

    # ---- the block stream: fills and trades as they happen ----

    def _start_watch(self):
        """Follow /v1/stream for your fills, in a background thread. Returns once connected
        (or after 5 seconds), so an order placed after it can't miss its own block."""
        if not self.options.get("watchFills") or self._watch or not self.owner:
            return
        w = self._watch = {"connected": False, "stopped": False, "ready": threading.Event(), "sock": None}

        def run():
            while not w["stopped"]:
                try:
                    u = urllib.parse.urlsplit(self.urls["api"])
                    conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=60)
                    conn.request("GET", u.path.rstrip("/") + "/v1/stream?owner=" + self.owner, headers=self._headers())
                    w["sock"] = conn.sock  # still open under the response after http.client lets go of it
                    with conn.getresponse() as r:
                        if r.status != 200:
                            raise NetworkError("stream %d" % r.status)
                        w["connected"] = True
                        w["ready"].set()
                        data = []
                        for line in r:
                            if w["stopped"]:
                                break
                            line = line.decode().rstrip("\r\n")
                            if line.startswith("data: "):
                                data.append(line[6:])
                            elif not line and data:
                                self._on_block(json.loads("\n".join(data)))
                                data = []
                except Exception:
                    pass
                with self._lock:  # disconnected: open orders may have filled while we weren't looking
                    if w["connected"]:
                        for rec in self._journal["orders"].values():
                            if not rec.get("canceled"):
                                rec["gap"] = True
                w["connected"] = False
                w["ready"].set()
                if not w["stopped"]:
                    time.sleep(2)

        t = threading.Thread(target=run, name="slipway-stream", daemon=True)
        w["thread"] = t
        t.start()
        w["ready"].wait(5)

    def _on_block(self, b):
        for t in b.get("trades") or []:
            self._remember_trades(t["market"], [dict(t)])
        if b.get("fills"):
            with self._lock:
                for f in b["fills"]:
                    self._journal["fills"].append(dict(f, market=int(f["market"]), height=b["height"], time=b.get("time")))
                del self._journal["fills"][:-20000]
                self._save_journal()
        if self._watch:  # after its fills are in
            self._watch["height"] = max(self._watch.get("height", 0), int(b.get("height") or 0))

    def close(self):
        """Stop the stream and write the journal (call when the bot exits)."""
        w, self._watch = self._watch, None
        if w:
            w["stopped"] = True
            try:
                if w.get("sock") is not None:
                    w["sock"].shutdown(socket.SHUT_RDWR)  # wake the reader
            except OSError:
                pass
            w["thread"].join(0.5)  # a daemon thread; it also stops at the next keep-alive (every 15 s)
        self._flush_journal()

    # ---- journal ----
    def _load_journal(self):
        if not self.journalFile or not os.path.exists(self.journalFile):
            return
        try:
            with open(self.journalFile) as f:
                j = json.load(f)
            self._journal = {"orders": j.get("orders") or {}, "fills": j.get("fills") or [], "trades": j.get("trades") or {}}
            for rec in self._journal["orders"].values():  # we didn't watch while stopped
                if not rec.get("canceled"):
                    rec["gap"] = True
        except (OSError, ValueError):
            pass

    def _save_journal(self):
        if not self.journalFile or self._save_timer:
            return
        self._save_timer = threading.Timer(1.0, self._flush_journal)
        self._save_timer.daemon = True
        self._save_timer.start()

    def _flush_journal(self):
        with self._lock:
            if self._save_timer:
                self._save_timer.cancel()
                self._save_timer = None
            if not self.journalFile:
                return
            tmp = self.journalFile + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self._journal, f)
            os.replace(tmp, self.journalFile)


# ---- a real ccxt exchange class, for Freqtrade and any bot that uses getattr(ccxt, name) ----

_UNIFIED = ["fetch_markets", "fetch_ticker", "fetch_tickers", "fetch_order_book", "fetch_trades", "fetch_ohlcv", "fetch_balance",
            "fetch_trading_fees", "create_order", "cancel_order", "cancel_orders", "cancel_all_orders", "fetch_open_orders",
            "fetch_order", "fetch_orders", "fetch_closed_orders", "fetch_canceled_orders", "fetch_my_trades", "fetch_order_trades",
            "edit_order", "withdraw", "fetch_deposit_address", "set_leverage"]


def _describe(base_describe):
    core = Slipway({"apiUrl": slipway_bot.PRACTICE_API})
    return {
        "id": "slipway", "name": "Slipway", "countries": [], "version": "v1", "rateLimit": 50, "certified": False, "pro": False, "dex": True,
        "has": dict(core.has, CORS=None, fetchStatus=False, fetchTime=False),
        "timeframes": core.timeframes, "precisionMode": 4,  # TICK_SIZE
        "urls": {"api": {"public": core.urls["api"], "private": core.urls["api"]}, "www": core.urls["www"], "doc": core.urls["www"]},
        "requiredCredentials": {"apiKey": True, "secret": False, "walletAddress": False, "privateKey": True},
        "options": dict(core.options),
        "fees": {"trading": {"tierBased": True, "percentage": True, "taker": 0.0004, "maker": 0.00015}},
    }


def make_ccxt_classes():
    """The sync and async ccxt classes (needs the ccxt package)."""
    import asyncio
    import ccxt
    import ccxt.async_support as ccxt_async

    def core_of(self):
        if getattr(self, "_slipway", None) is None:
            api = self.urls.get("api")
            if isinstance(api, dict):
                api = api.get("public")
            opts = {k: v for k, v in (self.options or {}).items() if k in Slipway({"apiUrl": "x"}).options}
            self._slipway = Slipway({"apiUrl": api, "privateKey": self.privateKey or None,
                                     "apiKey": self.apiKey or None, "keyFile": self.options.get("keyFile"),
                                     "journalFile": self.options.get("journalFile"), "options": opts,
                                     "enableRateLimit": self.enableRateLimit})
        return self._slipway

    def sync_method(name):
        def f(self, *args, **kwargs):
            c = core_of(self)
            if name != "fetch_markets" and self.markets:
                c.load_markets()
            return getattr(c, name)(*args, **kwargs)
        f.__name__ = name
        return f

    def async_method(name):
        async def f(self, *args, **kwargs):
            c = core_of(self)

            def call():
                if name != "fetch_markets":
                    c.load_markets()
                return getattr(c, name)(*args, **kwargs)
            return await asyncio.get_running_loop().run_in_executor(None, call)
        f.__name__ = name
        return f

    sync_attrs = {"describe": lambda self: self.deep_extend(ccxt.Exchange.describe(self), _describe(None)), "slipway_core": core_of}
    async_attrs = {"describe": lambda self: self.deep_extend(ccxt_async.Exchange.describe(self), _describe(None)), "slipway_core": core_of}
    for n in _UNIFIED:
        sync_attrs[n] = sync_method(n)
        sync_attrs[_camel(n)] = sync_attrs[n]
        async_attrs[n] = async_method(n)
        async_attrs[_camel(n)] = async_attrs[n]

    def sync_close(self):
        if getattr(self, "_slipway", None):
            self._slipway.close()
    sync_attrs["close"] = sync_close

    async def async_close(self):
        if getattr(self, "_slipway", None):
            await asyncio.get_running_loop().run_in_executor(None, self._slipway.close)
        await ccxt_async.Exchange.close(self)
    async_attrs["close"] = async_close

    return type("slipway", (ccxt.Exchange,), sync_attrs), type("slipway", (ccxt_async.Exchange,), async_attrs)


def register():
    """Add "slipway" to ccxt and ccxt.async_support (not ccxt.pro: there are no websockets).
    Call it before the bot looks the exchange up, e.g. in a launcher (freqtrade/freqtrade_slipway.py)."""
    import ccxt
    import ccxt.async_support as ccxt_async
    sync_cls, async_cls = make_ccxt_classes()
    for mod, cls in ((ccxt, sync_cls), (ccxt_async, async_cls)):
        setattr(mod, "slipway", cls)
        if "slipway" not in mod.exchanges:
            mod.exchanges.append("slipway")
    return sync_cls, async_cls
