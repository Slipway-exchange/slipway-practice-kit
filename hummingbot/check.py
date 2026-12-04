"""Check the Slipway connector outside a strategy: connect, wait until ready, show the book and balances,
and with --order place a small buy 20% below the best bid and cancel it.

    export SLIPWAY_ACCESS_CODE=your-practice-code
    python check.py bot-key.json [--pair ATOM-USDC] [--order]
"""
import argparse
import asyncio
import json
import os
import time
from decimal import Decimal

from hummingbot.connector.exchange.slipway import slipway_constants as CONSTANTS
from hummingbot.connector.exchange.slipway.slipway_exchange import SlipwayExchange
from hummingbot.core.clock import Clock, ClockMode
from hummingbot.core.data_type.common import OrderType


async def main(a):
    with open(a.key_file) as f:
        key = json.load(f)["private_key"]
    ex = SlipwayExchange(slipway_access_code=os.environ["SLIPWAY_ACCESS_CODE"], slipway_private_key=key,
                         slipway_api_url=os.environ.get("SLIPWAY_API", CONSTANTS.PRACTICE_API), trading_pairs=[a.pair])
    clock = Clock(ClockMode.REALTIME, tick_size=1.0)
    clock.add_iterator(ex)
    await ex.start_network()
    with clock:
        task = asyncio.ensure_future(clock.run())
        t0 = time.time()
        while not ex.ready and time.time() - t0 < 60:
            await asyncio.sleep(1)
        print("address", ex.address, "ready", ex.ready, ex.status_dict)
        ob = ex.get_order_book(a.pair)
        print("best bid", ob.get_price(False), "best ask", ob.get_price(True))
        print("balances", {k: str(v) for k, v in ex.get_all_balances().items()})
        if a.order:
            price = ex.quantize_order_price(a.pair, Decimal(str(ob.get_price(False))) * Decimal("0.8"))  # under the 25% outside-price guard
            amount = ex.quantize_order_amount(a.pair, (Decimal("1.5") / price).quantize(Decimal("0.000001")))
            oid = ex.buy(a.pair, amount, OrderType.LIMIT, price)
            for _ in range(20):
                await asyncio.sleep(1)
                o = ex.in_flight_orders.get(oid)
                if o and o.exchange_order_id:
                    break
            print("placed", oid, "->", o and o.exchange_order_id, o and o.current_state)
            ex.cancel(a.pair, oid)
            for _ in range(20):
                await asyncio.sleep(1)
                if oid not in ex.in_flight_orders:
                    break
            print("canceled", oid not in ex.in_flight_orders)
        task.cancel()
        try:
            await task
        except BaseException:
            pass
    await ex.stop_network()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("key_file")
    p.add_argument("--pair", default="ATOM-USDC")
    p.add_argument("--order", action="store_true")
    asyncio.run(main(p.parse_args()))
