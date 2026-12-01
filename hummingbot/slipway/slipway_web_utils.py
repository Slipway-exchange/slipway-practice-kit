import time
from typing import Optional

from hummingbot.core.api_throttler.async_throttler import AsyncThrottler
from hummingbot.core.web_assistant.auth import AuthBase
from hummingbot.core.web_assistant.connections.data_types import RESTRequest
from hummingbot.core.web_assistant.rest_pre_processors import RESTPreProcessorBase
from hummingbot.core.web_assistant.web_assistants_factory import WebAssistantsFactory

from . import slipway_constants as CONSTANTS

# The connector's "domain" is the bot API base URL (the practice exchange by default).


class SlipwayAccessCodePreProcessor(RESTPreProcessorBase):
    """Every call to the practice API carries the access code, public data included."""

    def __init__(self, access_code: str):
        self._access_code = access_code

    async def pre_process(self, request: RESTRequest) -> RESTRequest:
        headers = dict(request.headers or {})
        if self._access_code:
            headers["Authorization"] = "Bearer " + self._access_code
        headers.setdefault("Content-Type", "application/json")
        request.headers = headers
        return request


def public_rest_url(path_url: str, domain: str = CONSTANTS.PRACTICE_API) -> str:
    base = domain if domain and domain.startswith("http") else CONSTANTS.PRACTICE_API
    return base.rstrip("/") + path_url


private_rest_url = public_rest_url


def build_api_factory(throttler: Optional[AsyncThrottler] = None, access_code: str = "",
                      auth: Optional[AuthBase] = None) -> WebAssistantsFactory:
    return WebAssistantsFactory(
        throttler=throttler or create_throttler(),
        auth=auth,
        rest_pre_processors=[SlipwayAccessCodePreProcessor(access_code)],
    )


def create_throttler() -> AsyncThrottler:
    return AsyncThrottler(CONSTANTS.RATE_LIMITS)


async def get_current_server_time(throttler: Optional[AsyncThrottler] = None,
                                  domain: str = CONSTANTS.PRACTICE_API) -> float:
    # Orders are signed transactions with an account sequence, not timestamped requests: local time is enough.
    return time.time() * 1e3
