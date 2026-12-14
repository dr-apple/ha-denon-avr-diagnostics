"""Data update coordinator for Denon AVR Diagnostics."""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DenonAvrClient, DenonAvrError, ReceiverSnapshot
from .const import CONF_SCAN_INTERVAL, CONF_USE_TELNET, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# The receiver briefly reports empty signal fields while a stream starts, pauses
# or changes format. Keep the last real value for this many seconds so sensors
# do not flicker to "unknown" in between.
HOLD_SECONDS = 45


class DenonAvrDiagnosticsCoordinator(DataUpdateCoordinator[ReceiverSnapshot]):
    """Coordinate receiver polling across all entities."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: DenonAvrClient) -> None:
        self.config_entry = entry
        self.client = client
        self._last_good: dict[str, tuple[float, Any, dict[str, Any] | None]] = {}
        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_update_data(self) -> ReceiverSnapshot:
        try:
            snapshot = await self.client.async_update(
                use_telnet=self.config_entry.options.get(CONF_USE_TELNET, False)
            )
        except DenonAvrError as err:
            raise UpdateFailed(f"Unable to update receiver: {err}") from err
        self._hold_empty_values(snapshot)
        return snapshot

    def _hold_empty_values(self, snapshot: ReceiverSnapshot) -> None:
        """Keep the last real value for a short time when the receiver reports none."""
        now = time.monotonic()
        for key, value in list(snapshot.values.items()):
            if value not in (None, ""):
                self._last_good[key] = (now, value, snapshot.attributes.get(key))
        for key, (stamp, value, attributes) in self._last_good.items():
            if snapshot.values.get(key) not in (None, "") or now - stamp > HOLD_SECONDS:
                continue
            if key not in snapshot.supported_fields:
                continue
            snapshot.values[key] = value
            if attributes is not None:
                snapshot.attributes[key] = attributes
