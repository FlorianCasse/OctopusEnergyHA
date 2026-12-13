"""Data update coordinator for Octopus Intelligent features."""

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api.intelligent import (
    OctopusDevicesError,
    OctopusHistoryBadRequestError,
    OctopusHistoryComplexityError,
    OctopusHistoryError,
    OctopusHistoryFieldDisabledError,
    OctopusIntelligentApiClient,
    OctopusPlannedDispatchesError,
)
from .const import (
    DISPATCH_EVENT_COMPLETED,
    HISTORY_COLLECT_INTERVAL_MIN,
    HISTORY_CURSOR_OVERLAP_HOURS,
    HISTORY_LOOKBACK_DAYS,
    HISTORY_MAX_PAGES,
    HISTORY_PAGE_SIZE,
    HISTORY_REDUCED_PAGE_SIZE,
    HISTORY_S2_MAX_CONSECUTIVE_400,
    INTELLIGENT_SCAN_INTERVAL,
)
from .credit_estimate import CreditEstimate
from .dispatch_store import (
    SOURCE_S1,
    SOURCE_S2,
    DispatchHistory,
    normalise_charging_session,
    normalise_completed_dispatch,
    parse_utc,
)
from .octopus_french import (
    OctopusAuthError,
    OctopusBlockedError,
    OctopusConnectionError,
)
from .repairs import async_report_api_blocked
from .utils import (
    get_tariff_rate_for_key,
    get_tempo_color_for_prm,
    resolve_hc_schedule,
)

if TYPE_CHECKING:
    from .octopus_french import OctopusFrenchApiClient

_LOGGER = logging.getLogger(__name__)

_FAILURE_KINDS = {
    "OctopusHistoryFieldDisabledError": "field_disabled",
    "OctopusHistoryComplexityError": "complexity",
    "OctopusHistoryBadRequestError": "bad_request",
}


