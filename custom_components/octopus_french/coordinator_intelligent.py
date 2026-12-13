"""Data update coordinator for Octopus Intelligent features."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api.intelligent import (
    OctopusDevicesError,
    OctopusIntelligentApiClient,
    OctopusPlannedDispatchesError,
)
from .const import INTELLIGENT_SCAN_INTERVAL
from .octopus_french import (
    OctopusAuthError,
    OctopusBlockedError,
    OctopusConnectionError,
)
from .repairs import async_report_api_blocked

if TYPE_CHECKING:
    from .octopus_french import OctopusFrenchApiClient

_LOGGER = logging.getLogger(__name__)

_WEEKEND_DAYS = frozenset({"SATURDAY", "SUNDAY"})


def _normalise_target_time(value: Any) -> Any:
    """Convert a GraphQL `Time` value to the select's HH:MM format."""
    if isinstance(value, str) and value.count(":") >= 2:
        return value[:5]
    return value


def preferences_from_schedules(preferences: dict[str, Any] | None) -> dict[str, Any]:
    """Convert a device's schedules into weekday and weekend targets."""
    result: dict[str, Any] = {}
    for schedule in (preferences or {}).get("schedules") or []:
        day = (schedule.get("dayOfWeek") or "").upper()
        prefix = "weekend" if day in _WEEKEND_DAYS else "weekday"
        if f"{prefix}TargetTime" in result:
            continue
        result[f"{prefix}TargetTime"] = _normalise_target_time(schedule.get("time"))
        result[f"{prefix}TargetSoc"] = schedule.get("max")
    return result


class OctopusIntelligentDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the Intelligent API."""

    ACTIVE_CHARGING_STATES: ClassVar[set[str]] = {
        "BOOSTING",
        "SMART_CONTROL_IN_PROGRESS",
        "TEST_CHARGE_IN_PROGRESS",
    }

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: OctopusFrenchApiClient,
        account_number: str,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name="Octopus Intelligent",
            update_interval=timedelta(minutes=INTELLIGENT_SCAN_INTERVAL),
            config_entry=config_entry,
        )
        self.api_client = api_client
        self.intelligent_client = OctopusIntelligentApiClient(api_client)
        self.account_number = account_number
        # Last usable S3 answer per device: windows and the time it was received.
        # Only a usable answer replaces them (see _fetch_planned_windows).
        self._windows: dict[str, list[dict[str, Any]]] = {}
        self._planned_fetched_at: dict[str, datetime] = {}
        self._preferences: dict[str, Any] = {}

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        """Return a device by its id."""
        if not self.data:
            return None
        for device in self.data.get("devices", []):
            if device.get("id") == device_id:
                return device
        return None

    def get_preferences(self, device_id: str) -> dict[str, Any]:
        """Return the charging preferences of a device."""
        data = self.data or {}
        account_preferences = data.get("preferences") or {}
        device_preferences = (data.get("device_preferences") or {}).get(device_id) or {}
        return {
            **account_preferences,
            **{k: v for k, v in device_preferences.items() if v is not None},
        }

    def is_device_active(self, device_id: str) -> bool:
        """Return whether a device is currently charging."""
        device = self.get_device(device_id) or {}
        status_data = device.get("status", {})
        current_state = status_data.get("currentState") or status_data.get("current")
        return current_state in self.ACTIVE_CHARGING_STATES

    async def _fetch_preferences(self) -> dict[str, Any]:
        """Account preferences; on a read failure keep the previous ones.

        The statuses and windows received in the same cycle must still be
        published, so a preferences outage must not fail the whole cycle.
        """
        try:
            self._preferences = (
                await self.intelligent_client.get_vehicle_charging_preferences(
                    self.account_number
                )
            )
        except (OctopusAuthError, OctopusBlockedError):
            raise
        except (OctopusConnectionError, RuntimeError) as err:
            _LOGGER.debug("Preferences not refreshed, keeping previous ones: %s", err)
        return self._preferences

    async def _fetch_planned_windows(self, device_id: str) -> None:
        """Refresh one device's remembered windows from a usable S3 answer.

        Any failure (unusable answer, network, quota) leaves the previous
        windows and their timestamp untouched and does not fail the cycle.
        Authentication and WAF errors keep their cycle-level handling.
        """
        try:
            windows = await self.intelligent_client.get_flex_planned_dispatches(
                device_id
            )
        except (OctopusAuthError, OctopusBlockedError):
            raise
        except (
            OctopusPlannedDispatchesError,
            OctopusConnectionError,
            RuntimeError,
        ) as err:
            _LOGGER.debug(
                "Planned dispatches not refreshed, keeping previous windows: %s", err
            )
            return
        self._windows[device_id] = [w for w in windows if isinstance(w, dict)]
        self._planned_fetched_at[device_id] = dt_util.utcnow()

    async def async_refresh_devices(self) -> None:
        """Refresh only device list, not all coordinator data."""
        try:
            devices = await self.intelligent_client.get_devices(self.account_number)
            if self.data is not None:
                self.data["devices"] = devices
                self.async_set_updated_data(self.data)
        except (
            OctopusAuthError,
            OctopusConnectionError,
            OctopusDevicesError,
            RuntimeError,
        ) as err:
            _LOGGER.error(
                "Failed to refresh Octopus Intelligent devices for account %s: %s",
                self.account_number,
                err,
            )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch all intelligent data from API."""
        if self.data is not None and await self.api_client.async_should_skip_cycle():
            _LOGGER.debug("API budget low or paused: keeping the previous data")
            return self.data
        try:
            try:
                devices = await self.intelligent_client.get_devices(self.account_number)
            except OctopusDevicesError as err:
                if self.data is None:
                    devices = []
                else:
                    # Error response, not an empty account: keep the last data.
                    _LOGGER.warning(
                        "Devices response unusable, keeping previous data: %s", err
                    )
                    return self.data

            preferences: dict[str, Any] = {}

            if devices:
                device_ids = [
                    device_id for device in devices if (device_id := device.get("id"))
                ]
                preferences, _ = await asyncio.gather(
                    self._fetch_preferences(),
                    asyncio.gather(
                        *(
                            self._fetch_planned_windows(device_id)
                            for device_id in device_ids
                        )
                    ),
                )

            return {
                "devices": devices,
                "preferences": preferences,
                "device_preferences": {
                    device_id: preferences_from_schedules(device.get("preferences"))
                    for device in devices
                    if (device_id := device.get("id"))
                },
                "dispatches": {
                    device_id: list(self._windows.get(device_id, []))
                    for device in devices
                    if (device_id := device.get("id"))
                },
                "planned_fetched_at": {
                    device_id: self._planned_fetched_at[device_id]
                    for device in devices
                    if (device_id := device.get("id"))
                    if device_id in self._planned_fetched_at
                },
                "boost_refusal_reasons": [],
            }
        except OctopusAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except OctopusBlockedError as err:
            async_report_api_blocked(self.hass)
            raise UpdateFailed(
                f"Intelligent API blocked by CloudFront/WAF: {err}"
            ) from err
        except (OctopusConnectionError, RuntimeError) as err:
            raise UpdateFailed(
                f"Error communicating with Intelligent API: {err}"
            ) from err
