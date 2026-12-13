"""API client for Octopus Intelligent features."""

import re
from typing import TYPE_CHECKING, Any

from ..octopus_french import (
    OctopusAuthError,
    OctopusBlockedError,
    OctopusConnectionError,
)

if TYPE_CHECKING:
    from ..octopus_french import OctopusFrenchApiClient

MUTATION_TRIGGER_BOOST_CHARGE = """
mutation updateBoostCharge($deviceId: String!) {
  updateBoostCharge(input: { deviceId: $deviceId, action: BOOST }) {
    id
    name
  }
}
"""

MUTATION_CANCEL_BOOST_CHARGE = """
mutation updateBoostCharge($deviceId: String!) {
  updateBoostCharge(input: { deviceId: $deviceId, action: CANCEL }) {
    id
    name
  }
}
"""

QUERY_DEVICES = """
query devices($accountNumber: String!) {
  devices(accountNumber: $accountNumber) {
    id
    name
    status {
      current
      currentState
      isSuspended
    }
    preferences {
      mode
      unit
      targetType
      schedules {
        dayOfWeek
        time
        min
        max
      }
    }
  }
}
"""

MUTATION_UPDATE_DEVICE_SMART_CONTROL = """
mutation updateDeviceSmartControl($deviceId: ID!, $action: SmartControlAction!) {
  updateDeviceSmartControl(input: { deviceId: $deviceId, action: $action }) {
    id
    name
    status {
      isSuspended
    }
  }
}
"""

QUERY_VEHICLE_CHARGING_PREFERENCES = """
query vehicleChargingPreferences($accountNumber: String!) {
  vehicleChargingPreferences(accountNumber: $accountNumber) {
    weekdayTargetSoc
    weekdayTargetTime
    weekendTargetSoc
    weekendTargetTime
  }
}
"""

QUERY_FLEX_PLANNED_DISPATCHES = """
query flexPlannedDispatches($deviceId: String!) {
  flexPlannedDispatches(deviceId: $deviceId) {
    start
    end
    type
    energyAddedKwh
  }
}
"""

_CHARGING_SESSION_SELECTION = """
        pageInfo { hasNextPage endCursor }
        edges {
          node {
            start
            end
            stateOfChargeChange
            stateOfChargeFinal
            energyAdded { value unit }
            cost { amountAsMinorUnits currencyDetails { iso4217CurrencyCode } }
            ... on SmartFlexChargingSession {
              type
              dispatches { start end type energyAddedKwh }
              __PROBLEMS__
            }
          }
        }
"""

_PROBLEMS_SELECTION = """problems {
                ... on SmartFlexChargingError { cause }
                ... on SmartFlexChargingTruncation { truncationCause }
              }"""


def build_charging_sessions_query(include_problems: bool = True) -> str:
    """Return the S2 query; the reduced form drops ``problems`` (complexity)."""
    selection = _CHARGING_SESSION_SELECTION.replace(
        "__PROBLEMS__", _PROBLEMS_SELECTION if include_problems else ""
    )
    return f"""
query chargingSessions($accountNumber: String!, $deviceId: String!, $after: DateTime!, $first: Int!) {{
  devices(accountNumber: $accountNumber, deviceId: $deviceId) {{
    id
    ... on SmartFlexVehicle {{
      chargingSessions(first: $first, after: $after) {{{selection}      }}
    }}
    ... on SmartFlexChargePoint {{
      chargingSessions(first: $first, after: $after) {{{selection}      }}
    }}
  }}
}}
"""


QUERY_COMPLETED_DISPATCHES = """
query completedDispatches($accountNumber: String!) {
  completedDispatches(accountNumber: $accountNumber) {
    start
    end
    delta
    meta { location source }
  }
}
"""

MUTATION_SET_DEVICE_PREFERENCES = """
mutation setDevicePreferences($deviceId: ID!, $time: Time!, $max: Decimal!) {
  setDevicePreferences(input: {
    deviceId: $deviceId
    mode: CHARGE
    unit: PERCENTAGE
    schedules: [
      { dayOfWeek: MONDAY, time: $time, max: $max }
      { dayOfWeek: TUESDAY, time: $time, max: $max }
      { dayOfWeek: WEDNESDAY, time: $time, max: $max }
      { dayOfWeek: THURSDAY, time: $time, max: $max }
      { dayOfWeek: FRIDAY, time: $time, max: $max }
      { dayOfWeek: SATURDAY, time: $time, max: $max }
      { dayOfWeek: SUNDAY, time: $time, max: $max }
    ]
  }) {
    id
    preferences {
      schedules { dayOfWeek time max }
    }
  }
}
"""


