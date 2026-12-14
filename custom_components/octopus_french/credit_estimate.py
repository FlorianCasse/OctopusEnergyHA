"""Estimated pot credit of the smart charges (lot 4, estimation mode).

A persistent cumul of the sessions seen by the integration, never an Octopus
figure: nothing here reads the ledger transactions or calls the API. The
default rule is flat (EUR per kWh); a tariff-based variant ("mode B") is kept
as an attribute. Sessions are deduplicated by (device id, start): a session is
counted once and an energy change is applied as a delta (the record is replaced).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    CREDIT_ESTIMATE_FLAT_EUR_PER_KWH,
    CREDIT_ESTIMATE_S1_WINDOW_HOURS,
    CREDIT_ESTIMATE_START_DATE,
    DOMAIN,
)
from .dispatch_store import (
    LOCAL_TZ,
    SOURCE_S1,
    SOURCE_S2,
    _iso,
    outside_hc_fraction,
    parse_utc,
    session_key,
    to_float,
)

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
HYPOTHESIS = (
    "Toutes les sessions vues sont comptées comme pilotées (type UNKNOWN inclus) "
    "tant que le type n'est pas identifié ; une session BOOST identifiée est exclue. "
    "Règle : tarif plat par kWh."
)


def credit_store_key(entry_id: str) -> str:
    """Return the Store key of a config entry's credit estimate."""
    return f"{DOMAIN}.credit_estimate.{entry_id}"


def month_key(moment: datetime) -> str:
    """Local (Europe/Paris) calendar month of an instant, as YYYY-MM."""
    local = moment.astimezone(LOCAL_TZ)
    return f"{local.year:04d}-{local.month:02d}"


def previous_month_key(key: str) -> str:
    """Month before a YYYY-MM key."""
    year, month = int(key[:4]), int(key[5:])
    return f"{year - 1:04d}-12" if month == 1 else f"{year:04d}-{month - 1:02d}"


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


