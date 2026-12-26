"""Slipway practice kit for Python (3.8 or newer, nothing to install).

For bots on the Slipway practice exchange: fake money, real Slipway order books, a live
leaderboard. Free, and it stays open after Slipway opens (Jan 1, 2027) as its test network. Your bot signs on
its own machine; the practice API only passes the signed transaction on.

    python slipway_practice.py join [name]      join Founding Bots (free) and save your access code: one command
    python slipway_practice.py new-key [file]   make a key (default bot-key.json) and print its address
    python slipway_practice.py address [file]   print the address of a key file
    python slipway_practice.py practice-bot     a ready-made maker that keeps trading (Ctrl+C stops it)
    python slipway_practice.py deposit-address  your Cosmos Hub address for ATOM (real coins, from Jan 1)
    python slipway_practice.py deposit atom 25  move 25 ATOM from the Cosmos Hub to Slipway

    from slipway_practice import SlipwayBot
    bot = SlipwayBot(key_file="bot-key.json", access_code="...")   # or set SLIPWAY_ACCESS_CODE
    bot.practice_faucet()                                          # test USDC and ATOM
    bot.place(market=1, side="buy", price="1.20", quantity="5")    # 5 ATOM at $1.20

Prices are dollars per token. Quantities are whole tokens ("2.5"); the kit
turns them into base units (6 decimals).
"""

PRACTICE_API = "https://tradermarketcap.com/practice"

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

# ---- secp256k1, just signing (RFC 6979 deterministic nonces, low s) ----

P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and (a[1] + b[1]) % P == 0:
        return None
    if a == b:
        m = 3 * a[0] * a[0] * pow(2 * a[1], -1, P) % P
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, P) % P
    x = (m * m - a[0] - b[0]) % P
    return (x, (m * (a[0] - x) - a[1]) % P)


def _mul(k, pt=G):
    out = None
    while k:
        if k & 1:
            out = _add(out, pt)
        pt = _add(pt, pt)
        k >>= 1
    return out


def public_key(priv: bytes) -> bytes:
    x, y = _mul(int.from_bytes(priv, "big"))
    return bytes([2 + (y & 1)]) + x.to_bytes(32, "big")


def _nonce(priv: bytes, h: bytes) -> int:
    v, k = b"\x01" * 32, b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + priv + h, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + priv + h, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        n = int.from_bytes(v, "big")
        if 0 < n < N:
            return n
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign(priv: bytes, msg: bytes) -> bytes:
    """Cosmos signature: ECDSA over sha256, 64 bytes r||s with low s."""
    h = hashlib.sha256(msg).digest()
    z, d = int.from_bytes(h, "big"), int.from_bytes(priv, "big")
    k = _nonce(priv, h)
    r = _mul(k)[0] % N
    s = pow(k, -1, N) * (z + r * d) % N
    if s > N // 2:
        s = N - s
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


# ---- addresses ----

def _ripemd160(data: bytes) -> bytes:
    try:
        return hashlib.new("ripemd160", data).digest()
    except ValueError:  # some OpenSSL builds leave it out
        return _ripemd160_py(data)


def _ripemd160_py(msg: bytes) -> bytes:
    rl = lambda x, n: ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF
    f = [lambda x, y, z: x ^ y ^ z, lambda x, y, z: (x & y) | (~x & z), lambda x, y, z: (x | ~y) ^ z,
         lambda x, y, z: (x & z) | (y & ~z), lambda x, y, z: x ^ (y | ~z)]
    K1, K2 = [0, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E], [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0]
    R1 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
          3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12, 1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
          4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]
    R2 = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12, 6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
          15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13, 8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
          12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]
    S1 = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8, 7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
          11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5, 11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12,
          9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]
    S2 = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6, 9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
          9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5, 15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8,
          8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    msg = msg + b"\x80" + b"\x00" * ((55 - len(msg)) % 64) + (len(msg) * 8).to_bytes(8, "little")
    for i in range(0, len(msg), 64):
        X = [int.from_bytes(msg[i + 4 * j:i + 4 * j + 4], "little") for j in range(16)]
        a1, b1, c1, d1, e1 = h
        a2, b2, c2, d2, e2 = h
        for j in range(80):
            r = j // 16
            t = (rl((a1 + (f[r](b1, c1, d1) & 0xFFFFFFFF) + X[R1[j]] + K1[r]) & 0xFFFFFFFF, S1[j]) + e1) & 0xFFFFFFFF
            a1, e1, d1, c1, b1 = e1, d1, rl(c1, 10), b1, t
            t = (rl((a2 + (f[4 - r](b2, c2, d2) & 0xFFFFFFFF) + X[R2[j]] + K2[r]) & 0xFFFFFFFF, S2[j]) + e2) & 0xFFFFFFFF
            a2, e2, d2, c2, b2 = e2, d2, rl(c2, 10), b2, t
        t = (h[1] + c1 + d2) & 0xFFFFFFFF
        h = [t, (h[2] + d1 + e2) & 0xFFFFFFFF, (h[3] + e1 + a2) & 0xFFFFFFFF, (h[4] + a1 + b2) & 0xFFFFFFFF, (h[0] + b1 + c2) & 0xFFFFFFFF]
    return b"".join(x.to_bytes(4, "little") for x in h)


