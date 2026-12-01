from decimal import Decimal

from pydantic import ConfigDict, Field, SecretStr

from hummingbot.client.config.config_data_types import BaseConnectorConfigMap
from hummingbot.core.data_type.trade_fee import TradeFeeSchema

from . import slipway_constants as CONSTANTS

CENTRALIZED = True  # an order book with a REST API; your key signs on your machine
EXAMPLE_PAIR = "ATOM-USDC"

# Base tier. Fees are paid in USDC on both sides; a buy's fee is added on top of its cost.
DEFAULT_FEES = TradeFeeSchema(
    maker_percent_fee_decimal=Decimal("0.00015"),
    taker_percent_fee_decimal=Decimal("0.0004"),
)


class SlipwayConfigMap(BaseConnectorConfigMap):
    connector: str = "slipway"
    slipway_access_code: SecretStr = Field(
        default=...,
        json_schema_extra={
            "prompt": "Enter your Slipway practice access code",
            "is_secure": True,
            "is_connect_key": True,
            "prompt_on_new": True,
        },
    )
    slipway_private_key: SecretStr = Field(
        default=...,
        json_schema_extra={
            "prompt": "Enter your bot's private key (hex, the private_key in bot-key.json)",
            "is_secure": True,
            "is_connect_key": True,
            "prompt_on_new": True,
        },
    )
    slipway_api_url: str = Field(
        default=CONSTANTS.PRACTICE_API,
        json_schema_extra={
            "prompt": "Enter the Slipway bot API URL",
            "is_secure": False,
            "is_connect_key": True,
            "prompt_on_new": True,
        },
    )
    model_config = ConfigDict(title="slipway")


KEYS = SlipwayConfigMap.model_construct()
