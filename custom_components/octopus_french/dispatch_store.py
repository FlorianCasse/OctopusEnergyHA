"""Smart-charge session history: model, monotonic credit, prorata, persistence.

A *session* is the stored unit and the unit of credit. Nothing here talks to
the API: the coordinator feeds normalised sessions in. Malformed items are
skipped, never repaired, and a partial answer never erases or invents data.
"""

from __future__ import annotations

import itertools
import json
import logging
import math
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    DOMAIN,
    HISTORY_ATTR_MAX_BYTES,
    HISTORY_ATTR_SESSIONS,
    HISTORY_MAX_SESSIONS,
    HISTORY_RETENTION_DAYS,
    HISTORY_WINDOW_RETENTION_HOURS,
)
from .utils import is_off_peak_at

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
LOCAL_TZ = ZoneInfo("Europe/Paris")
SOURCE_S2 = "charging_sessions"
SOURCE_S1 = "completed_dispatches"
_TYPES = ("SMART", "BOOST", "TEST")
_EPS = 1e-9


def store_key(entry_id: str) -> str:
    """Return the Store key of a config entry."""
    return f"{DOMAIN}.dispatches.{entry_id}"


def parse_utc(value: Any) -> datetime | None:
    """Parse an API timestamp to aware UTC (naive means UTC); None if unreadable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(microsecond=0)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def to_float(value: Any) -> float | None:
    """Decimal (string or number) to a finite float; None otherwise."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _energy_kwh(energy: Any) -> float | None:
    if not isinstance(energy, dict):
        return None
    value = to_float(energy.get("value"))
    if value is None:
        return None
    unit = str(energy.get("unit") or "").upper().replace(" ", "_")
    if unit in {"WH", "WATT_HOURS", "WATT_HOUR"}:
        return value / 1000
    return value


def session_key(device_id: str, start: datetime) -> str:
    """Key = (device_id, session start in UTC, to the second)."""
    return f"{device_id}|{start.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%S')}"


def _normalise_problems(raw: Any) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return problems
    for item in raw:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("truncationCause"), str):
            problems.append({"kind": "truncation", "cause": item["truncationCause"]})
        elif isinstance(item.get("cause"), str):
            problems.append({"kind": "error", "cause": item["cause"]})
    return problems


def _normalise_dispatches(raw: Any) -> list[dict[str, Any]]:
    dispatches: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return dispatches
    for item in raw:
        if not isinstance(item, dict):
            continue
        start, end = parse_utc(item.get("start")), parse_utc(item.get("end"))
        if start is None or end is None or end < start:
            continue
        kind = str(item.get("type") or "").upper()
        dispatches.append(
            {
                "start": _iso(start),
                "end": _iso(end),
                "type": kind if kind in _TYPES else "UNKNOWN",
                "energy_kwh": to_float(item.get("energyAddedKwh")),
            }
        )
    return dispatches


def normalise_charging_session(
    node: Any, device_id: str, now: datetime
) -> dict[str, Any] | None:
    """Normalise one S2 node; None if unusable or not finished yet."""
    if not isinstance(node, dict):
        return None
    start, end = parse_utc(node.get("start")), parse_utc(node.get("end"))
    if start is None or end is None or end < start or end > now:
        return None
    kind = str(node.get("type") or "").upper()
    raw_cost = node.get("cost")
    cost: dict[str, Any] = raw_cost if isinstance(raw_cost, dict) else {}
    minor = to_float(cost.get("amountAsMinorUnits"))
    details = cost.get("currencyDetails")
    currency = details.get("iso4217CurrencyCode") if isinstance(details, dict) else None
    return {
        "device_id": device_id,
        "start": _iso(start),
        "end": _iso(end),
        "type": kind if kind in _TYPES else "UNKNOWN",
        "source": SOURCE_S2,
        "session_energy_kwh": _energy_kwh(node.get("energyAdded")),
        "cost_minor_units": int(minor) if minor is not None else None,
        "cost_currency": currency if isinstance(currency, str) else None,
        "dispatches": _normalise_dispatches(node.get("dispatches")),
        "problems": _normalise_problems(node.get("problems")),
        "delta_kwh": None,
    }


