"""Binary sensors for OctopusFrench Energy integration."""

from datetime import datetime, timedelta
from typing import Any

# HA >= 2026.10 déplace BinarySensorDeviceClass dans binary_sensor.const, absent
# des versions antérieures : on garde l'import historique, toujours réexporté.
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,  # pyright: ignore[reportPrivateImportUsage]
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    DISPATCH_BLOCKING_STATES,
    DISPATCH_PLANNED_MAX_AGE_MINUTES,
    DOMAIN,
)
from .coordinator import OctopusFrenchDataUpdateCoordinator
from .coordinator_intelligent import OctopusIntelligentDataUpdateCoordinator
from .utils import get_tempo_color_for_prm, is_off_peak_at, resolve_hc_schedule

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up OctopusFrench binary sensors."""
    intelligent = config_entry.runtime_data.intelligent_coordinator
    if intelligent is not None and intelligent.data:
        async_add_entities(
            OctopusIntelligentDispatchActiveBinarySensor(
                intelligent, device_id, device.get("name", "Véhicule")
            )
            for device in intelligent.data.get("devices", [])
            if (device_id := device.get("id"))
        )

    coordinator = config_entry.runtime_data.coordinator

    if not (data := coordinator.data):
        return

    if not isinstance(data, dict):
        return

    sensors = []

    supply_points = data.get("supply_points", {})
    electricity_points = supply_points.get("electricity", [])

    for meter in electricity_points:
        prm_id = meter.get("prm")
        if not prm_id:
            continue

        tempo_color = get_tempo_color_for_prm(data, prm_id)
        schedule = resolve_hc_schedule(data, prm_id, tempo_color)

        if schedule["range_count"] > 0:
            sensors.append(
                OctopusFrenchHcBinarySensor(
                    coordinator=coordinator,
                    prm_id=prm_id,
                )
            )

    if sensors:
        async_add_entities(sensors)


class OctopusFrenchHcBinarySensor(
    CoordinatorEntity[OctopusFrenchDataUpdateCoordinator], BinarySensorEntity
):
    """Binary sensor indicating if current time is in HC (Heures Creuses) period."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(
        self, coordinator: OctopusFrenchDataUpdateCoordinator, prm_id: str
    ) -> None:
        """Initialize the HC binary sensor."""
        super().__init__(coordinator)
        self._prm_id = prm_id
        self._attr_unique_id = f"{DOMAIN}_{prm_id}_hc_active"
        self._attr_translation_key = "hc_active"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, prm_id)},
        )
        self._update_attrs()

    async def async_added_to_hass(self) -> None:
        """When entity is added to hass."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._async_update_state, second=0)
        )

    async def _async_update_state(self, now: datetime | None = None) -> None:
        """Update state based on current time."""
        self._update_attrs()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Recompute derived attributes when coordinator data changes."""
        self._update_attrs()
        super()._handle_coordinator_update()

    def _update_attrs(self) -> None:
        """Refresh the cached attribute values from schedule and current time."""
        is_on = self._compute_is_on()
        self._attr_is_on = is_on
        self._attr_icon = "mdi:clock-check" if is_on else "mdi:clock-outline"
        self._attr_extra_state_attributes = self._compute_attributes()

    def _resolve_hc_schedule(self) -> dict[str, Any]:
        """Return the best available HC schedule from coordinator data."""
        data = self.coordinator.data or {}
        tempo_color = get_tempo_color_for_prm(data, self._prm_id)
        return resolve_hc_schedule(data, self._prm_id, tempo_color)

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            self.coordinator.last_update_success
            and self.coordinator.data is not None
            and self._resolve_hc_schedule()["range_count"] > 0
        )

    def _compute_is_on(self) -> bool:
        """Return True if current time is within HC periods."""
        schedule = self._resolve_hc_schedule()
        if not schedule["ranges"]:
            return False
        try:
            now = dt_util.now().time()
        except (AttributeError, ValueError):
            return False
        return is_off_peak_at(schedule, now)

    def _compute_attributes(self) -> dict[str, Any]:
        """Return HC schedule information."""
        schedule = self._resolve_hc_schedule()
        ranges = schedule["ranges"]

        attributes: dict[str, Any] = {
            "hc_schedule_available": len(ranges) > 0,
            "total_hc_hours": schedule["total_hours"],
            "hc_type": schedule.get("type") or "Unknown",
            "hc_source": schedule["source"],
        }

        for i, r in enumerate(ranges, 1):
            attributes[f"hc_range_{i}"] = f"{r['start']} - {r['end']}"
            attributes[f"hc_range_{i}_duration_h"] = r["duration_hours"]

        return attributes