class CreditEstimate:
    """Persistent estimate of the monthly pot credit."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        flat_rate: float = CREDIT_ESTIMATE_FLAT_EUR_PER_KWH,
    ) -> None:
        """Create the tracker; call async_load before use."""
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, credit_store_key(entry_id)
        )
        self.flat_rate = flat_rate
        self.data: dict[str, Any] = self._empty()
        # Not persisted: last values read from the integration (for attributes).
        self.rates: tuple[float, float] | None = None
        self.balance: float | None = None
        self.schedule_ok = False
        self._dirty = False

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {
            "since": None,
            "balance_start": None,
            "balance_start_late": False,
            "records": {},
            "archive": {},
            "tracking_started_at": None,
            "last_collect_ok_at": None,
            "gap_detected_at": None,
            "gap_month": None,
        }

    async def async_load(self) -> None:
        """Load the Store; an unreadable file starts empty (nothing is invented)."""
        loaded = await self._store.async_load()
        if isinstance(loaded, dict) and isinstance(loaded.get("records"), dict):
            data = self._empty()
            data.update({k: loaded[k] for k in data if k in loaded})
            if not isinstance(data["archive"], dict):
                data["archive"] = {}
            self.data = data

    async def async_save(self) -> None:
        """Persist the estimate when it changed."""
        if self._dirty:
            await self._store.async_save(self.data)
            self._dirty = False

    async def async_remove(self) -> None:
        """Delete the Store file."""
        await self._store.async_remove()

    # -- ingestion ---------------------------------------------------------------

    def note_collection(
        self, now: datetime, ok: bool, via_s1_only: bool = False
    ) -> None:
        """Record a collection; flag a possible gap after a long silence.

        A gap only matters when S1 (about 12 h of history) served the data: S2
        re-reads days back, so a long silence is covered by its overlap.
        """
        if not ok:
            return
        if self.data["tracking_started_at"] is None:
            self.data["tracking_started_at"] = _iso(now)
        # Without any earlier success, the reference is the start of the tracking.
        previous = self._reference()
        if (
            via_s1_only
            and previous is not None
            and now - previous > timedelta(hours=CREDIT_ESTIMATE_S1_WINDOW_HOURS)
        ):
            self.data["gap_detected_at"] = _iso(now)
            self.data["gap_month"] = month_key(now)
        self.data["last_collect_ok_at"] = _iso(now)
        self._dirty = True

    def _reference(self) -> datetime | None:
        """Last successful collection, else the start of the tracking."""
        return parse_utc(self.data["last_collect_ok_at"]) or parse_utc(
            self.data["tracking_started_at"]
        )

    def update(
        self,
        sessions: list[dict[str, Any]],
        now: datetime,
        schedule: dict[str, Any] | None,
        rates: tuple[float, float] | None,
        balance: float | None,
    ) -> None:
        """Fold the history sessions into the estimate (idempotent)."""
        self.rates = rates
        self.balance = balance
        self.schedule_ok = schedule is not None
        data = self.data
        if data["since"] is None:
            # Fixed lower bound: sessions already observed since 13/12 count even
            # when the integration is installed later; nothing before is caught up.
            data["since"] = CREDIT_ESTIMATE_START_DATE
            data["tracking_started_at"] = _iso(now)
            self._dirty = True
        if data["tracking_started_at"] is None:
            data["tracking_started_at"] = _iso(now)
            self._dirty = True
        if data["balance_start"] is None and balance is not None:
            data["balance_start"] = round(balance, 2)
            # Late = an earlier cycle had already collected (call update before
            # note_collection within a cycle).
            data["balance_start_late"] = data["last_collect_ok_at"] is not None
            self._dirty = True
        since = date.fromisoformat(data["since"])
        records = data["records"]
        for session in sessions:
            self._fold(session, since, schedule, records)
        present = {
            session_key(s["device_id"], start)
            for s in sessions
            if s.get("device_id") and (start := parse_utc(s.get("start"))) is not None
        }
        self._prune(month_key(now), present)

    def _fold(
        self,
        session: dict[str, Any],
        since: date,
        schedule: dict[str, Any] | None,
        records: dict[str, Any],
    ) -> None:
        start, end = parse_utc(session.get("start")), parse_utc(session.get("end"))
        device_id = session.get("device_id")
        if start is None or end is None or not device_id:
            return
        key = session_key(device_id, start)
        kwh = to_float(session.get("session_energy_kwh"))
        if kwh is not None and kwh < 0:
            kwh = None
        is_s2 = session.get("source") == SOURCE_S2
        boost = session.get("type") == "BOOST"
        # A S2 session is authoritative once it carries an energy or is a BOOST:
        # only then does it replace the S1 slots it contains. A S2 session without
        # energy never erases kWh already measured by S1.
        authoritative = is_s2 and (kwh is not None or boost)
        if authoritative:
            # Reconcile BEFORE the date filter: a BOOST starting before the
            # tracking must still remove the S1 slots it covers.
            for other_key, other in list(records.items()):
                if (
                    other_key != key
                    and other.get("source") == SOURCE_S1
                    and other.get("device_id") == device_id
                    and start <= parse_utc(other["start"])  # type: ignore[operator]
                    and parse_utc(other["end"]) <= end  # type: ignore[operator]
                ):
                    del records[other_key]
                    self._dirty = True
        if start.astimezone(LOCAL_TZ).date() < since and not boost:
            # Never catch up before the first observation. A BOOST is still kept
            # (never counted) so it keeps masking the S1 slots it covers.
            return
        existing = records.get(key)
        if not is_s2 and any(
            other.get("authoritative")
            and other.get("device_id") == device_id
            and other["start"] <= _iso(start)
            and _iso(end) <= other["end"]
            for other in records.values()
        ):
            return  # already described by an authoritative S2 session
        if kwh is None:
            if existing is None:
                if not boost:
                    return  # no usable energy yet: nothing counted, nothing invented
                kwh = 0.0
            elif not boost:
                return  # keep what is already counted until a usable energy arrives
            else:
                kwh = existing["kwh"]
        # No schedule now: no HP/HC split (a stale one is never reused).
        fraction = (
            outside_hc_fraction(start, end, schedule) if schedule is not None else None
        )
        record = {
            "device_id": device_id,
            "start": _iso(start),
            "end": _iso(end),
            "source": session.get("source"),
            "type": session.get("type"),
            "month": month_key(start),
            "kwh": kwh,
            "hp_fraction": fraction,
            "counted": not boost,
            "authoritative": authoritative,
        }
        if record != existing:
            records[key] = record
            self._dirty = True

    def _prune(self, current: str, present: set[str]) -> None:
        """Archive records older than the previous month once they left the history.

        A session still in the history stays correctable (a late BOOST type or
        an energy change is applied); the archive only adds up kWh and counts.
        """
        keep = {current, previous_month_key(current)}
        records = self.data["records"]
        for key, record in list(records.items()):
            if record["month"] in keep or key in present:
                continue
            if record["counted"]:
                entry = self.data["archive"].setdefault(
                    record["month"], {"kwh": 0.0, "nb_sessions": 0}
                )
                entry["kwh"] += record["kwh"]
                entry["nb_sessions"] += 1
            del records[key]
            self._dirty = True

    # -- read side ---------------------------------------------------------------

    def _summary(self, month: str) -> dict[str, Any]:
        """kWh, HP/HC split and session count of a month (counted sessions)."""
        counted = [
            r
            for r in self.data["records"].values()
            if r["month"] == month and r["counted"]
        ]
        if not counted and month in self.data["archive"]:
            archived = self.data["archive"][month]
            return {
                "kwh": archived["kwh"],
                "kwh_hp": None,
                "kwh_hc": None,
                "nb_sessions": archived["nb_sessions"],
            }
        kwh = sum(r["kwh"] for r in counted)
        # No schedule: no split, even for an empty month (all([]) is True).
        split_known = self.schedule_ok and all(
            r["hp_fraction"] is not None for r in counted
        )
        kwh_hp = (
            sum(r["kwh"] * r["hp_fraction"] for r in counted) if split_known else None
        )
        return {
            "kwh": kwh,
            "kwh_hp": kwh_hp,
            "kwh_hc": kwh - kwh_hp if kwh_hp is not None else None,
            "nb_sessions": len(counted),
        }

    def daily_credit(self, month: str) -> dict[str, float]:
        """Flat credit (EUR) of a month per local (Europe/Paris) day of session start.

        Derived from the already deduplicated records (no API call); only counted
        sessions of `month`. A session spanning midnight counts on its start day.
        """
        days: dict[str, float] = {}
        for record in self.data["records"].values():
            if record["month"] != month or not record["counted"]:
                continue
            start = parse_utc(record["start"])
            if start is None:
                continue
            day = start.astimezone(LOCAL_TZ).date().isoformat()
            days[day] = days.get(day, 0.0) + record["kwh"] * self.flat_rate
        return {day: round(value, 4) for day, value in sorted(days.items())}

    def _mode_b(self, summary: dict[str, Any]) -> float | None:
        if self.rates is None or summary["kwh_hp"] is None:
            return None
        hp_rate, hc_rate = self.rates
        return summary["kwh_hp"] * (hp_rate - self.flat_rate) + summary["kwh_hc"] * (
            hc_rate - self.flat_rate
        )

    def native_value(self, now: datetime) -> float | None:
        """Flat estimate of the current local month (None before the cumul starts)."""
        if self.data["since"] is None:
            return None
        return round(self._summary(month_key(now))["kwh"] * self.flat_rate, 2)

    def gap_possible(self, now: datetime) -> bool:
        """A gap was detected this month, or the last collection is too old."""
        if self.data["gap_month"] == month_key(now):
            return True
        last = self._reference()
        return last is not None and now - last > timedelta(
            hours=CREDIT_ESTIMATE_S1_WINDOW_HOURS
        )

    def attributes(self, now: datetime) -> dict[str, Any]:
        """Identifier-free attributes (no session key, no device id)."""
        data = self.data
        current = month_key(now)
        summary = self._summary(current)
        previous = previous_month_key(current)
        prev = self._summary(previous)
        has_prev = prev["nb_sessions"] > 0
        records = data["records"].values()
        total_kwh = sum(a["kwh"] for a in data["archive"].values()) + sum(
            r["kwh"] for r in records if r["counted"]
        )
        total_flat = total_kwh * self.flat_rate if data["since"] else None
        variation = (
            round(self.balance - data["balance_start"], 2)
            if self.balance is not None and data["balance_start"] is not None
            else None
        )
        return {
            "hypothese": HYPOTHESIS,
            "regle_eur_par_kwh": self.flat_rate,
            "mois": current,
            "nb_sessions": summary["nb_sessions"],
            "kwh": _round(summary["kwh"], 3),
            "kwh_hp": _round(summary["kwh_hp"], 3),
            "kwh_hc": _round(summary["kwh_hc"], 3),
            "variante_mode_b_eur": _round(self._mode_b(summary)),
            "tarif_hp_eur_kwh": self.rates[0] if self.rates else None,
            "tarif_hc_eur_kwh": self.rates[1] if self.rates else None,
            "sessions_type_inconnu": sum(
                1
                for r in records
                if r["month"] == current and r["counted"] and r["type"] == "UNKNOWN"
            ),
            "sessions_boost_exclues": sum(
                1 for r in records if r["month"] == current and not r["counted"]
            ),
            "mois_precedent": (
                {
                    "mois": previous,
                    "credit_eur": round(prev["kwh"] * self.flat_rate, 2),
                    "variante_mode_b_eur": _round(self._mode_b(prev)),
                    "kwh": _round(prev["kwh"], 3),
                    "nb_sessions": prev["nb_sessions"],
                }
                if has_prev
                else None
            ),
            "credit_par_jour": self.daily_credit(current),
            "cumul_depuis": data["since"],
            "credit_estime_cumul_depuis_debut_eur": _round(total_flat),
            "solde_cagnotte_debut_cumul": data["balance_start"],
            "solde_cagnotte_debut_cumul_tardif": data["balance_start_late"],
            "solde_cagnotte_actuel": _round(self.balance),
            "variation_reelle_eur": variation,
            "collecte_possible_trou": self.gap_possible(now),
            "derniere_collecte_reussie": data["last_collect_ok_at"],
            "trou_detecte_le": data["gap_detected_at"],
        }
