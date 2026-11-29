"""Run Freqtrade with Slipway added to ccxt.

Freqtrade looks exchanges up by name in the ccxt package (getattr(ccxt, name)),
and Slipway isn't in ccxt's own list yet. This launcher adds it first, then hands
over to Freqtrade unchanged, so every Freqtrade command works:

    python freqtrade_slipway.py trade --config config.slipway.json --strategy SlipwaySample
    python freqtrade_slipway.py show-config --config config.slipway.json
    python freqtrade_slipway.py list-markets --config config.slipway.json

It finds slipway_ccxt.py next to it or in ../python (or set SLIPWAY_KITS to the
folder that has slipway_ccxt.py and slipway_practice.py).
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for d in (os.environ.get("SLIPWAY_KITS"), HERE, os.path.join(HERE, "..", "python")):
    if d and os.path.exists(os.path.join(d, "slipway_ccxt.py")):
        sys.path.insert(0, os.path.abspath(d))
        break

import slipway_ccxt  # noqa: E402

slipway_ccxt.register()

from freqtrade.main import main  # noqa: E402

if __name__ == "__main__":
    main()