def normalise_completed_dispatch(
    node: Any, device_id: str, now: datetime
) -> dict[str, Any] | None:
    """Normalise one S1 item: type UNKNOWN, signed delta kept."""
    if not isinstance(node, dict):
        return None
    start, end = parse_utc(node.get("start")), parse_utc(node.get("end"))
    if start is None or end is None or end < start or end > now:
        return None
    delta = to_float(node.get("delta"))
    return {
        "device_id": device_id,
        "start": _iso(start),
        "end": _iso(end),
        "type": "UNKNOWN",
        "source": SOURCE_S1,
        "session_energy_kwh": -delta if delta is not None and delta < 0 else None,
        "cost_minor_units": None,
        "cost_currency": None,
        "dispatches": [],
        "problems": [],
        "delta_kwh": delta,
    }


# --- Off-peak prorata ---------------------------------------------------------


def _local_to_utc(day: date, clock: str) -> list[datetime]:
    """UTC instants of a local wall time: two when the clock repeats it (autumn)."""
    try:
        hours, minutes = clock.split(":")[:2]
        wall = time(int(hours), int(minutes))
    except (ValueError, IndexError, AttributeError):
        return []
    return sorted(
        {
            datetime.combine(day, wall, tzinfo=LOCAL_TZ)
            .replace(fold=fold)
            .astimezone(UTC)
            for fold in (0, 1)
        }
    )


def outside_hc_fraction(
    start: datetime, end: datetime, schedule: dict[str, Any]
) -> float:
    """Share of [start, end) outside the HC ranges, by duration (local time).

    The interval is cut at every HC boundary (built per local day, both
    occurrences of a repeated autumn hour, so DST changes are handled) and each segment is classified at its midpoint.
    """
    total = (end - start).total_seconds()
    if total <= 0:
        in_hc = is_off_peak_at(schedule, start.astimezone(LOCAL_TZ).time())
        return 0.0 if in_hc else 1.0
    first = start.astimezone(LOCAL_TZ).date() - timedelta(days=1)
    last = end.astimezone(LOCAL_TZ).date() + timedelta(days=1)
    points = {start, end}
    # Clock changes (whole UTC hours): without a cut there a segment could
    # straddle the repeated or skipped hour and be classified at a wrong midpoint.
    probe = start.replace(minute=0, second=0, microsecond=0)
    while probe < end:
        following = probe + timedelta(hours=1)
        if probe.astimezone(LOCAL_TZ).utcoffset() != following.astimezone(
            LOCAL_TZ
        ).utcoffset() and (start < following < end):
            points.add(following)
        probe = following
    day = first
    while day <= last:
        for slot in schedule.get("ranges") or []:
            for edge in ("start", "end"):
                for boundary in _local_to_utc(day, str(slot.get(edge))):
                    if start < boundary < end:
                        points.add(boundary)
        day += timedelta(days=1)
    ordered = sorted(points)
    outside = 0.0
    for left, right in itertools.pairwise(ordered):
        midpoint = (left + (right - left) / 2).astimezone(LOCAL_TZ)
        if not is_off_peak_at(schedule, midpoint.time()):
            outside += (right - left).total_seconds()
    return outside / total


# --- Energy of a session ------------------------------------------------------


