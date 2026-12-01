"""Save the Slipway connector keys in Hummingbot's encrypted config without the interactive CLI
(the same file `connect slipway` writes). Handy for headless runs and Docker.

    export SLIPWAY_ACCESS_CODE=your-practice-code
    export CONFIG_PASSWORD=your-hummingbot-password     # sets it if Hummingbot has no password yet
    python connect.py bot-key.json [api_url]

The key file is the one `python ../python/slipway_practice.py new-key` writes. Nothing secret is printed.
"""
import json
import os
import sys

from hummingbot.client.config.config_crypt import ETHKeyFileSecretManger, store_password_verification
from hummingbot.client.config.config_helpers import ClientConfigAdapter
from hummingbot.client.config.security import Security
from hummingbot.connector.exchange.slipway import slipway_constants as CONSTANTS
from hummingbot.connector.exchange.slipway.slipway_practice import address_of
from hummingbot.connector.exchange.slipway.slipway_utils import SlipwayConfigMap


def main():
    key_file = sys.argv[1] if len(sys.argv) > 1 else "bot-key.json"
    api = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("SLIPWAY_API", CONSTANTS.PRACTICE_API)
    code, password = os.environ.get("SLIPWAY_ACCESS_CODE"), os.environ.get("CONFIG_PASSWORD")
    if not code or not password:
        sys.exit("set SLIPWAY_ACCESS_CODE and CONFIG_PASSWORD first")
    with open(key_file) as f:
        key = json.load(f)["private_key"]
    sm = ETHKeyFileSecretManger(password)
    if Security.new_password_required():
        store_password_verification(sm)
    if not Security.login(sm):
        sys.exit("wrong CONFIG_PASSWORD for this Hummingbot")
    Security.update_secure_config(ClientConfigAdapter(SlipwayConfigMap(
        slipway_access_code=code, slipway_private_key=key, slipway_api_url=api)))
    print("Slipway connector saved for " + address_of(bytes.fromhex(key)) + " on " + api)


if __name__ == "__main__":
    main()