def _format_causes(causes: list[dict[str, Any]]) -> str:
    return (
        "; ".join(
            f"{c['mode'] or 'unknown'}:{c['kind']}[{','.join(c['codes']) or 'none'}]"
            f"@{','.join(c['paths']) or 'none'} x{c['devices']}"
            for c in causes
        )
        or "none"
    )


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
        main_coordinator: Any = None,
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
        # Smart-charge history (lot 2).
        self.main_coordinator = main_coordinator
        self.history = DispatchHistory(hass, config_entry.entry_id)
        self.credit = CreditEstimate(hass, config_entry.entry_id)
        self._monotonic = time.monotonic
        self._last_collect_started: float | None = None
        self._handled_windows: set[tuple[str, str, str]] = set()
        # End times of SMART windows seen, kept even if S3 later drops the window.
        self._deadlines: dict[tuple[str, str, str], datetime] = {}
        self._fresh_windows: dict[str, list[dict[str, Any]]] = {}
        self._s2_disabled = False
        self._s2_reduced = False
        self._s2_400_count = 0
        self._collection_saw_400 = False
        self._manual_refresh = False
        self._devices_complete = True
        # Observable, identifier-free state of the history collection (lot 2b).
        self.history_diagnostics: dict[str, Any] = {
            "path": None,
            "paths": {},
            "s2_failures": [],
            "s1_failures": [],
            "s2_consecutive_failures": 0,
            "s2_reduced": False,
            "s2_disabled": False,
            "s2_disabled_reason": None,
            "s2_bad_request_streak": 0,
            "last_collect_at": None,
        }
        self._logged_history_state: tuple[Any, ...] | None = None
        # Per-collection results keyed by device id (internal, never exposed).
        self._collection_device_ids: list[str] = []
        self._collection_results: dict[
            str,
            tuple[
                str,
                OctopusHistoryError | None,
                OctopusHistoryError | None,
                str | None,
            ],
        ] = {}
        self._s2_disabled_reason: str | None = None
        self._s2_disabled_causes: list[dict[str, Any]] = []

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
        usable = [w for w in windows if isinstance(w, dict)]
        self._windows[device_id] = usable
        self._fresh_windows[device_id] = list(usable)
        self._planned_fetched_at[device_id] = dt_util.utcnow()

    # -- Smart-charge history (lot 2) -------------------------------------------

    def hc_schedule(self) -> dict[str, Any] | None:
        """HC schedule when the account has exactly one electricity PRM with one."""
        data = getattr(self.main_coordinator, "data", None)
        if not isinstance(data, dict):
            return None
        points = (data.get("supply_points") or {}).get("electricity") or []
        prms: list[str] = [
            m["prm"] for m in points if isinstance(m, dict) and m.get("prm")
        ]
        if len(prms) != 1:
            return None
        try:
            schedule = resolve_hc_schedule(
                data, prms[0], get_tempo_color_for_prm(data, prms[0])
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        return schedule if schedule.get("range_count", 0) > 0 else None

    def _should_collect(self, now: datetime) -> bool:
        """Elapsed-time cadence, plus one early collect after each SMART window."""
        started = self._last_collect_started
        if started is None:
            return True
        if self._monotonic() - started >= HISTORY_COLLECT_INTERVAL_MIN * 60:
            return True
        return bool(self._ended_unhandled_windows(now))

    def _ended_unhandled_windows(self, now: datetime) -> set[tuple[str, str, str]]:
        return {key for key, end in self._deadlines.items() if end <= now}

    async def _async_maybe_collect_history(self, devices: list[dict[str, Any]]) -> bool:
        """Collect the history when due; a failure never fails the cycle.

        Returns True when a collection was attempted in this call.
        """
        now = dt_util.utcnow()
        changed = False
        for device_id, windows in self._fresh_windows.items():
            changed |= self.history.update_windows(device_id, windows, now)
            for window in windows:
                end = parse_utc(window.get("end"))
                key = (device_id, str(window.get("start")), str(window.get("end")))
                if (
                    (window.get("type") or "").upper() == "SMART"
                    and end is not None
                    and key not in self._handled_windows
                ):
                    self._deadlines[key] = end
        if changed:
            await self.history.async_save()
        if self._manual_refresh or not self._should_collect(now):
            return False
        self._last_collect_started = self._monotonic()
        for key in self._ended_unhandled_windows(now):
            self._handled_windows.add(key)
            del self._deadlines[key]
        device_ids = [d["id"] for d in devices if d.get("id")]
        self._collection_device_ids = list(device_ids)
        try:
            self._collection_saw_400 = False
            self._collection_results = {}
            try:
                for device_id in device_ids:
                    try:
                        await self._collect_device(
                            device_id,
                            now,
                            len(device_ids) == 1 and self._devices_complete,
                        )
                    except (
                        OctopusHistoryError,
                        ValueError,
                        TypeError,
                        KeyError,
                        AttributeError,
                    ) as err:
                        # Device-specific: the other devices are still collected.
                        # Network, quota and WAF errors still stop the whole pass.
                        _LOGGER.warning(
                            "Smart-charge history unusable for one device: %s", err
                        )
            finally:
                self._count_bad_requests()
                self._finalize_history_diagnostics(now)
                self.history.purge(now)
                await self.history.async_save()
        except OctopusAuthError:
            raise
        except (
            OctopusHistoryError,
            OctopusConnectionError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as err:
            _LOGGER.warning("Smart-charge history collection failed: %s", err)
        return True

    def _tariff_rates(self) -> tuple[float, float] | None:
        """(HP, HC) rates incl. tax of the single electricity PRM, or None."""
        data = getattr(self.main_coordinator, "data", None)
        if not isinstance(data, dict):
            return None
        points = (data.get("supply_points") or {}).get("electricity") or []
        prms = [m["prm"] for m in points if isinstance(m, dict) and m.get("prm")]
        if len(prms) != 1:
            return None
        hp = get_tariff_rate_for_key(data, prms[0], "rate_peak_hours")
        hc = get_tariff_rate_for_key(data, prms[0], "rate_off_peak_hours")
        try:
            return (float(hp), float(hc)) if hp is not None and hc is not None else None
        except (TypeError, ValueError):
            return None

    def _pot_balance(self) -> float | None:
        """Current pot balance in euros, as already read by the main coordinator."""
        data = getattr(self.main_coordinator, "data", None)
        if not isinstance(data, dict):
            return None
        ledger = (data.get("ledgers") or {}).get("POT_LEDGER") or {}
        cents = ledger.get("balance")
        try:
            return float(cents) / 100 if cents is not None else None
        except (TypeError, ValueError):
            return None

    async def _async_update_credit_estimate(self, collected: bool) -> None:
        """Fold the history into the credit estimate; never fails the cycle."""
        now = dt_util.utcnow()
        try:
            # update() first: "late balance" needs the previous cycle's collection.
            self.credit.update(
                list(self.history.data["sessions"].values()),
                now,
                self.hc_schedule(),
                self._tariff_rates(),
                self._pot_balance(),
            )
            if collected is True:
                # Success = the source really delivered: S1, or S2 without error.
                # An S2 attempt that failed (e.g. complexity, retried reduced next
                # slot) leaves its "s2_*" path but with a failure: not a success.
                # Every expected vehicle must have been fully read: a device
                # with no result (device-specific error) or path "none", an S2
                # attempt with a failure, or an incomplete S2 (page without
                # cursor) is partial coverage, not a success.
                expected = self._collection_device_ids
                results = [self._collection_results.get(d) for d in expected]

                def _covered(device_id: str, result: Any) -> bool:
                    if result is None:
                        return False
                    if result[0] == "s1":
                        return True
                    return (
                        result[0].startswith("s2")
                        and result[1] is None
                        and self.history.meta(device_id).get("history_complete") is True
                    )

                ok = bool(expected) and all(
                    _covered(d, r) for d, r in zip(expected, results, strict=True)
                )
                self.credit.note_collection(
                    now,
                    ok,
                    via_s1_only=ok and all(r[0] == "s1" for r in results if r),
                )
            await self.credit.async_save()
        except (ValueError, TypeError, KeyError, AttributeError, OSError) as err:
            _LOGGER.warning("Credit estimate not updated: %s", err)

    def _count_bad_requests(self) -> None:
        """Consecutive collections in HTTP 400: any other outcome resets the run."""
        if not self._collection_saw_400:
            self._s2_400_count = 0
            return
        self._s2_400_count += 1
        if self._s2_400_count >= HISTORY_S2_MAX_CONSECUTIVE_400:
            self._s2_disabled = True
            self._s2_disabled_reason = "bad_request"
            self._s2_disabled_causes = [
                {
                    "kind": "bad_request",
                    "mode": "s2_reduced" if self._s2_reduced else "s2_full",
                    "codes": [],
                    "paths": [],
                    "devices": len(self._collection_results) or 1,
                }
            ]

    def _note_result(
        self,
        device_id: str,
        path: str,
        s2_failure: OctopusHistoryError | None,
        s1_failure: OctopusHistoryError | None = None,
        s2_mode: str | None = None,
    ) -> None:
        self._collection_results[device_id] = (path, s2_failure, s1_failure, s2_mode)

    @staticmethod
    def _causes(
        failures: list[tuple[OctopusHistoryError, str | None]],
    ) -> list[dict[str, Any]]:
        """Group failures by (mode, kind, codes, paths): counts, no identifiers."""
        grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
        for failure, mode in failures:
            kind = _FAILURE_KINDS.get(type(failure).__name__, "error")
            key = (mode, kind, failure.codes, failure.paths)
            entry = grouped.setdefault(
                key,
                {
                    "mode": mode,
                    "kind": kind,
                    "codes": list(failure.codes),
                    "paths": list(failure.paths),
                    "devices": 0,
                },
            )
            entry["devices"] += 1
        return sorted(
            grouped.values(), key=lambda e: (e["mode"] or "", e["kind"], e["codes"])
        )

    def _finalize_history_diagnostics(self, now: datetime) -> None:
        """Aggregate this collection's results (after the 400 count) and log once.

        S2 and S1 causes are kept apart; S1 failures never count as S2 failures.
        A warning is emitted only when the aggregate state changes, so a device
        failing every cycle next to a healthy one logs once, not every cycle.
        """
        results = self._collection_results
        diag = self.history_diagnostics
        counts: dict[str, int] = {}
        s2_failures: list[tuple[OctopusHistoryError, str | None]] = []
        s1_failures: list[tuple[OctopusHistoryError, str | None]] = []
        for path, s2_failure, s1_failure, s2_mode in results.values():
            counts[path] = counts.get(path, 0) + 1
            if s2_failure is not None:
                s2_failures.append((s2_failure, s2_mode))
            if s1_failure is not None:
                s1_failures.append((s1_failure, "s1"))
        s2_causes = self._causes(s2_failures)
        if self._s2_disabled and not s2_causes:
            s2_causes = list(self._s2_disabled_causes)  # S2 skipped: keep the cause
        s1_causes = self._causes(s1_failures)
        if results:
            diag["paths"] = dict(sorted(counts.items()))
            diag["path"] = next(iter(counts)) if len(counts) == 1 else "mixed"
            if s2_failures:
                diag["s2_consecutive_failures"] += 1
            elif any(path.startswith("s2") for path in counts):
                diag["s2_consecutive_failures"] = 0
        diag.update(
            s2_failures=s2_causes,
            s1_failures=s1_causes,
            s2_reduced=self._s2_reduced,
            s2_disabled=self._s2_disabled,
            s2_disabled_reason=self._s2_disabled_reason,
            s2_bad_request_streak=self._s2_400_count,
            last_collect_at=now.isoformat(),
        )
        if not results:
            return
        state = (
            tuple(sorted(counts.items())),
            repr(s2_causes),
            repr(s1_causes),
            self._s2_disabled_reason,
        )
        if state == self._logged_history_state:
            return
        previous, self._logged_history_state = self._logged_history_state, state
        if not s2_causes and not s1_causes:
            if previous is not None:
                _LOGGER.info("Smart-charge history: back to %s", diag["path"])
            return
        _LOGGER.warning(
            "Smart-charge history: paths=%s, S2 causes=%s, S1 causes=%s, "
            "S2 disabled=%s",
            counts,
            _format_causes(s2_causes),
            _format_causes(s1_causes),
            self._s2_disabled_reason or "no",
        )

    def _disable_s2(
        self, reason: str, failure: OctopusHistoryError | None, mode: str | None
    ) -> None:
        self._s2_disabled = True
        self._s2_disabled_reason = reason
        if failure is not None:
            self._s2_disabled_causes = self._causes([(failure, mode)])

    async def _collect_device(
        self, device_id: str, now: datetime, single_device: bool
    ) -> None:
        meta = self.history.meta(device_id)
        self.history.mark_collecting(device_id, now)
        failure: OctopusHistoryError | None = None
        mode = "s2_reduced" if self._s2_reduced else "s2_full"
        if not self._s2_disabled:
            try:
                await self._collect_s2(device_id, now)
            except OctopusHistoryFieldDisabledError as err:
                self._disable_s2("field_disabled", err, mode)
                failure = err
            except OctopusHistoryComplexityError as err:
                failure = err
                if not self._s2_reduced:
                    self._s2_reduced = True  # retry next slot: first=5, no problems
                    self._note_result(device_id, mode, err, None, mode)
                    return
                self._disable_s2("complexity", err, mode)
            except OctopusHistoryBadRequestError as err:
                # Counted once per collection (see _async_maybe_collect_history);
                # S1 fallback in the same collection (below).
                self._collection_saw_400 = True
                failure = err
            except OctopusHistoryError as err:
                # Any other unusable S2 answer (e.g. Kraken KT-CT-7899 "internal
                # error", malformed page): S1 in the same collection, S2 is
                # retried at the next one. Nothing is invented from the answer.
                failure = err
            else:
                self._note_result(device_id, mode, None, None, mode)
                return
        if single_device:
            try:
                await self._collect_s1(device_id, now)
            except OctopusHistoryError as s1_err:
                # Both sources unusable: keep what is stored.
                self._note_result(device_id, "s1_failed", failure, s1_err, mode)
                return
            self._note_result(device_id, "s1", failure, None, mode)
        else:
            meta["history_source"] = "none"
            self._note_result(device_id, "none", failure, None, mode)

    def _publish(
        self,
        sessions: list[dict[str, Any]],
        device_id: str,
        now: datetime,
        complete: bool,
        source: str = SOURCE_S2,
    ) -> None:
        """Ingest sessions and fire one event per new key (not on first import).

        Each source has its own baseline: the first import of a source stays
        silent until it is complete (a paginated first import interrupted by the
        page cap must not emit old sessions later). S1 never completes the S2
        baseline, so the historical catch-up of a later S2 import is always
        silent; a new key only fires once its source has a baseline.
        """
        meta = self.history.meta(device_id)
        flag = "initialized" if source == SOURCE_S2 else "s1_initialized"
        new = self.history.ingest(sessions, now, self.hc_schedule())
        # First S1 fallback after a complete S2 import: the S2 coverage (its
        # cursor) tells new charges (started after it) from catch-up (before).
        s2_cursor = (
            parse_utc(meta.get("cursor"))
            if source == SOURCE_S1 and meta.get("initialized")
            else None
        )
        for session in new:
            start = parse_utc(session["start"])
            if meta.get(flag) or (
                s2_cursor is not None and start is not None and start >= s2_cursor
            ):
                self.hass.bus.async_fire(DISPATCH_EVENT_COMPLETED, dict(session))
                if source == SOURCE_S1:
                    self.history.mark_announced(session)
        if complete:
            meta[flag] = True
        meta["last_refresh"] = now.isoformat()
        oldest = min(
            (s for s in (parse_utc(x["start"]) for x in sessions) if s), default=None
        )
        if oldest is not None:
            observed = (now - oldest).days
            meta["history_depth_observed_days"] = max(
                observed, meta.get("history_depth_observed_days") or 0
            )

    async def _collect_s2(self, device_id: str, now: datetime) -> None:
        meta = self.history.meta(device_id)
        reduced = self._s2_reduced
        after = meta.get("resume_after")
        if after and parse_utc(meta.get("pending_since")) is not None:
            series_floor = parse_utc(meta["pending_since"])
        else:
            after = None
            series_floor = now - timedelta(days=HISTORY_LOOKBACK_DAYS)
            cursor = parse_utc(meta.get("cursor"))
            if cursor is not None:
                series_floor = min(
                    series_floor, cursor - timedelta(hours=HISTORY_CURSOR_OVERLAP_HOURS)
                )
            after = series_floor.isoformat()
            meta["pending_since"] = after
        nodes: list[Any] = []
        complete = True
        resume: str | None = None
        for page_index in range(HISTORY_MAX_PAGES):
            page = await self.intelligent_client.get_charging_sessions_page(
                self.account_number,
                device_id,
                after,
                HISTORY_REDUCED_PAGE_SIZE if reduced else HISTORY_PAGE_SIZE,
                include_problems=not reduced,
            )
            nodes.extend(page["nodes"])
            if not page["has_next_page"]:
                break
            if not page["end_cursor"]:
                complete = False  # cannot continue: ingest what we have, no resume
                break
            after = page["end_cursor"]
            if page_index == HISTORY_MAX_PAGES - 1:
                complete, resume = False, after
        sessions = [
            s
            for node in nodes
            if (s := normalise_charging_session(node, device_id, now)) is not None
        ]
        self._publish(sessions, device_id, now, complete)
        meta["history_source"] = SOURCE_S2
        meta["history_complete"] = complete
        if complete:
            meta["cursor"] = now.isoformat()
            meta.pop("resume_after", None)
            meta.pop("pending_since", None)
            if series_floor is not None:
                self.history.record_coverage(device_id, series_floor, now)
        elif resume:
            meta["resume_after"] = resume

    async def _collect_s1(self, device_id: str, now: datetime) -> None:
        items = await self.intelligent_client.get_completed_dispatches(
            self.account_number
        )
        sessions = [
            s
            for item in items
            if (s := normalise_completed_dispatch(item, device_id, now)) is not None
        ]
        self._publish(sessions, device_id, now, True, SOURCE_S1)
        meta = self.history.meta(device_id)
        meta["history_source"] = SOURCE_S1
        if not meta.get("resume_after"):
            meta["history_complete"] = True
        # S1 serves the last ~12 h: it only covers that range.
        self.history.record_coverage(device_id, now - timedelta(hours=12), now)

    async def async_manual_refresh(self) -> None:
        """Refresh on demand (force_update): never starts a history collection."""
        self._manual_refresh = True
        try:
            await self.async_refresh()
        finally:
            self._manual_refresh = False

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
            self._fresh_windows = {}
            self._devices_complete = getattr(devices, "complete", True)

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

            result = {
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
            collected = await self._async_maybe_collect_history(devices)
            await self._async_update_credit_estimate(collected)
            return result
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