def compute_piloted(session: dict[str, Any], schedule: dict[str, Any] | None) -> None:
    """Set ``smart_kwh``, ``smart_outside_hc_kwh`` and ``piloted`` at one level.

    1. dispatches present and every SMART one has an energy: their sum;
    2. else a SMART session with a known session energy: that energy;
    3. else None (SMART, unknown energy) or 0 (BOOST/TEST/UNKNOWN, no SMART).
    """
    dispatches = session.get("dispatches") or []
    smart = [d for d in dispatches if d.get("type") == "SMART"]
    intervals: list[tuple[str, str, float]] = []
    smart_kwh: float | None

    if dispatches and all(d.get("energy_kwh") is not None for d in smart):
        intervals = [(d["start"], d["end"], d["energy_kwh"]) for d in smart]
        smart_kwh = sum(i[2] for i in intervals)
    elif (
        session.get("type") == "SMART" and session.get("session_energy_kwh") is not None
    ):
        energy: float = session["session_energy_kwh"]
        smart_kwh = energy
        intervals = [(session["start"], session["end"], energy)]
    elif smart or session.get("type") == "SMART":
        smart_kwh = None
    else:
        smart_kwh = 0.0

    session["smart_kwh"] = smart_kwh
    piloted: list[dict[str, Any]] = []
    outside_total: float | None = 0.0 if smart_kwh is not None else None
    for start_iso, end_iso, kwh in intervals:
        outside: float | None = None
        start, end = parse_utc(start_iso), parse_utc(end_iso)
        if schedule is not None and start is not None and end is not None:
            outside = kwh * outside_hc_fraction(start, end, schedule)
        piloted.append(
            {"start": start_iso, "end": end_iso, "kwh": kwh, "outside_kwh": outside}
        )
        outside_total = (
            None
            if outside is None or outside_total is None
            else outside_total + outside
        )
    if smart_kwh is not None and not intervals and schedule is None:
        outside_total = None
    session["piloted"] = piloted
    session["smart_outside_hc_kwh"] = outside_total


def _overlap_seconds(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float:
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds())