class OctopusPlannedDispatchesError(Exception):
    """Raised when a flexPlannedDispatches response cannot be used.

    A usable response has no ``errors`` key and a list (possibly empty) under
    ``data.flexPlannedDispatches``. Anything else must not be read as "no
    dispatch", otherwise an API hiccup would look like an empty schedule.
    """


class DeviceList(list):
    """Devices list that remembers whether the answer was complete.

    ``complete`` is False when the response carried ``errors`` or malformed
    entries: the usable devices still serve the lot 1 entities, but the list
    cannot be trusted to confirm how many devices the account has.
    """

    complete: bool = True


class OctopusDevicesError(Exception):
    """Raised when the devices response cannot be read.

    A valid empty list means "no device"; an error response must never be
    mistaken for it, or the last known device status would be lost.
    """


class OctopusHistoryError(Exception):
    """Raised when a S2/S1 history response cannot be used.

    ``codes`` and ``paths`` carry only the Kraken ``extensions.errorCode`` values
    and the GraphQL ``path`` of the errors (field names and list indexes): never
    a message, which could echo an identifier.
    """

    def __init__(
        self,
        message: str = "",
        codes: tuple[str, ...] = (),
        paths: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.codes = codes
        self.paths = paths


class OctopusHistoryFieldDisabledError(OctopusHistoryError):
    """The field is disabled (KT-CT-1113) or rejected by schema validation."""


class OctopusHistoryComplexityError(OctopusHistoryError):
    """The query is too complex (KT-CT-1188)."""


class OctopusHistoryBadRequestError(OctopusHistoryError):
    """HTTP 400 without a qualifying GraphQL error code."""


_PATH_PART = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_CODE_PART = re.compile(r"KT-[A-Z]{2}-\d{1,6}")


def _safe_path(path: Any) -> str | None:
    """Render a GraphQL error path ("devices.[].chargingSessions") without values."""
    if not isinstance(path, list):
        return None
    parts = [
        "[]" if isinstance(p, int) else p
        for p in path[:8]
        if isinstance(p, int) or (isinstance(p, str) and _PATH_PART.fullmatch(p))
    ]
    return ".".join(parts) or None


_VALIDATION_MARKERS = (
    "cannot query field",
    "unknown type",
    "unknown argument",
    "unknown fragment",
    "unknown directive",
)


def _check_history_errors(response: dict[str, Any]) -> None:
    """Raise the dedicated exception when ``errors`` is present (shape validated)."""
    if "errors" not in response:
        return
    errors = response.get("errors")
    items = (
        [e for e in errors if isinstance(e, dict)] if isinstance(errors, list) else []
    )
    codes: set[str] = set()
    paths: set[str] = set()
    messages: list[str] = []
    for error in items:
        extensions = error.get("extensions")
        if (
            isinstance(extensions, dict)
            and isinstance(extensions.get("errorCode"), str)
            and _CODE_PART.fullmatch(extensions["errorCode"])
        ):
            codes.add(extensions["errorCode"])
        if (path := _safe_path(error.get("path"))) is not None:
            paths.add(path)
        messages.append(str(error.get("message") or ""))
    code_t, path_t = tuple(sorted(codes)), tuple(sorted(paths))
    if "KT-CT-1113" in codes or any(
        marker in message.lower()
        for message in messages
        for marker in _VALIDATION_MARKERS
    ):
        raise OctopusHistoryFieldDisabledError(
            "; ".join(code_t) or "validation", code_t, path_t
        )
    if "KT-CT-1188" in codes:
        raise OctopusHistoryComplexityError("KT-CT-1188", code_t, path_t)
    raise OctopusHistoryError(
        "history response contains errors: " + (", ".join(code_t) or "unknown"),
        code_t,
        path_t,
    )


async def _execute_history(
    api_client: Any, query: str, variables: dict[str, Any]
) -> dict[str, Any]:
    """Run a history query; map HTTP 400, errors and unreadable bodies."""
    try:
        response = await api_client.execute_with_auth(
            query, variables, log_errors=False
        )
    except (OctopusAuthError, OctopusBlockedError):
        raise
    except OctopusConnectionError as err:
        if type(err) is OctopusConnectionError and "HTTP 400" in str(err):
            raise OctopusHistoryBadRequestError(str(err)) from err
        raise
    if not isinstance(response, dict):
        raise OctopusHistoryError("history response is not an object")
    _check_history_errors(response)
    return response


class OctopusIntelligentApiClient:
    """Client for Octopus Intelligent API."""

    def __init__(self, api_client: OctopusFrenchApiClient) -> None:
        """Initialize the client."""
        self.api_client = api_client

    async def _update_boost_charge(
        self, device_id: str, mutation: str
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """Update boost charge (trigger or cancel). Returns (data, refusal_reasons)."""
        response = await self.api_client.execute_with_auth(
            mutation, {"deviceId": device_id}
        )

        refusal_reasons: list[str] = []
        if response and "errors" in response:
            for error in response.get("errors", []):
                extensions = error.get("extensions", {})
                refusal_reasons.extend(extensions.get("boostChargeRefusalReasons", []))

        data = (
            (response.get("data") or {}).get("updateBoostCharge") if response else None
        )
        return data, refusal_reasons

    async def trigger_boost_charge(
        self, device_id: str
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """Trigger boost charge. Returns (data, refusal_reasons)."""
        return await self._update_boost_charge(device_id, MUTATION_TRIGGER_BOOST_CHARGE)

    async def cancel_boost_charge(
        self, device_id: str
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """Cancel boost charge. Returns (data, refusal_reasons)."""
        return await self._update_boost_charge(device_id, MUTATION_CANCEL_BOOST_CHARGE)

    async def _update_smart_control(self, device_id: str, action: str) -> bool:
        """Suspend or unsuspend Octopus's automatic smart control of a device."""
        response = await self.api_client.execute_with_auth(
            MUTATION_UPDATE_DEVICE_SMART_CONTROL,
            {"deviceId": device_id, "action": action},
        )
        if response and "errors" in response:
            return False
        return response is not None and "data" in response

    async def suspend_smart_control(self, device_id: str) -> bool:
        """Suspend Octopus's automatic smart control (stops it interrupting charging)."""
        return await self._update_smart_control(device_id, "SUSPEND")

    async def unsuspend_smart_control(self, device_id: str) -> bool:
        """Restore Octopus's automatic smart control."""
        return await self._update_smart_control(device_id, "UNSUSPEND")

    async def get_devices(self, account_number: str) -> list[dict[str, Any]]:
        """Get list of Intelligent devices for an account."""
        response = await self.api_client.execute_with_auth(
            QUERY_DEVICES, {"accountNumber": account_number}
        )
        if not isinstance(response, dict):
            raise OctopusDevicesError("devices response is missing")
        data = response.get("data")
        raw = data.get("devices") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise OctopusDevicesError("devices missing or not a list")
        devices = DeviceList(d for d in raw if isinstance(d, dict) and d.get("id"))
        # Errors with at least one usable device = partial answer: keep them.
        if "errors" in response and not devices:
            raise OctopusDevicesError("errors and no usable device")
        devices.complete = "errors" not in response and len(devices) == len(raw)
        return devices

    async def get_vehicle_charging_preferences(
        self, account_number: str
    ) -> dict[str, Any]:
        """Get vehicle charging preferences for an account."""
        response = await self.api_client.execute_with_auth(
            QUERY_VEHICLE_CHARGING_PREFERENCES, {"accountNumber": account_number}
        )
        return (
            (response.get("data") or {}).get("vehicleChargingPreferences", {})
            if response
            else {}
        )

    async def get_flex_planned_dispatches(self, device_id: str) -> list[dict[str, Any]]:
        """Get planned flex dispatch windows for a device.

        Raises OctopusPlannedDispatchesError when the response is not usable
        (``errors`` key, missing ``data``, null or non-list field).
        """
        try:
            response = await self.api_client.execute_with_auth(
                QUERY_FLEX_PLANNED_DISPATCHES, {"deviceId": device_id}
            )
        except (OctopusAuthError, OctopusBlockedError):
            raise
        except (OctopusConnectionError, RuntimeError, ValueError, TypeError) as err:
            raise OctopusPlannedDispatchesError(
                f"planned dispatches unreadable: {err}"
            ) from err
        if not isinstance(response, dict):
            raise OctopusPlannedDispatchesError("empty response")
        if "errors" in response:
            raise OctopusPlannedDispatchesError("response contains GraphQL errors")
        data = response.get("data")
        windows = data.get("flexPlannedDispatches") if isinstance(data, dict) else None
        if not isinstance(windows, list):
            raise OctopusPlannedDispatchesError(
                "flexPlannedDispatches missing or not a list"
            )
        # The schema declares nullable items ([SmartFlexDispatch]): drop them here.
        return [window for window in windows if isinstance(window, dict)]

    async def get_charging_sessions_page(
        self,
        account_number: str,
        device_id: str,
        after: str,
        first: int,
        include_problems: bool = True,
    ) -> dict[str, Any]:
        """Return one S2 page: ``nodes``, ``has_next_page``, ``end_cursor``.

        Raises OctopusHistoryError (or a subclass) when the answer is unusable;
        nothing is ever invented from a partial or malformed response.
        """
        response = await _execute_history(
            self.api_client,
            build_charging_sessions_query(include_problems),
            {
                "accountNumber": account_number,
                "deviceId": device_id,
                "after": after,
                "first": first,
            },
        )
        data = response.get("data")
        devices = data.get("devices") if isinstance(data, dict) else None
        if not isinstance(devices, list):
            raise OctopusHistoryError("devices missing or not a list")
        connection = next(
            (
                device["chargingSessions"]
                for device in devices
                if isinstance(device, dict)
                and device.get("id") == device_id
                and isinstance(device.get("chargingSessions"), dict)
            ),
            None,
        )
        if connection is None:
            raise OctopusHistoryError("chargingSessions missing for this device")
        edges = connection.get("edges")
        if not isinstance(edges, list):
            raise OctopusHistoryError("edges missing or not a list")
        page_info = connection.get("pageInfo")
        if not isinstance(page_info, dict):
            raise OctopusHistoryError("pageInfo missing")
        has_next = page_info.get("hasNextPage")
        if not isinstance(has_next, bool):
            raise OctopusHistoryError("pageInfo.hasNextPage is not a boolean")
        cursor = page_info.get("endCursor")
        return {
            "nodes": [
                edge["node"]
                for edge in edges
                if isinstance(edge, dict) and isinstance(edge.get("node"), dict)
            ],
            "has_next_page": has_next,
            "end_cursor": cursor if isinstance(cursor, str) and cursor else None,
        }

    async def get_completed_dispatches(
        self, account_number: str
    ) -> list[dict[str, Any]]:
        """Return the S1 completed dispatches (account level, ~12 h)."""
        response = await _execute_history(
            self.api_client,
            QUERY_COMPLETED_DISPATCHES,
            {"accountNumber": account_number},
        )
        data = response.get("data")
        items = data.get("completedDispatches") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise OctopusHistoryError("completedDispatches missing or not a list")
        return [item for item in items if isinstance(item, dict)]

    async def _send_device_preferences(
        self, device_id: str, target_time: str, target_soc: int
    ) -> bool:
        """Send device preferences mutation (same value for all 7 days)."""
        response = await self.api_client.execute_with_auth(
            MUTATION_SET_DEVICE_PREFERENCES,
            {"deviceId": device_id, "time": target_time, "max": target_soc},
        )
        if response and "errors" in response:
            return False
        return response is not None and "data" in response

    async def set_target_soc(
        self, device_id: str, target_soc: int, current_time: str
    ) -> bool:
        """Set target state of charge, keeping current target time."""
        return await self._send_device_preferences(device_id, current_time, target_soc)

    async def set_target_time(
        self, device_id: str, target_time: str, current_soc: int
    ) -> bool:
        """Set target charging time, keeping current target SOC."""
        return await self._send_device_preferences(device_id, target_time, current_soc)
