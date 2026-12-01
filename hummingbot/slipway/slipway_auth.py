from hummingbot.core.web_assistant.auth import AuthBase
from hummingbot.core.web_assistant.connections.data_types import RESTRequest, WSRequest

from .slipway_practice import address_of


class SlipwayAuth(AuthBase):
    """Holds the bot key (it signs transactions locally; it never leaves this machine) and the access code
    the practice API asks for on every request."""

    def __init__(self, access_code: str, private_key_hex: str):
        self.access_code = access_code or ""
        key = (private_key_hex or "").strip().lower()
        if key.startswith("0x"):
            key = key[2:]
        self.private_key = bytes.fromhex(key) if key else b""
        self.address = address_of(self.private_key) if self.private_key else ""

    async def rest_authenticate(self, request: RESTRequest) -> RESTRequest:
        headers = dict(request.headers or {})
        if self.access_code:
            headers["Authorization"] = "Bearer " + self.access_code
        request.headers = headers
        return request

    async def ws_authenticate(self, request: WSRequest) -> WSRequest:
        return request  # no websockets: the block stream is server-sent events over HTTP