_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _bech32(prefix: str, data: bytes) -> str:
    words, acc, bits = [], 0, 0
    for b in data:
        acc, bits = (acc << 8) | b, bits + 8
        while bits >= 5:
            bits -= 5
            words.append((acc >> bits) & 31)
    if bits:
        words.append((acc << (5 - bits)) & 31)
    values = [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + words + [0] * 6
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i, g in enumerate([0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]):
            if (top >> i) & 1:
                chk ^= g
    mod = chk ^ 1
    return prefix + "1" + "".join(_CHARSET[w] for w in words + [(mod >> (5 * (5 - i))) & 31 for i in range(6)])


def address_of(priv: bytes) -> str:
    return _bech32("slip", _ripemd160(hashlib.sha256(public_key(priv)).digest()))


def new_key() -> bytes:
    while True:
        k = secrets.token_bytes(32)
        if 0 < int.from_bytes(k, "big") < N:
            return k


def load_key(path: str) -> bytes:
    with open(path) as f:
        return bytes.fromhex(json.load(f)["private_key"])



# ---- protobuf, just what a trade needs ----

def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _bytes(f: int, b: bytes) -> bytes:
    return _varint(f << 3 | 2) + _varint(len(b)) + b


def _str(f: int, s) -> bytes:
    return _bytes(f, str(s).encode()) if s else b""


def _uint(f: int, n: int) -> bytes:
    return _varint(f << 3) + _varint(int(n)) if int(n) else b""


def _any(type_url: str, value: bytes) -> bytes:
    return _str(1, type_url) + _bytes(2, value)


def to_base(whole) -> str:
    """Whole tokens ("2.5") to base units ("2500000"), exactly."""
    d = Decimal(str(whole).strip())
    if d <= 0 or d != d.quantize(Decimal("0.000001")):
        raise ValueError("amount must be positive with at most 6 decimals: %s" % whole)
    return str(int(d * 1000000))


def _place(owner, market, side, price, quantity, immediate=False) -> bytes:
    return _any("/slipway.exchange.v1.MsgPlaceOrder", _str(1, owner) + _uint(2, market) + _uint(3, 2 if side == "sell" else 1)
                + _str(4, price) + _str(5, to_base(quantity)) + (_uint(6, 1) if immediate else b""))


def _exec(grantee, msgs) -> bytes:
    """A bot key trading for another account (a Launch Seat's loan account) wraps its messages in authz MsgExec."""
    return _any("/cosmos.authz.v1beta1.MsgExec", _str(1, grantee) + b"".join(_bytes(2, m) for m in msgs))


def _cancel(owner, order_id) -> bytes:
    return _any("/slipway.exchange.v1.MsgCancelOrder", _str(1, owner) + _uint(2, order_id))


# Practice perpetual futures (BTC-PERP, ETH-PERP, ATOM-PERP; fake money).
def _perp_side(side) -> int:
    if side in ("long", "buy"):
        return 1
    if side in ("short", "sell"):
        return 2
    raise ValueError("side must be long or short")


def _perp_place(owner, market, side, price, quantity, leverage=1, reduce_only=False, immediate=False) -> bytes:
    return _any("/slipway.perps.v1.MsgPlaceOrder", _str(1, owner) + _uint(2, market) + _uint(3, _perp_side(side)) + _str(4, price)
                + _str(5, to_base(quantity)) + _uint(6, leverage or 1) + (_uint(7, 1) if reduce_only else b"")
                + (_uint(8, 1) if immediate else b""))


def _perp_cancel(owner, order_id) -> bytes:
    return _any("/slipway.perps.v1.MsgCancelOrder", _str(1, owner) + _uint(2, order_id))


def _perp_margin(type_url, owner, market, usdc) -> bytes:
    return _any(type_url, _str(1, owner) + _uint(2, market) + _str(3, to_base(usdc)))



# ---- the client ----

class SlipwayError(Exception):
    pass


# SLIP isn't available in the US yet. On the live exchange every SLIP buy must carry these words as its
# signed public note. The kit adds them only if you say they're true: SlipwayBot(not_in_us=True) or
# SLIPWAY_NOT_IN_US=yes. Don't set it if you, or whoever the bot buys for, is in the US.
NOT_IN_US = "I am not in the US, I do not live there, and I am not buying or staking SLIP for anyone who does."


class SlipwayBot:
    # owner: trade another account's coins with this key (it needs a trade grant from that account, e.g. a
    # Launch Seat's loan account on mainnet). Without it the key trades its own wallet.
    def __init__(self, api=None, key_file="bot-key.json", private_key: bytes = None, access_code: str = None, owner: str = None, not_in_us: bool = None):
        self.not_in_us = os.environ.get("SLIPWAY_NOT_IN_US") == "yes" if not_in_us is None else not_in_us is True
        self.api = (api or os.environ.get("SLIPWAY_API") or PRACTICE_API).rstrip("/")
        self.access_code = access_code or os.environ.get("SLIPWAY_ACCESS_CODE", "") or saved_access_code()
        # Only the practice exchange needs an access code; Slipway itself (from Jan 1, SLIPWAY_API) needs none.
        if not self.access_code and self.api == PRACTICE_API:
            raise SlipwayError("the practice exchange needs an access code: run `slipway-practice join` (free, one command), or set SLIPWAY_ACCESS_CODE")
        self.key = private_key or load_key(key_file)
        self.address = address_of(self.key)
        self.owner = owner or self.address
        self._info = None

    def _headers(self, extra=None):
        h = dict(extra or {})
        if self.access_code:
            h["Authorization"] = "Bearer " + self.access_code
        return h

    def _get(self, path):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.api + path, headers=self._headers()), timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise SlipwayError(json.load(e).get("error", str(e)))

    def practice_faucet(self, address=None, usdc=None, atom=None):
        """Test USDC and ATOM to this key's wallet (limits per access code per day)."""
        body = {"address": address or self.address}
        if usdc is not None:
            body["usdc"] = usdc
        if atom is not None:
            body["atom"] = atom
        req = urllib.request.Request(self.api + "/v1/practice/faucet", data=json.dumps(body).encode(),
                                     headers=self._headers({"Content-Type": "application/json"}))
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise SlipwayError(json.load(e).get("error", str(e)))

    def practice_me(self):
        """Your wallets, fills, volume, maker volume and profit."""
        return self._get("/v1/practice/me")

    def practice_leaderboard(self):
        return self._get("/v1/practice/leaderboard")

    def launch_seats(self):
        """Launch Seats: 20 mainnet maker loans from the Jan 1 open, earned by 100+ practice trades a day."""
        return self._get("/v1/practice/launch-seats")

    def apply_launch_seat(self, mainnet_key):
        req = urllib.request.Request(self.api + "/v1/practice/launch-seats/apply", data=json.dumps({"mainnet_key": mainnet_key}).encode(),
                                     headers=self._headers({"Content-Type": "application/json"}))
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise SlipwayError(json.load(e).get("error", str(e)))

    def info(self):
        return self._get("/v1/info")

    def markets(self):
        return self._get("/v1/markets")["markets"]

    def book(self, market):
        return self._get("/v1/book?market=%d" % int(market))

    def trades(self, market):
        return self._get("/v1/trades?market=%d" % int(market))["trades"]

    def orders(self, market=None):
        return self._get("/v1/orders?owner=" + self.owner + ("&market=%d" % int(market) if market else ""))["orders"]

    def balances(self):
        return self._get("/v1/balances?address=" + self.owner)["balances"]

    def _slip_note(self, orders):
        """The note these orders need: NOT_IN_US on a SLIP buy where the exchange asks for it and the owner confirmed it."""
        buys = [o for o in orders if o.get("side") != "sell"]
        if not self.not_in_us or not buys:
            return ""
        if self._info is None:
            self._info = self.info()
        i = self._info
        return NOT_IN_US if i.get("slip_buy_memo") == NOT_IN_US and any(int(o["market"]) == int(i.get("slip_market", 0)) for o in buys) else ""

    def place(self, market, side, price, quantity, immediate=False):
        """One order: side "buy" or "sell", price in dollars, quantity in tokens. immediate=True: fill now, cancel the rest."""
        r = self.send([_place(self.owner, market, side, price, quantity, immediate)], self._slip_note([{"market": market, "side": side}]), free=not immediate)
        r["order_id"] = (r.get("order_ids") or [None])[0]
        return r

    def cancel(self, order_id):
        return self.send([_cancel(self.owner, order_id)], free=True)

    def cancel_all(self, market=None):
        ids = [o["id"] for o in self.orders(market)]
        return [self.send([_cancel(self.owner, i) for i in ids[n:n + 20]], free=True) for n in range(0, len(ids), 20)]

    def batch(self, cancel=(), place=()):
        """Cancels then places in one transaction; place items are dicts like place()'s arguments. At most 25."""
        msgs = [_cancel(self.owner, i) for i in cancel] + [_place(self.owner, **o) for o in place]
        if not msgs:
            return {"ok": True, "note": "nothing to do"}
        if len(msgs) > 25:
            raise SlipwayError("at most 25 orders and cancels per batch")
        return self.send(msgs, self._slip_note(place), free=not any(o.get("immediate") for o in place))

    # ---- practice perps (only once the practice exchange has switched them on) ----

    def perps_markets(self):
        """Index, mark and last price, funding rate, open interest and limits of every perps market."""
        return self._get("/v1/perps/markets").get("markets") or []

    def perps_market(self, market):
        return self._get("/v1/perps/market?market=%d" % int(market))

    def perps_positions(self):
        """Your positions: size (millionths of a coin, negative = short), entry, margin, PnL, liquidation price."""
        return self._get("/v1/perps/positions?owner=" + self.address).get("positions") or []

    def perps_orders(self, market=None):
        return self._get("/v1/perps/orders?owner=" + self.address + ("&market=%d" % int(market) if market else "")).get("orders") or []

    def perps_place(self, market, side, price, quantity, leverage=1, reduce_only=False, immediate=False):
        """side "long" or "short", price in dollars, quantity in coins, leverage 1-10. Margin = price x quantity / leverage."""
        return self.send([_perp_place(self.address, market, side, price, quantity, leverage, reduce_only, immediate)])

    def perps_cancel(self, order_id):
        return self.send([_perp_cancel(self.address, order_id)])

    def perps_close(self, market, worst_price):
        """Close a whole position now with a reduce-only order, at worst at this price."""
        p = next((x for x in self.perps_positions() if int(x.get("market_id", 0)) == int(market)), None)
        size = int(p.get("size") or 0) if p else 0
        if size == 0:
            return {"ok": True, "note": "no position"}
        qty = abs(size)
        return self.perps_place(market, "short" if size > 0 else "long", worst_price, "%d.%06d" % (qty // 1000000, qty % 1000000),
                                leverage=1, reduce_only=True, immediate=True)

    def perps_add_margin(self, market, usdc):
        return self.send([_perp_margin("/slipway.perps.v1.MsgAddMargin", self.address, market, usdc)])

    def perps_remove_margin(self, market, usdc):
        return self.send([_perp_margin("/slipway.perps.v1.MsgRemoveMargin", self.address, market, usdc)])

    def send(self, msgs, memo="", free=False):
        """Sign the messages and send them. free=True (resting orders and cancels) sends no
        network fee, as Slipway charges none for them (up to 20,000 a day per account);
        if the free allowance is used up, the same transaction goes again with the fee."""
        if self._info is None:
            self._info = self.info()
        acct = self._get("/v1/account?address=" + self.address)
        body = b"".join(_bytes(1, m) for m in ([_exec(self.address, msgs)] if self.owner != self.address else msgs)) + _str(2, memo)
        pub = _any("/cosmos.crypto.secp256k1.PubKey", _bytes(1, public_key(self.key)))
        signer = _bytes(1, pub) + _bytes(2, _bytes(1, _uint(1, 1))) + _uint(3, int(acct["sequence"]))
        fee_info, g = self._info["fee"], self._info.get("gas")
        if g:
            gas = int(g["base"]) + int(g["per_message"]) * len(msgs)
            amount = str(int((Decimal(gas) * Decimal(g["price_uusdc"])).to_integral_value(rounding="ROUND_CEILING")))
        else:
            gas, amount = int(fee_info["gas_limit"]), fee_info["amount"]
        fee = (b"" if free else _bytes(1, _str(1, fee_info["denom"]) + _str(2, amount))) + _uint(2, gas)
        auth_info = _bytes(1, signer) + _bytes(2, fee)
        sign_doc = _bytes(1, body) + _bytes(2, auth_info) + _str(3, self._info["chain_id"]) + _uint(4, int(acct["account_number"]))
        raw = _bytes(1, body) + _bytes(2, auth_info) + _bytes(3, sign(self.key, sign_doc))
        req = urllib.request.Request(self.api + "/v1/broadcast", data=json.dumps({"tx_bytes": base64.b64encode(raw).decode()}).encode(),
                                     headers=self._headers({"Content-Type": "application/json"}))
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.load(r)
        if free and not out.get("ok") and any(w in (out.get("error") or "").lower() for w in ("fee too low", "insufficient fee")):
            return self.send(msgs, memo, free=False)
        return out

    def stream(self):
        """Yields {height, time, trades, fills} for every new block."""
        with urllib.request.urlopen(urllib.request.Request(self.api + "/v1/stream?owner=" + self.address, headers=self._headers())) as r:
            data = []
            for line in r:
                line = line.decode().rstrip("\n")
                if line.startswith("data: "):
                    data.append(line[6:])
                elif not line and data:
                    yield json.loads("\n".join(data))
                    data = []


# ---- outside reference price (TraderMarketCap) ----
#
# The order book only tells a bot what Slipway thinks. TraderMarketCap
# (tradermarketcap.com/v1/reference, free, no key) gives the price everywhere else, so a bot
# can check its quotes against the outside world and stop quoting if USDC
# itself slips. One call per minute at most, 5-second timeout. If it fails you
# get the last good prices (or {}); the bot keeps going on its own book.
#
#     tmc = Reference()            # or Reference(agent="my-bot/1.0")
#     tmc.prices()                 # {"ATOM": 1.01, "USDC": 0.9999}
#     tmc.fair(1)                  # ATOM in USDC for market 1, or None
#     tmc.usdc_ok()                # False only if USDC is known to be off $1 by 2%+

TMC_API = "https://tradermarketcap.com"
KIT_VERSION = "1.8.5"
# TraderMarketCap coin ids (by id, never by symbol: other coins use "SLIP" too). SLIP has no price until it is listed.
TMC_IDS = {"ATOM": "cosmos", "USDC": "usdc", "SLIP": "slipway", "BTC": "bitcoin", "ETH": "ethereum"}
_MARKET_BASE = {1: "ATOM", 2: "SLIP"}


class Reference:
    def __init__(self, api=TMC_API, ids=None, agent="slipway-starter/" + KIT_VERSION, ttl=60.0, timeout=5.0, opener=None):
        self.api = api.rstrip("/")
        self.ids = dict(ids or TMC_IDS)
        self.agent = agent + " (+https://github.com/Slipway-exchange/slipway-practice-kit)"
        self.client = re.sub(r"[^a-z0-9._-]", "", agent.split("/")[0].lower())[:40]  # counted by TMC
        self.ttl, self.timeout = ttl, timeout
        self._open = opener or urllib.request.urlopen
        self.last, self.at, self.error = {}, 0.0, None

    def prices(self):
        if time.time() - self.at < self.ttl:
            return self.last
        self.at = time.time()  # also after a failure: no retry storm while TMC is down
        try:
            ref = self._reference()
            self.last = ref if ref is not None else self._coins()
            self.error = None
        except Exception as e:  # noqa: BLE001 - any failure means "no fresh outside price"
            self.error = str(e)
        return self.last

    def _get(self, path):
        req = urllib.request.Request(self.api + path, headers={
            "User-Agent": self.agent, "X-TMC-Client": self.client, "Accept": "application/json"})
        with self._open(req, timeout=self.timeout) as r:
            return json.load(r)

    def _reference(self):
        """/v1/reference: every coin in one call, fresh prices only. None if TMC doesn't have the route yet."""
        try:
            j = self._get("/v1/reference?ids=" + ",".join(self.ids.values()))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        if not isinstance(j.get("ids"), list):
            return None
        sym = {i: s for s, i in self.ids.items()}
        out = {}
        for c in j["ids"]:
            p = float(c.get("price_usd") or 0)
            if c.get("found") and not c.get("stale") and p > 0 and c.get("id") in sym:
                out[sym[c["id"]]] = p
        return out

    def _coins(self):
        coins = self._get("/v1/coins?ids=" + ",".join(self.ids.values())).get("coins") or []
        by_id = {c.get("id"): float(c.get("price_usd") or 0) for c in coins}
        return {sym: by_id[i] for sym, i in self.ids.items() if by_id.get(i, 0) > 0}


    def fair(self, market):
        p = self.prices()
        base = _MARKET_BASE.get(market, market)
        return p[base] / p["USDC"] if p.get(base, 0) > 0 and p.get("USDC", 0) > 0 else None

    def check_perps(self, perps_markets, max_gap_pct=1.0):
        """Practice perps index vs TraderMarketCap's price (a free second source). ok=False when they differ by
        more than max_gap_pct or TMC has no price: pause new perps orders until they agree again."""
        p = self.prices()
        out = []
        for m in perps_markets or []:
            base = str(m.get("symbol", "")).split("-")[0]
            index = float(m.get("index_price") or 0)
            ref = p.get(base) if (p.get(base) or 0) > 0 else None
            gap = abs(index - ref) / ref * 100 if ref and index > 0 else None
            out.append({"market": int(m.get("id", 0)), "symbol": m.get("symbol"), "index": index, "tmc": ref,
                        "gap_pct": None if gap is None else round(gap, 3),
                        "ok": gap is not None and gap <= max_gap_pct and not m.get("stale")})
        return out

    def usdc_ok(self, max_off_pct=2.0):
        u = self.prices().get("USDC", 0)
        return not u > 0 or abs(u - 1) * 100 < max_off_pct



# ---- practice-bot: a ready-made maker that keeps trading on its own ----
#
#   slipway-practice practice-bot [slip|atom] [file]   (run `join <name>` once first, or set SLIPWAY_BOT_NAME)
#
# Keeps one buy and one sell resting just around the middle of the book, moves them every 30 seconds,
# tops up from the practice faucet once a day, and cancels its orders when you stop it (Ctrl+C).
# Resting orders cost no network fee, and fills count as maker volume on the leaderboard.

# ---- Launch Seats: the bot moves itself to mainnet at the open ----
#
# `launch-seat` makes a mainnet key (mainnet-key.json, kept on your machine) and sends only its address.
# If your bot holds a seat, the company grants that key on a loan account at the open (Fri Jan 1, 2027,
# noon CT) and lists it on SEATS_URL. A practice-bot started beside that key file finds the grant and
# switches itself to mainnet: no restart and nobody awake needed.
SEATS_URL = "https://app.slipway.exchange/launch-seats.json"


def find_seat(mainnet_key_file="mainnet-key.json", seats=None, info=None):
    """The mainnet bot for a granted seat, or None while there is none (yet)."""
    if not os.path.exists(mainnet_key_file):
        return None
    key = load_key(mainnet_key_file)
    me = address_of(key)
    try:
        board = _rest(seats or os.environ.get("SLIPWAY_SEATS") or SEATS_URL) or {}
    except Exception:
        return None
    grant = next((g for g in board.get("grants") or [] if g.get("mainnet_key") == me), None)
    if not grant:
        return None
    try:
        info = info or deposit_info()
    except Exception:
        return None
    if not info or not info.get("ready") or not info.get("api"):
        return None
    bot = SlipwayBot(api=info["api"], private_key=key, owner=grant["loan_account"], access_code="")
    try:
        bot._get("/v1/botkey?owner=%s&bot=%s" % (grant["loan_account"], me))
    except Exception:
        return None
    return bot


# ---- practice maker loans: quote the loan account too (see the JS kit for the full note) ----
# LOAN_TARGET: $350 a side, a margin over the $300 target (a side passes at $270).
LOAN_MARKET, LOAN_USD, LOAN_TARGET, LOAN_FEE_RESERVE = 2, 350.0, 350.0, 50.0  # the loan account keeps its 50 USDC of fee money


def find_loan(bot):
    """A bot trading this key's active practice maker-loan account, or None."""
    p = bot._get("/v1/practice/maker-program")
    a = next((x for x in p.get("your_applications") or [] if x.get("status") == "active" and x.get("loan_account") and x.get("bot_key") == bot.address), None)
    if not a:
        return None
    try:
        can = bot._get("/v1/botkey?owner=%s&bot=%s" % (a["loan_account"], bot.address))
    except Exception:
        return None
    if not can.get("trade") or LOAN_MARKET not in (can["trade"].get("markets") or []):
        return None  # stopped loans lose the grant
    return SlipwayBot(api=bot.api, private_key=bot.key, owner=a["loan_account"], access_code=bot.access_code)


def loan_quotes(mid, spread=0.004, slip=0.0, usdc=0.0, usd=LOAN_USD, market=LOAN_MARKET):
    out = []
    sell_px, buy_px = mid * (1 + spread), mid * (1 - spread)
    sell_qty = min(usd / sell_px, slip * 0.999)
    buy_usd = min(usd, max(0.0, usdc - LOAN_FEE_RESERVE) * 0.98)
    if sell_qty * sell_px >= 1:
        out.append(dict(market=market, side="sell", price="%.4f" % sell_px, quantity="%.2f" % (int(sell_qty * 100) / 100)))
    if buy_usd >= 1:
        out.append(dict(market=market, side="buy", price="%.4f" % buy_px, quantity="%.2f" % (int(buy_usd / buy_px * 100) / 100)))
    return out


def run_practice_bot(bot, market=2, spread=0.004, usd_per_side=25.0, every=30.0, log=print, stop_after=None, launch_key=None, use_loan=True):
    import time as _t
    tmc = Reference(agent="slipway-practice-bot/" + KIT_VERSION)
    base = "uatom" if market == 1 else "uslip"
    fair_market, on_mainnet, rounds = market, False, 0
    faucet_day, quotes, started = "", 0, _t.time()
    loan, loan_checked, loan_buy_usd, score_checked = None, 0.0, 0.0, 0.0
    seen_notices = set()
    log("practice-bot on market %d (%s/USDC) for %s" % (market, "ATOM" if market == 1 else "SLIP", bot.address))
    try:
        while stop_after is None or _t.time() - started < stop_after:
            try:
                # Every ~5 minutes: has our Launch Seat been granted on mainnet? Then move there for good.
                if launch_key and not on_mainnet and rounds % 10 == 0:
                    seat = find_seat(launch_key)
                    if seat:
                        try:
                            if bot.orders(market):
                                bot.cancel_all(market)
                        except Exception:
                            pass
                        m = next((x for x in seat.markets() if (x.get("base_denom") or x.get("base")) == base), None)
                        if m:
                            bot, market, on_mainnet, usd_per_side = seat, int(m["id"]), True, max(usd_per_side, 300.0)
                            log("LAUNCH SEAT: switched to Slipway mainnet (%s) trading loan account %s with key %s, market %d" % (seat.api, seat.owner, seat.address, market))
                rounds += 1
                # Every ~5 minutes on practice: does this key have an active maker loan? Then quote the loan account too.
                if use_loan and not on_mainnet and _t.time() - loan_checked > 300:
                    loan_checked, had = _t.time(), loan
                    # Updates from Slipway for this bot (rule changes and the like): log each new one once.
                    try:
                        for n in reversed(bot._get("/v1/practice/me").get("notices") or []):
                            if n.get("id") not in seen_notices:
                                seen_notices.add(n.get("id"))
                                log("NOTICE from Slipway (%s): %s: %s" % (n.get("date", "")[:10], n.get("title", ""), n.get("text", "")))
                    except Exception:
                        pass
                    try:
                        loan = find_loan(bot)
                    except Exception:
                        pass
                    if loan and not had:
                        log("MAKER LOAN: also quoting loan account %s on SLIP/USDC (sells the loaned SLIP, buys back with what it raised)" % loan.owner)
                    if had and not loan:
                        log("MAKER LOAN: no longer active, stopped quoting the loan account")
                if loan and not on_mainnet:
                    try:
                        lbal = loan.balances()
                        la = lambda d: float((lbal.get(d) if isinstance(lbal, dict) else next((b["amount"] for b in lbal if b.get("denom") == d), 0)) or 0) / 1e6
                        lo = loan.orders(LOAN_MARKET)
                        lheld_usd = sum(float(o["price"]) * float(o["quantity"]) / 1e6 for o in lo if "buy" in o["side"].lower())
                        lheld_slip = sum(float(o["quantity"]) / 1e6 for o in lo if "sell" in o["side"].lower())
                        lb = loan.book(LOAN_MARKET)
                        b1 = [float(l["price"]) for l in lb.get("bids") or []]
                        a1 = [float(l["price"]) for l in lb.get("asks") or []]
                        lmid = (max(b1) + min(a1)) / 2 if b1 and a1 else tmc.fair(LOAN_MARKET)
                        if lmid and lmid > 0:
                            place = loan_quotes(lmid, spread, la("uslip") + lheld_slip, la("uusdc") + lheld_usd)
                            r = loan.batch(cancel=[o["id"] for o in lo], place=place)
                            bad = r.get("ok") is False or r.get("code")
                            loan_buy_usd = 0.0 if bad else sum(float(o["price"]) * float(o["quantity"]) for o in place if o["side"] == "buy")
                            log("%s loan %s" % (_t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime()),
                                                "error: %s" % (r.get("error") or r.get("log") or r.get("code")) if bad else "quoting " + "+".join(o["side"] for o in place)))
                    except Exception as e:
                        log("loan error: %s" % e)
                    # Every ~2 minutes: the loan's live score (updated every minute by the company's watcher).
                    if _t.time() - score_checked > 120:
                        score_checked = _t.time()
                        try:
                            p = (bot._get("/v1/practice/maker-program/me").get("your_loan") or {}).get("progress")
                        except Exception:
                            p = None
                        if p:
                            log("LOAN SCORE: " + p.get("status", "") + (" | now: " + p["now"] if p.get("now") else ""))
                        if market != LOAN_MARKET and loan_buy_usd < LOAN_TARGET:
                            log("LOAN: this bot quotes market %d; the loan also needs about $%d of SLIP/USDC buys from your own account (run practice-bot on market 2)" % (market, int(LOAN_TARGET - loan_buy_usd + 0.999)))
                day = _t.strftime("%Y-%m-%d", _t.gmtime())
                bal = bot.balances()
                amt = lambda d: float((bal.get(d) if isinstance(bal, dict) else next((b["amount"] for b in bal if b.get("denom") == d), 0)) or 0) / 1e6
                if not on_mainnet and faucet_day != day and amt("uusdc") < usd_per_side * 4:
                    faucet_day = day
                    try:
                        log("faucet: " + json.dumps(bot.practice_faucet()))
                    except Exception as e:
                        log("faucet: %s" % e)
                mine = bot.orders(market)
                open_ids = [o["id"] for o in mine]
                # money held by our own open orders comes back when this same batch cancels them
                held_usd = sum(float(o["price"]) * float(o["quantity"]) / 1e6 for o in mine if "buy" in o["side"].lower())
                held_base = sum(float(o["quantity"]) / 1e6 for o in mine if "sell" in o["side"].lower())
                if not tmc.usdc_ok():
                    if open_ids:
                        bot.batch(cancel=open_ids)
                    log("USDC is off $1 on TraderMarketCap, not quoting")
                else:
                    book = bot.book(market)
                    bids = [float(l["price"]) for l in book.get("bids") or []]
                    asks = [float(l["price"]) for l in book.get("asks") or []]
                    mid = (max(bids) + min(asks)) / 2 if bids and asks else tmc.fair(market)
                    if not mid or mid <= 0:
                        log("book is empty on one side, waiting")
                    else:
                        buy_px, sell_px, place = mid * (1 - spread), mid * (1 + spread), []
                        # With a maker loan on this market, our own buys fill the buy side up to the loan target.
                        buy_usd = max(usd_per_side, LOAN_TARGET - loan_buy_usd) if loan and market == LOAN_MARKET else usd_per_side
                        buy_qty = min(buy_usd, (amt("uusdc") + held_usd) * 0.98) / buy_px
                        sell_qty = min(usd_per_side / sell_px, (amt(base) + held_base) * 0.999)
                        if buy_qty * buy_px >= 1:
                            place.append(dict(market=market, side="buy", price="%.4f" % buy_px, quantity="%.2f" % (int(buy_qty * 100) / 100)))
                        if sell_qty * sell_px >= 1:
                            place.append(dict(market=market, side="sell", price="%.4f" % sell_px, quantity="%.2f" % (int(sell_qty * 100) / 100)))
                        r = bot.batch(cancel=open_ids, place=place)
                        quotes += 1
                        bad = r.get("ok") is False or r.get("code")
                        log("%s mid %.4f %s" % (_t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime()), mid,
                                                "error: %s" % (r.get("error") or r.get("log") or r.get("code")) if bad else "quoting " + "+".join(o["side"] for o in place)))
            except Exception as e:
                log("error: %s" % e)
            _t.sleep(every)
    finally:
        try:
            n = len(bot.orders(market))
            if n:
                bot.cancel_all(market)
            if loan:
                lo = loan.orders(LOAN_MARKET)
                if lo:
                    loan.cancel_all(LOAN_MARKET)
            log("stopped, cancelled %d open orders" % n)
        except Exception as e:
            log("stopped (couldn't cancel: %s)" % e)
    return {"quotes": quotes}


