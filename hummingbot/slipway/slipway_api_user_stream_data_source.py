import asyncio
import json
import time
from typing import TYPE_CHECKING, Optional

import aiohttp

from hummingbot.core.data_type.user_stream_tracker_data_source import UserStreamTrackerDataSource

from . import slipway_constants as CONSTANTS
from . import slipway_web_utils as web_utils

if TYPE_CHECKING:
    from .slipway_exchange import SlipwayExchange


class SlipwayAPIUserStreamDataSource(UserStreamTrackerDataSource):
    """Follows the bot API's block stream (server-sent events): one event per block with that block's public
    trades and this wallet's fills. Each event goes on the user stream queue as it is."""

    def __init__(self, connector: "SlipwayExchange"):
        super().__init__()
        self._connector = connector
        self._last_recv = 0.0

    @property
    def last_recv_time(self) -> float:
        return self._last_recv

    async def listen_for_user_stream(self, output: asyncio.Queue):
        while True:
            try:
                await self._follow(output)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.logger().warning(f"Slipway block stream dropped ({e}); reconnecting.")
            self._connector._stream_gap()
            await self._sleep(2.0)

    async def _follow(self, output: asyncio.Queue):
        url = web_utils.public_rest_url(CONSTANTS.STREAM_PATH, self._connector.domain)
        headers = {"Accept": "text/event-stream"}
        if self._connector.access_code:
            headers["Authorization"] = "Bearer " + self._connector.access_code
        timeout = aiohttp.ClientTimeout(total=None, sock_read=60)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params={"owner": self._connector.address}, headers=headers) as resp:
                if resp.status != 200:
                    raise IOError(f"stream HTTP {resp.status}: {(await resp.text())[:200]}")
                self._last_recv = time.time()
                data = []
                async for raw in resp.content:
                    line = raw.decode().rstrip("\r\n")
                    self._last_recv = time.time()  # keep-alive comments count too
                    if line.startswith("data: "):
                        data.append(line[6:])
                    elif not line and data:
                        output.put_nowait(json.loads("\n".join(data)))
                        data = []
        raise ConnectionError("stream closed")

    async def _connected_websocket_assistant(self):
        raise NotImplementedError  # not used: listen_for_user_stream is overridden

    async def _subscribe_channels(self, websocket_assistant):
        raise NotImplementedError

    async def stop(self):
        pass

    async def _on_user_stream_interruption(self, websocket_assistant: Optional[object]):
        pass
