"""Receives "a pin changed, poll me" UDP packets from controllers.

A coordinator adds poll_params() to its status request, which registers this listener with the device.
Firmware without notification support ignores the parameters and is simply polled.
"""
import asyncio
import json
import logging
import secrets

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)

# Fixed so it can be allowed through a firewall or published from a container
NOTIFY_PORT = 28555


class NotifyListener(asyncio.DatagramProtocol):
    """One UDP socket shared by every coordinator, which are told apart by token."""

    def __init__(self):
        self._transport = None
        self._handlers = {}

    async def async_start(self, hass: HomeAssistant):
        try:
            self._transport, _ = await hass.loop.create_datagram_endpoint(
                lambda: self, local_addr=("0.0.0.0", NOTIFY_PORT)
            )
        except OSError as e:
            _LOGGER.warning("Could not listen on UDP port %s, devices will only be polled: %s", NOTIFY_PORT, e)
            return
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._handle_stop)

    @callback
    def _handle_stop(self, event):
        self.close()

    def close(self):
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def register(self, handler) -> int:
        """Returns the token a device must send for handler(event) to be called."""
        token = secrets.randbelow(2**31 - 1) + 1  # device stores it as a signed 32 bit number
        self._handlers[token] = handler
        return token

    def unregister(self, token: int):
        self._handlers.pop(token, None)

    def poll_params(self, token: int, confirmed: bool) -> dict:
        if self._transport is None:
            return {}
        params = {"notify": str(NOTIFY_PORT), "token": str(token)}
        if not confirmed:
            params["hello"] = "1"  # asks the device to send a packet now, proving they get through
        return params

    def datagram_received(self, data, addr):
        try:
            message = json.loads(data)
            handler = self._handlers.get(message["token"])
            event = message["event"]
        except (ValueError, KeyError, TypeError):
            _LOGGER.debug("Ignored malformed packet from %s", addr)
            return
        if handler is not None:
            handler(event)

    def error_received(self, exc):
        _LOGGER.debug("UDP listener error: %s", exc)