def _parse_utc(value: Any) -> datetime | None:
    """Parse an API timestamp to an aware UTC datetime (naive means UTC)."""
    if not isinstance(value, str):
        return None
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt_util.UTC)
    return parsed.astimezone(dt_util.UTC)


class OctopusIntelligentDispatchActiveBinarySensor(
    CoordinatorEntity[OctopusIntelligentDataUpdateCoordinator], BinarySensorEntity
):
    """On while an announced SMART dispatch window covers the current instant.

    The ``SMART_CONTROL_IN_PROGRESS`` status alone never turns it on (it also
    means "scheduled"): it is only exposed as the ``smart_control_hint`` attribute.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(
        self,
        coordinator: OctopusIntelligentDataUpdateCoordinator,
        device_id: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{DOMAIN}_{device_id}_dispatch_active"
        self._attr_translation_key = "dispatch_active"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            model=device_name,
        )
        self._update_attrs()

    async def async_added_to_hass(self) -> None:
        """Recompute every minute so window edges are not missed."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._async_update_state, second=0)
        )

    async def _async_update_state(self, now: datetime | None = None) -> None:
        """Update state based on current time."""
        self._update_attrs()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Recompute derived attributes when coordinator data changes."""
        self._update_attrs()
        super()._handle_coordinator_update()

    def _fetched_at(self) -> datetime | None:
        data = self.coordinator.data or {}
        value = (data.get("planned_fetched_at") or {}).get(self._device_id)
        return value if isinstance(value, datetime) else None

    @property
    def available(self) -> bool:
        """Unavailable until a usable answer exists, and 60 min after the last one."""
        fetched_at = self._fetched_at()
        if fetched_at is None:
            return False
        return dt_util.utcnow() - fetched_at <= timedelta(
            minutes=DISPATCH_PLANNED_MAX_AGE_MINUTES
        )

    def _smart_windows(self) -> list[tuple[datetime, datetime]]:
        data = self.coordinator.data or {}
        windows: list[tuple[datetime, datetime]] = []
        for window in (data.get("dispatches") or {}).get(self._device_id) or []:
            if (window.get("type") or "").upper() != "SMART":
                continue
            start = _parse_utc(window.get("start"))
            end = _parse_utc(window.get("end"))
            if start is not None and end is not None and start < end:
                windows.append((start, end))
        return sorted(windows)

    def _update_attrs(self) -> None:
        """Refresh state and attributes from the remembered windows and now."""
        now = dt_util.utcnow()
        device = self.coordinator.get_device(self._device_id)
        status = (device or {}).get("status") or {}
        current_state = status.get("currentState")
        is_suspended = bool(status.get("isSuspended"))
        windows = self._smart_windows()
        current = [w for w in windows if w[0] <= now < w[1]]
        # A device missing from the latest list has no known status: never on.
        blocked = (
            device is None or is_suspended or current_state in DISPATCH_BLOCKING_STATES
        )

        self._attr_is_on = bool(current) and not blocked
        self._attr_icon = "mdi:ev-station" if self._attr_is_on else "mdi:ev-plug-type2"
        upcoming = [w[0] for w in windows if w[0] > now]
        fetched_at = self._fetched_at()
        self._attr_extra_state_attributes = {
            "current_start": min(w[0] for w in current).isoformat()
            if current
            else None,
            "current_end": max(w[1] for w in current).isoformat() if current else None,
            "next_start": upcoming[0].isoformat() if upcoming else None,
            "smart_control_hint": current_state == "SMART_CONTROL_IN_PROGRESS",
            "is_suspended": is_suspended,
            "planned_fetched_at": fetched_at.isoformat() if fetched_at else None,
        }
