"""Tableau journalier HP/HC du mois et sonde de granularité (lecture seule)."""

from __future__ import annotations

import logging
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.util import dt as dt_util

from custom_components.octopus_french.octopus_french import OctopusFrenchApiClient
from custom_components.octopus_french.utils import (
    month_daily_hphc,
    summarize_measurement_granularity,
)


@pytest.fixture(autouse=True)
def _paris_timezone() -> None:
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/Paris"))
    yield
    dt_util.set_default_time_zone(previous)


def _reading(start_at: str, hp: str | None, hc: str | None) -> dict:
    stats = []
    if hp is not None:
        stats.append({"label": "HEURES_PLEINES", "value": hp})
    if hc is not None:
        stats.append({"label": "HEURES_CREUSES", "value": hc})
    return {"startAt": start_at, "value": "1", "metaData": {"statistics": stats}}


def test_month_table_keeps_current_local_month_only() -> None:
    readings = [
        # 30/11 minuit Paris = 29/11 23:00Z : mois précédent, exclu.
        _reading("2026-11-29T23:00:00+00:00", "9.0", "3.0"),
        # 1er décembre minuit Paris.
        _reading("2026-11-30T23:00:00+00:00", "5.5", "2.25"),
        _reading("2026-12-01T23:00:00+00:00", "6.0", "1.0"),
    ]
    table = month_daily_hphc(readings, date(2026, 12, 13))
    assert table == [
        {"date": "2026-12-01", "hp_kwh": 5.5, "hc_kwh": 2.25},
        {"date": "2026-12-02", "hp_kwh": 6.0, "hc_kwh": 1.0},
    ]


def test_missing_register_is_none_not_zero() -> None:
    table = month_daily_hphc(
        [_reading("2026-12-02T23:00:00+00:00", "4.0", None)], date(2026, 12, 13)
    )
    assert table == [{"date": "2026-12-03", "hp_kwh": 4.0, "hc_kwh": None}]


def test_empty_readings() -> None:
    assert month_daily_hphc([], date(2026, 12, 13)) == []


@pytest.mark.parametrize(
    ("starts", "expected"),
    [
        (
            [
                "2026-12-13T00:00:00+01:00",
                "2026-12-13T00:30:00+01:00",
                "2026-12-13T01:00:00+01:00",
            ],
            {"available": True, "step_minutes": 30, "reason": "ok"},
        ),
        (
            ["2026-12-13T00:00:00+01:00", "2026-12-13T01:00:00+01:00"],
            {"available": True, "step_minutes": 60, "reason": "ok"},
        ),
        (
            ["2026-12-13T00:00:00+01:00"],
            {"available": False, "step_minutes": None, "reason": "empty"},
        ),
        ([], {"available": False, "step_minutes": None, "reason": "empty"}),
    ],
)
def test_summarize_granularity(starts: list[str], expected: dict) -> None:
    assert summarize_measurement_granularity(starts) == expected


def _client(result: dict) -> OctopusFrenchApiClient:
    client = OctopusFrenchApiClient.__new__(OctopusFrenchApiClient)
    client.execute_with_auth = AsyncMock(return_value=result)
    return client


async def test_probe_returns_only_availability_and_never_logs(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    nodes = [
        {"node": {"startAt": f"2026-12-13T0{h}:{m}:00+01:00", "value": "SECRET-VALUE"}}
        for h in range(3)
        for m in ("00", "30")
    ]
    client = _client({"data": {"property": {"measurements": {"edges": nodes}}}})
    out = await client.probe_measurement_granularity(
        "PROP-ID",
        "PRM-ID",
        "2026-12-13T00:00:00+01:00",
        "2026-12-14T00:00:00+01:00",
        "HALF_HOUR_INTERVAL",
    )
    assert out == {"available": True, "step_minutes": 30, "reason": "ok"}
    # Une seule requête, sans journalisation des erreurs brutes.
    client.execute_with_auth.assert_awaited_once()
    assert client.execute_with_auth.await_args.kwargs["log_errors"] is False
    assert "SECRET-VALUE" not in caplog.text
    assert "PRM-ID" not in caplog.text


async def test_probe_rejected_frequency() -> None:
    client = _client({"errors": [{"message": "Value 'X' does not exist in enum"}]})
    out = await client.probe_measurement_granularity(
        "p", "m", "a", "b", "HALF_HOUR_INTERVAL"
    )
    assert out == {"available": False, "step_minutes": None, "reason": "rejected"}


def test_latest_reading_exposes_daily_table() -> None:
    from homeassistant.components.sensor import SensorEntityDescription

    from custom_components.octopus_french.sensors.electricity import (
        OctopusLatestReadingSensor,
    )

    coordinator = MagicMock()
    coordinator.data = {
        "electricity_by_prm": {
            "P": {
                "readings": [
                    _reading(
                        f"{dt_util.now().strftime('%Y-%m')}-01T00:00:00+01:00",
                        "3.0",
                        "1.5",
                    )
                ]
            }
        },
        "agreements": [],
    }
    sensor = OctopusLatestReadingSensor.__new__(OctopusLatestReadingSensor)
    sensor.coordinator = coordinator
    sensor._prm_id = "P"
    sensor._sensor_config = SensorEntityDescription(key="latest_reading")
    attrs = sensor._compute_attributes()
    assert attrs["daily_hp_hc_month"][0]["hp_kwh"] == 3.0
    assert attrs["daily_hp_hc_month"][0]["hc_kwh"] == 1.5