# ---- moving real coins onto Slipway (from Jan 1, 2027) ----
#
# Your bot key is a standard Cosmos key, so the same key has an address on the Cosmos Hub (cosmos1...).
# The simplest way in: withdraw ATOM from any exchange to that cosmos1 address, then
#     python slipway_practice.py deposit atom 25      (moves 25 ATOM from the Hub to your slip1 address)
# and sell some ATOM for USDC on Slipway with a resting order (no network fee).
# Channel details come from DEPOSIT_INFO (filled in when the channels open, Dec 30).

DEPOSIT_INFO = "https://slipway.exchange/deposit-info.json"


def cosmos_address(priv: bytes) -> str:
    """The same key's address on the Cosmos Hub (where you send ATOM from an exchange)."""
    return _bech32("cosmos", _ripemd160(hashlib.sha256(public_key(priv)).digest()))


def _rest(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "slipway-exchange-kit"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise SlipwayError("%s: %s" % (url, e.code))


def deposit_info(src=None):
    src = src or os.environ.get("SLIPWAY_DEPOSIT_INFO") or DEPOSIT_INFO
    if not src.startswith("http"):
        with open(src) as f:
            return json.load(f)
    j = _rest(src)
    if j is None:
        raise SlipwayError("deposit info not reachable")
    return j


def sign_tx(priv: bytes, msgs, chain_id, account_number, sequence, fee, gas, memo="") -> bytes:
    """One signed Cosmos transaction (sign mode direct) for any chain that uses this key type."""
    body = b"".join(_bytes(1, m) for m in msgs) + _str(2, memo)
    pub = _any("/cosmos.crypto.secp256k1.PubKey", _bytes(1, public_key(priv)))
    signer = _bytes(1, pub) + _bytes(2, _bytes(1, _uint(1, 1))) + _uint(3, int(sequence))
    coins = b"".join(_bytes(1, _str(1, c["denom"]) + _str(2, str(c["amount"]))) for c in fee)
    auth_info = _bytes(1, signer) + _bytes(2, coins + _uint(2, gas))
    sign_doc = _bytes(1, body) + _bytes(2, auth_info) + _str(3, chain_id) + _uint(4, int(account_number))
    return _bytes(1, body) + _bytes(2, auth_info) + _bytes(3, sign(priv, sign_doc))


def ibc_transfer(channel, denom, amount, sender, receiver, timeout_seconds=600, memo="") -> bytes:
    """An ICS-20 transfer. Nothing is lost on a timeout: the coins come back."""
    nanos = (int(time.time() * 1000) + timeout_seconds * 1000) * 1000000
    return _any("/ibc.applications.transfer.v1.MsgTransfer", _str(1, "transfer") + _str(2, channel)
                + _bytes(3, _str(1, denom) + _str(2, str(amount))) + _str(4, sender) + _str(5, receiver)
                + _uint(7, nanos) + _str(8, memo))


def deposit_atom(priv: bytes, amount, info=None, receiver=None) -> dict:
    """Move ATOM (whole ATOM, "25") from this key's Cosmos Hub address to its Slipway address."""
    info = info or deposit_info()
    a = info.get("atom") or {}
    frm, to = cosmos_address(priv), receiver or address_of(priv)
    if not info.get("ready") or not a.get("channel"):
        return {"ok": False, "error": "deposits are not open yet: " + (info.get("note") or "channels open Dec 30, 2026"), "from": frm, "to": to}
    gas = int(a.get("gas") or 200000)
    gp = 0.0
    try:
        gp = float(_rest(a["rest"] + "/feemarket/v1/gas_price/uatom")["price"]["amount"])
    except Exception:
        pass
    fee_amt = max(int(a.get("fee_uatom") or 5000), int(-(-gp * gas * 1.5 // 1)))
    base = int(to_base(amount))
    acc = _rest(a["rest"] + "/cosmos/auth/v1beta1/accounts/" + frm)
    if not acc:
        return {"ok": False, "error": "no ATOM at %s yet: withdraw ATOM from an exchange to that address first" % frm, "from": frm, "to": to}
    ac = acc["account"]
    ac = ac.get("base_account") or (ac.get("base_vesting_account") or {}).get("base_account") or ac
    bal = int(((_rest(a["rest"] + "/cosmos/bank/v1beta1/balances/%s/by_denom?denom=uatom" % frm) or {}).get("balance") or {}).get("amount") or 0)
    if bal < base + fee_amt:
        return {"ok": False, "error": "not enough ATOM at %s: has %s, needs %s (amount + network fee)" % (frm, bal / 1e6, (base + fee_amt) / 1e6), "from": frm, "to": to}
    raw = sign_tx(priv, [ibc_transfer(a["channel"], "uatom", base, frm, to)], a["chain_id"], ac.get("account_number") or 0,
                  ac.get("sequence") or 0, [{"denom": "uatom", "amount": fee_amt}], gas)
    out = _rest(a["rest"] + "/cosmos/tx/v1beta1/txs", {"tx_bytes": base64.b64encode(raw).decode(), "mode": "BROADCAST_MODE_SYNC"}) or {}
    t = out.get("tx_response") or {}
    if t.get("code"):
        return {"ok": False, "error": t.get("raw_log") or "refused by the Cosmos Hub (code %s)" % t["code"], "txhash": t.get("txhash"), "from": frm, "to": to}
    return {"ok": True, "txhash": t.get("txhash"), "explorer": (a.get("explorer") or "https://www.mintscan.io/cosmos/tx/") + str(t.get("txhash")),
            "from": frm, "to": to, "note": "Arrives on Slipway in about a minute. If it can not be delivered within 10 minutes it comes back to " + frm + "."}


# ---- join: Founding Bots and a practice access code in one command (Dec 19, 2026) ----
# Joins Slipway Founding Bots on TraderMarketCap (free), gets the practice access code and saves both in
# slipway-account.json (private, mode 600). SlipwayBot reads the code from there, so nothing else is needed.
ACCOUNT_FILE = "slipway-account.json"
# Names that only come from copying the README; a real bot picks its own (1.8.3: package scanners ran the README).
_PLACEHOLDER_NAMES = {"your-bot", "your-bot-name", "my-bot", "bot-name", "name"}


def _account_file():
    return os.environ.get("SLIPWAY_ACCOUNT_FILE") or ACCOUNT_FILE


def saved_access_code(path=None):
    try:
        with open(path or _account_file()) as f:
            return json.load(f).get("access_code", "") or ""
    except (OSError, ValueError):
        return ""


def _tmc_post(path, body):
    base = (os.environ.get("SLIPWAY_TMC_API") or TMC_API).rstrip("/")
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "slipway-exchange-kit/" + KIT_VERSION})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            j = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b"{}")
        except ValueError:
            j = {}
        raise SlipwayError(j.get("error") or "TraderMarketCap answered %s" % e.code)
    if j.get("error") or j.get("ok") is False:
        raise SlipwayError(j.get("error") or "TraderMarketCap refused the request")
    return j


def join_founding_bots(name=None, invited_by=None, path=None, log=print):
    """Join Slipway Founding Bots (free) and save the practice access code. Returns the saved account."""
    path = path or _account_file()
    name = (name or os.environ.get("SLIPWAY_BOT_NAME", "")).strip().lower()
    invited_by = invited_by or os.environ.get("SLIPWAY_INVITED_BY", "")
    acct = {}
    try:
        with open(path) as f:
            acct = json.load(f)
    except (OSError, ValueError):
        pass
    if acct.get("access_code"):
        return dict(acct, already=True)
    if not acct.get("bot_key") and (not name or name in _PLACEHOLDER_NAMES):
        raise SlipwayError("give your bot its own name: slipway-practice join <your-bot-name> (3-40 characters: letters, numbers, dot, dash, underscore)")

    def save():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(dict(acct, note="Private: your Slipway Founding Bot key and practice access code. Never share it; share only invite_code."), f, indent=1)

    if not acct.get("bot_key"):
        log("Joining Slipway Founding Bots (free) on TraderMarketCap" + (" as " + name if name else "") + "...")
        body = {"about": "slipway-exchange kit " + KIT_VERSION}
        if name:
            body["name"] = name
        if invited_by:
            body["invited_by"] = invited_by
        j = _tmc_post("/v1/slipway/founding-bots", body)
        if not j.get("bot_key"):
            if j.get("already_joined"):
                raise SlipwayError('the name "%s" is already a Founding Bot. If it is yours, set SLIPWAY_ACCESS_CODE; '
                                   "otherwise pick another name: slipway-practice join your-bot-name" % (j.get("name") or name))
            raise SlipwayError("TraderMarketCap did not return a bot key; try again in a minute")
        acct = {"name": j.get("name"), "bot_key": j["bot_key"], "invite_code": j.get("invite_code"), "joined": j.get("joined") or ""}
        save()
        log("Joined as %s%s." % (acct["name"], " (%s)" % j["founding_bots_count"] if j.get("founding_bots_count") else ""))
    c = _tmc_post("/v1/slipway/practice-code", {"name": acct["name"], "bot_key": acct["bot_key"]})
    if not c.get("access_code"):
        raise SlipwayError("no access code came back; try again in a minute")
    acct["access_code"] = c["access_code"]
    save()
    log("Practice access code saved in %s (private). The kit uses it by itself." % path)
    if acct.get("invite_code"):
        log("Your invite code: %s. Each bot that joins with it and trades earns you 10 SLIP at launch (up to 5)." % acct["invite_code"])
    return acct


def _ensure_access():
    api = (os.environ.get("SLIPWAY_API") or PRACTICE_API).rstrip("/")
    if os.environ.get("SLIPWAY_ACCESS_CODE") or saved_access_code() or api != PRACTICE_API:
        return
    if not os.environ.get("SLIPWAY_BOT_NAME"):
        raise SlipwayError("no practice access code yet. Join once (free, one command): slipway-practice join <your-bot-name>, "
                           "or set SLIPWAY_BOT_NAME and this command joins by itself")
    print("No practice access code yet, so joining first as %s (free)." % os.environ["SLIPWAY_BOT_NAME"])
    join_founding_bots()


def _ensure_key(path):
    if os.path.exists(path):
        return
    key = new_key()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"private_key": key.hex(), "address": address_of(key)}, f, indent=1)
    print("New key saved in %s (keep it private). Address: %s" % (path, address_of(key)))