class DispatchHistory:
    """Persistent session history with monotonic credit per session key."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Create the history; call async_load before use."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, store_key(entry_id)
        )
        self.data: dict[str, Any] = self._empty()

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {"sessions": {}, "totals": {}, "meta": {}, "windows": {}}

    async def async_load(self) -> None:
        """Load the Store; an unreadable file starts empty (never invents data)."""
        loaded = await self._store.async_load()
        if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), dict):
            data = self._empty()
            for key in data:
                if isinstance(loaded.get(key), dict):
                    data[key] = loaded[key]
            self.data = data

    async def async_save(self) -> None:
        """Persist the history."""
        await self._store.async_save(self.data)

    async def async_remove(self) -> None:
        """Delete the Store file."""
        await self._store.async_remove()

    # -- per device accessors

    def meta(self, device_id: str) -> dict[str, Any]:
        """Return (creating it) the per-device metadata."""
        return self.data["meta"].setdefault(device_id, {})

    def totals(self, device_id: str) -> dict[str, float]:
        """Return the monotonic cumuls of a device."""
        totals = self.data["totals"].setdefault(device_id, {})
        totals.setdefault("smart_kwh", 0.0)
        totals.setdefault("smart_outside_hc_kwh", 0.0)
        return totals

    def device_sessions(self, device_id: str) -> list[dict[str, Any]]:
        """Return the stored sessions of a device, oldest first."""
        return sorted(
            (s for s in self.data["sessions"].values() if s["device_id"] == device_id),
            key=lambda s: s["start"],
        )

    def record_coverage(self, device_id: str, since: datetime, until: datetime) -> None:
        """Record that [since, until] was read completely.

        A new range that overlaps or touches the known one extends it; a range
        separated by a gap replaces it (the gap stays uncovered, never filled).
        """
        meta = self.meta(device_id)
        old_since = parse_utc(meta.get("covered_since"))
        old_until = parse_utc(meta.get("covered_until"))
        if old_since is not None and old_until is not None and since <= old_until:
            since = min(since, old_since)
            until = max(until, old_until)
        meta["covered_since"] = _iso(since)
        meta["covered_until"] = _iso(until)
        dirty = parse_utc(meta.get("dirty_from"))
        if dirty is not None and since <= dirty:
            meta.pop("dirty_from", None)

    @staticmethod
    def _month_bounds(month: tuple[int, int]) -> tuple[datetime, datetime]:
        year, number = month
        nxt = (year + 1, 1) if number == 12 else (year, number + 1)
        return (
            datetime(year, number, 1, tzinfo=LOCAL_TZ).astimezone(UTC),
            datetime(nxt[0], nxt[1], 1, tzinfo=LOCAL_TZ).astimezone(UTC),
        )

    def mark_collecting(self, device_id: str, now: datetime) -> None:
        """A collection starts: data after the covered frontier is unconfirmed.

        Cleared only by a complete read reaching back to this point.
        """
        meta = self.meta(device_id)
        if meta.get("dirty_from") is None:
            meta["dirty_from"] = meta.get("covered_until") or _iso(now)

    def _month_covered(
        self, device_id: str, month: tuple[int, int], now: datetime
    ) -> bool:
        meta = self.meta(device_id)
        since = parse_utc(meta.get("covered_since"))
        until = parse_utc(meta.get("covered_until"))
        if since is None or until is None:
            return False
        start, end = self._month_bounds(month)
        # A closed month needs coverage up to its midnight; the current one is
        # kept valid between collections unless a collection is unconfirmed.
        if since > start or (end <= now and until < end):
            return False
        # An open pagination or failed collection invalidates every month it
        # touches (those ending after the first unconfirmed instant).
        dirty = parse_utc(meta.get("dirty_from"))
        return dirty is None or end <= dirty

    # -- windows (S3) kept 48 h to corroborate S1 records

    def update_windows(
        self, device_id: str, windows: list[dict[str, Any]], now: datetime
    ) -> bool:
        """Merge windows seen in a fresh S3 answer; return True if they changed.

        Keyed by (start, type), latest end wins. ``seen`` is the time of the last
        real observation: callers must not pass cached windows.
        """
        before = {
            (w["start"], w["type"], w["end"])
            for w in self.data["windows"].get(device_id, [])
        }
        kept = {
            (w["start"], w["type"]): w
            for w in self.data["windows"].get(device_id, [])
            if (seen := parse_utc(w.get("seen")))
            and seen > now - timedelta(hours=HISTORY_WINDOW_RETENTION_HOURS)
        }
        for window in windows:
            if not isinstance(window, dict):
                continue
            start, end = parse_utc(window.get("start")), parse_utc(window.get("end"))
            kind = str(window.get("type") or "").upper()
            if start is None or end is None or kind not in _TYPES:
                continue
            kept[(_iso(start), kind)] = {
                "start": _iso(start),
                "end": _iso(end),
                "type": kind,
                "seen": _iso(now),
            }
        self.data["windows"][device_id] = list(kept.values())
        return before != {(w["start"], w["type"], w["end"]) for w in kept.values()}

    def _corroborated_smart(self, session: dict[str, Any], now: datetime) -> bool:
        start, end = parse_utc(session["start"]), parse_utc(session["end"])
        if start is None or end is None:
            return False
        smart = boost = False
        floor = now - timedelta(hours=HISTORY_WINDOW_RETENTION_HOURS)
        for window in self.data["windows"].get(session["device_id"], []):
            seen = parse_utc(window.get("seen"))
            if seen is None or seen <= floor:
                continue  # expired: also applies to windows reloaded from the Store
            w0, w1 = parse_utc(window.get("start")), parse_utc(window.get("end"))
            if w0 is None or w1 is None:
                continue
            overlap = _overlap_seconds(start, end, w0, w1)
            if window["type"] == "SMART" and overlap >= 60:
                smart = True
            elif window["type"] == "BOOST" and overlap > 0:
                boost = True
        return smart and not boost

    # -- ingestion

    @staticmethod
    def _contains(outer: dict[str, Any], inner: dict[str, Any]) -> bool:
        return outer["start"] <= inner["start"] and inner["end"] <= outer["end"]

    def ingest(
        self,
        sessions: list[dict[str, Any]],
        now: datetime,
        schedule: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Merge normalised sessions; return the sessions whose key is new."""
        new: list[dict[str, Any]] = []
        stored = self.data["sessions"]
        for incoming in sessions:
            start = parse_utc(incoming["start"])
            if start is None:
                continue
            device_id = incoming["device_id"]
            key = session_key(device_id, start)
            floor = parse_utc(self.meta(device_id).get("purged_before"))
            if floor is not None and start <= floor and key not in stored:
                continue  # purged or evicted: never credited or notified twice
            if incoming["source"] == SOURCE_S1:
                if any(
                    s["source"] == SOURCE_S2
                    and s["device_id"] == device_id
                    and self._contains(s, incoming)
                    for s in stored.values()
                ):
                    continue  # already described by a S2 session
                # Only an import (negative delta) can be a charge: delta >= 0 or
                # null stays UNKNOWN even under a SMART window.
                if incoming.get(
                    "session_energy_kwh"
                ) is not None and self._corroborated_smart(incoming, now):
                    incoming = {**incoming, "type": "SMART"}
            existing = stored.get(key)
            if existing is None:
                record = {
                    **incoming,
                    "first_seen": _iso(now),
                    "credited_kwh": 0.0,
                    "credited_outside_hc_kwh": 0.0,
                }
                is_new = True
            else:
                if existing["source"] == SOURCE_S2 and incoming["source"] == SOURCE_S1:
                    continue  # S2 prevails: never downgrade a S2 record
                record = {
                    **existing,
                    **incoming,
                    "first_seen": existing["first_seen"],
                    "credited_kwh": existing["credited_kwh"],
                    "credited_outside_hc_kwh": existing["credited_outside_hc_kwh"],
                }
                is_new = False
            if record["source"] == SOURCE_S2 and self._absorb_s1(key, record):
                is_new = False  # announced from S1: no second event
            compute_piloted(record, schedule)
            self._credit(record)
            stored[key] = record
            if is_new:
                new.append(record)
        return new

    def mark_announced(self, session: dict[str, Any]) -> None:
        """Remember that an event was fired for this stored session."""
        start = parse_utc(session["start"])
        if start is None:
            return
        stored = self.data["sessions"].get(session_key(session["device_id"], start))
        if stored is not None:
            stored["announced"] = True

    def _absorb_s1(self, key: str, record: dict[str, Any]) -> bool:
        """Delete the S1 sessions contained in a S2 one, carrying their credit."""
        absorbed = False
        for other_key, other in list(self.data["sessions"].items()):
            if (
                other_key != key
                and other["source"] == SOURCE_S1
                and other["device_id"] == record["device_id"]
                and self._contains(record, other)
            ):
                record["credited_kwh"] += other["credited_kwh"]
                record["credited_outside_hc_kwh"] += other["credited_outside_hc_kwh"]
                del self.data["sessions"][other_key]
                absorbed = absorbed or bool(other.get("announced"))
        return absorbed

    def _credit(self, record: dict[str, Any]) -> None:
        """Monotonic credit: add max(0, current - already credited), never subtract."""
        totals = self.totals(record["device_id"])
        for current_field, credited_field in (
            ("smart_kwh", "credited_kwh"),
            ("smart_outside_hc_kwh", "credited_outside_hc_kwh"),
        ):
            current = record.get(current_field)
            if current is None:
                continue
            add = max(0.0, current - record[credited_field])
            if add > _EPS:
                record[credited_field] += add
                totals[current_field] += add
            elif record[credited_field] - current > _EPS:
                _LOGGER.warning(
                    "Smart-charge session value dropped from %.3f to %.3f kWh: "
                    "credit kept (over-credit)",
                    record[credited_field],
                    current,
                )

    def overcredited_kwh(self, device_id: str) -> float:
        """Sum of credited - current when positive (never subtracted from cumuls)."""
        return round(
            sum(
                max(0.0, s["credited_kwh"] - s["smart_kwh"])
                for s in self.device_sessions(device_id)
                if s.get("smart_kwh") is not None
            ),
            6,
        )

    def _forget(self, key: str) -> None:
        """Delete a session and remember how far back deletions went."""
        session = self.data["sessions"].pop(key)
        meta = self.meta(session["device_id"])
        start = parse_utc(session["start"])
        known = parse_utc(meta.get("purged_before"))
        if start is not None and (known is None or start > known):
            meta["purged_before"] = _iso(start)

    def purge(self, now: datetime) -> None:
        """Drop sessions older than 400 days, then the oldest beyond 2000."""
        sessions = self.data["sessions"]
        limit = _iso(now - timedelta(days=HISTORY_RETENTION_DAYS))
        for key in [k for k, s in sessions.items() if s["start"] < limit]:
            self._forget(key)
        excess = len(sessions) - HISTORY_MAX_SESSIONS
        if excess > 0:
            for key in sorted(sessions, key=lambda k: sessions[k]["start"])[:excess]:
                self._forget(key)
        # Age purge also bars re-ingestion of anything older than the limit.
        floor = parse_utc(limit)
        for device_id in {s["device_id"] for s in sessions.values()} | set(
            self.data["meta"]
        ):
            meta = self.meta(device_id)
            known = parse_utc(meta.get("purged_before"))
            if floor is not None and (known is None or floor > known):
                meta["purged_before"] = _iso(floor)

    # -- read side

    def last_smart_end(self, device_id: str) -> datetime | None:
        """End of the most recent SMART session, or None."""
        ends = [
            end
            for s in self.device_sessions(device_id)
            if s["type"] == "SMART" and (end := parse_utc(s["end"]))
        ]
        return max(ends) if ends else None

    def sessions_attribute(self, device_id: str) -> list[dict[str, Any]]:
        """The last sessions (newest first), without the derived intervals."""
        recent = self.device_sessions(device_id)[-HISTORY_ATTR_SESSIONS:]
        result = [
            {k: v for k, v in s.items() if k != "piloted"} for s in reversed(recent)
        ]
        # Bound the serialized size (recorder limit); full detail stays in the Store.
        while result and (
            len(json.dumps(result, separators=(",", ":"), default=str))
            > HISTORY_ATTR_MAX_BYTES
        ):
            result.pop()
        return result

    def monthly_totals(
        self, device_id: str, now: datetime, outside_available: bool
    ) -> dict[str, float | None]:
        """Piloted kWh by local month of each interval start (charge month).

        A total is None when a session of that month has an unknown value, when
        the HC prorata is unavailable (outside totals) or when the month is not
        fully covered by complete collections (never 0 by default).
        """
        local_now = now.astimezone(LOCAL_TZ)
        current = (local_now.year, local_now.month)
        previous = (
            (current[0] - 1, 12) if current[1] == 1 else (current[0], current[1] - 1)
        )
        months = {"current_month": current, "previous_month": previous}
        sums = {m: [0.0, 0.0] for m in months.values()}
        bad_total: set[tuple[int, int]] = set()
        bad_outside: set[tuple[int, int]] = set()
        for session in self.device_sessions(device_id):
            start = parse_utc(session["start"])
            if start is None:
                continue
            local = start.astimezone(LOCAL_TZ)
            session_month = (local.year, local.month)
            if session.get("smart_kwh") is None:
                bad_total.add(session_month)
                bad_outside.add(session_month)
                continue
            for interval in session.get("piloted") or []:
                i_start = parse_utc(interval["start"])
                if i_start is None:
                    continue
                i_local = i_start.astimezone(LOCAL_TZ)
                month = (i_local.year, i_local.month)
                if month in sums:
                    sums[month][0] += interval["kwh"]
                    if interval.get("outside_kwh") is None:
                        bad_outside.add(month)
                    else:
                        sums[month][1] += interval["outside_kwh"]
            if session.get("smart_outside_hc_kwh") is None:
                bad_outside.add(session_month)
        result: dict[str, float | None] = {}
        for name, month in months.items():
            ok = self._month_covered(device_id, month, now) and month not in bad_total
            result[f"smart_kwh_{name}"] = round(sums[month][0], 3) if ok else None
            ok_out = ok and outside_available and month not in bad_outside
            result[f"smart_outside_hc_kwh_{name}"] = (
                round(sums[month][1], 3) if ok_out else None
            )
        return result
