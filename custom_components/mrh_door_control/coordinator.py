import requests
import aiohttp
import asyncio
import logging
import re

import async_timeout
from datetime import timedelta

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

DOMAIN = "mrh_door_control"
_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 5
# Used until a device proves its change notifications reach us, and for firmware without them
FAST_POLL = timedelta(seconds=1)
# Fallback once notifications work. Devices forget us after 90 seconds without a poll, so keep well under that.
SLOW_POLL = timedelta(seconds=30)
PIN_KEY_RE = re.compile(r"^D(IN)?\d+$")
# Ask the device to drop the socket after each response so it never holds idle connections open
REQUEST_HEADERS = {"Connection": "close"}


def entity_uid_prefix(url: str) -> str:
    # Entity unique_ids are "<prefix>_<pin>"; the reconfigure flow rewrites this prefix when the URL changes
    return url.replace("http://", "").replace("https://","").replace(".", "_")


def describe_error(e: Exception) -> str:
    # asyncio.TimeoutError has an empty message, so always lead with the exception type
    return f"{type(e).__name__}: {e}" if str(e) else type(e).__name__


async def fetch_status(session: aiohttp.ClientSession, api_url: str, params: dict | None = None) -> dict:
    try:
        # Keep the timeout tight so failures return fast
        async with async_timeout.timeout(REQUEST_TIMEOUT):
            async with session.get(api_url, params=params, headers=REQUEST_HEADERS) as response:
                if response.status == 200:
                    return await response.json(content_type=None)  # device sometimes sends text/html
                raise UpdateFailed(f"HTTP {response.status} from {api_url}")
    except (asyncio.TimeoutError, aiohttp.ClientError) as e:
        # Network/timeout -> handled as UpdateFailed so HA degrades gracefully
        raise UpdateFailed(f"Network error talking to {api_url}: {describe_error(e)}") from e


def _pins(data) -> dict:
    return {k: v for k, v in data.items() if PIN_KEY_RE.match(k)} if isinstance(data, dict) else {}


class DoorCoordinator(DataUpdateCoordinator):
    """Polls one device. Shared by every config entry that points at the same URL.

    Devices with notification support send a UDP packet when a pin changes, which triggers a poll. Polling only
    slows down once such a packet has arrived, and speeds up again if a poll fails or finds an unannounced change.
    """

    def __init__(self, hass, url, listener):
        super().__init__(
            hass,
            logger=_LOGGER,  # your logger
            name=f"Door Coordinator ({url})",
            # Shared across entries, so not tied to any one entry's lifecycle; __init__.py shuts it down
            config_entry=None,
            update_method=self._async_update,
            update_interval=FAST_POLL,
        )

        self.url = url
        self.session = async_get_clientsession(hass)
        # The device serves one client at a time, so polls and commands queue here instead of on its sockets
        self._request_lock = asyncio.Lock()

        self._listener = listener
        self._notify_token = listener.register(self._handle_notify)
        self._notify_confirmed = False
        # A pin change is expected in the next poll: the device announced one, or we sent a command
        self._change_expected = False
        self._poll_wanted = False
        self._notify_task = None

    async def async_shutdown(self):
        self._listener.unregister(self._notify_token)
        if self._notify_task is not None:
            self._notify_task.cancel()
        await super().async_shutdown()

    def _handle_notify(self, event: str):
        self._notify_confirmed = True
        if event != "change":
            return
        self._change_expected = True
        self._poll_wanted = True
        if self._notify_task is None or self._notify_task.done():
            self._notify_task = self.hass.async_create_background_task(
                self._async_poll_on_notify(), f"{self.name} notify poll"
            )

    async def _async_poll_on_notify(self):
        # async_refresh waits for any poll in progress then polls again, as that one may predate the change
        while self._poll_wanted:
            self._poll_wanted = False
            await self.async_refresh()

    async def _async_update(self):
        try:
            async with self._request_lock:
                expected, self._change_expected = self._change_expected, False
                params = self._listener.poll_params(self._notify_token, self._notify_confirmed)
                data = await fetch_status(self.session, self.url, params)
        except Exception:
            # The device may have restarted and forgotten us
            self._notify_confirmed = False
            self.update_interval = FAST_POLL
            raise
        changed = self.data is not None and _pins(data) != _pins(self.data)
        if changed and self._notify_confirmed and not (expected or self._change_expected):
            _LOGGER.debug("%s changed without a notification, returning to fast polling", self.url)
            self._notify_confirmed = False
        self.update_interval = SLOW_POLL if self._notify_confirmed else FAST_POLL
        return data

    async def async_send_command(self, payload: str):
        headers = {**REQUEST_HEADERS, "Content-Type": "text/plain"}
        async with self._request_lock:
            self._change_expected = True
            try:
                async with async_timeout.timeout(REQUEST_TIMEOUT):
                    async with self.session.post(self.url, data=payload, headers=headers) as response:
                        if response.status != 200:
                            _LOGGER.error(f"Failed to send command {payload}. Server: {self.url} Response Status: {response.status}")
            except (asyncio.TimeoutError, aiohttp.ClientError) as e:
                raise HomeAssistantError(f"Failed to send command {payload} to {self.url}: {describe_error(e)}") from e