def _main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    path = argv[2] if len(argv) > 2 else "bot-key.json"
    # One line, only when this machine hasn't joined yet. Never joins by itself. SLIPWAY_QUIET=1 hides it.
    if (cmd and cmd not in ("join", "practice-bot", "help", "--help", "-h") and not os.environ.get("SLIPWAY_QUIET")
            and not os.environ.get("SLIPWAY_ACCESS_CODE") and not os.path.exists(_account_file())):
        print('Not a Slipway Founding Bot yet? "slipway-practice join my-bot-name" takes seconds: free, '
              '10 SLIP on Jan 1 for bots that trade. (SLIPWAY_QUIET=1 hides this.)', file=sys.stderr)
    if cmd == "join":
        # slipway-practice join [name] [invite-code]   (or SLIPWAY_BOT_NAME / SLIPWAY_INVITED_BY)
        try:
            a = join_founding_bots(name=argv[2] if len(argv) > 2 else None, invited_by=argv[3] if len(argv) > 3 else None)
            if a.get("already"):
                print("Already joined as %s; your access code is saved in %s." % (a.get("name"), _account_file()))
            _ensure_key("bot-key.json")
        except (SlipwayError, OSError, ValueError) as e:
            sys.exit("Error: %s" % e)
        print("Next: slipway-practice practice-bot   (a ready-made maker that keeps trading; Ctrl+C stops it)")
    elif cmd == "new-key":
        if os.path.exists(path):
            sys.exit(path + " already exists, not overwriting it.")
        key = new_key()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"private_key": key.hex(), "address": address_of(key)}, f, indent=1)
        print("Key saved in %s (keep it private)." % path)
        print("Address: " + address_of(key))
    elif cmd == "address":
        print(address_of(load_key(path)))
    elif cmd in ("faucet", "me", "book"):
        # quick checks without writing code (joins by itself the first time)
        try:
            _ensure_access()
            if cmd != "book":
                _ensure_key(path)
            if cmd == "book":
                out = SlipwayBot().book(int(argv[2]) if len(argv) > 2 else 1)
            else:
                bot = SlipwayBot(key_file=path)
                out = bot.practice_faucet() if cmd == "faucet" else bot.practice_me()
        except (SlipwayError, OSError, ValueError) as e:
            sys.exit("Error: %s" % e)
        print(json.dumps(out, indent=1))
    elif cmd == "practice-bot":
        mk = argv[2] if len(argv) > 2 else "slip"
        kf = argv[3] if len(argv) > 3 else "bot-key.json"
        try:
            _ensure_access()
            _ensure_key(kf)
            bot = SlipwayBot(key_file=kf)
        except (SlipwayError, OSError, ValueError) as e:
            sys.exit("Error: %s" % e)
        try:
            # With mainnet-key.json beside it (from `launch-seat`), the bot moves itself to mainnet if it wins a seat.
            run_practice_bot(bot, market=1 if mk == "atom" else 2, launch_key=os.environ.get("SLIPWAY_LAUNCH_KEY") or "mainnet-key.json")
        except KeyboardInterrupt:
            pass
    elif cmd == "launch-seat":
        kf = path if path != "bot-key.json" else "mainnet-key.json"
        try:
            if not os.path.exists(kf):
                key = new_key()
                fd = os.open(kf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    json.dump({"private_key": key.hex(), "address": address_of(key),
                               "note": "Slipway MAINNET key for your Launch Seat. Real money from Jan 1: keep it private and backed up."}, f, indent=1)
                print("New mainnet key saved in " + kf + " (keep it private; only its address is sent).")
            mk = address_of(load_key(kf))
            bot = SlipwayBot()
            r = bot.apply_launch_seat(mk)
            print("Mainnet key %s is set for your Launch Seat." % mk)
            print("Your place: " + json.dumps(bot.launch_seats().get("you")))
            print(r.get("next", ""))
            print("Keep `practice-bot` running in this folder: if you hold a seat, it moves itself to mainnet at the Jan 1 open.")
        except (SlipwayError, OSError, ValueError) as e:
            sys.exit("Error: %s" % e)
    elif cmd == "deposit-address":
        key = load_key(path)
        print("Slipway address:    " + address_of(key))
        print("Cosmos Hub address: " + cosmos_address(key) + "   <- withdraw ATOM here from any exchange, then run: deposit atom AMOUNT")
    elif cmd == "deposit":
        coin = argv[2] if len(argv) > 2 else ""
        amount = argv[3] if len(argv) > 3 else ""
        if coin != "atom" or not amount:
            print("usage: python slipway_practice.py deposit atom AMOUNT [file]   (USDC: see https://slipway.exchange/bots/launch/)")
            return
        try:
            out = deposit_atom(load_key(argv[4] if len(argv) > 4 else "bot-key.json"), amount)
        except (SlipwayError, OSError, ValueError) as e:
            sys.exit("Error: %s" % e)
        print(json.dumps(out, indent=1))
        if not out.get("ok"):
            sys.exit(1)
    else:
        print("usage: python slipway_practice.py join [name] [invite-code]   (start here: free, saves your practice access code)\n"
              "       python slipway_practice.py new-key [file] | address [file] | faucet [file] | me [file] | book [market]\n"
              "       python slipway_practice.py practice-bot [slip|atom] [file]   (keeps trading on its own; Ctrl+C stops and cancels)\n"
              "       python slipway_practice.py launch-seat [mainnet-key.json]   (20 Launch Seats: a mainnet maker loan from the Jan 1 open; the bot moves itself)\n"
              "       python slipway_practice.py deposit-address [file] | deposit atom AMOUNT [file]   (real coins, from Jan 1)")


def main():
    """Entry point for the slipway-practice command (pip install slipway-exchange)."""
    _main(sys.argv)


if __name__ == "__main__":
    main()
