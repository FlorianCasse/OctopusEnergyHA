"""Tests des capteurs dérivés : part des heures creuses et coût total mensuel."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from homeassistant.const import EntityCategory

from custom_components.octopus_french import sensor as sensor_platform
from custom_components.octopus_french.sensors.descriptions import (
    DERIVED_MONTHLY_TOTAL_COST_SENSOR,
    DERIVED_OFF_PEAK_RATIO_SENSOR,
)
from custom_components.octopus_french.sensors.electricity import (
    OctopusDerivedMonthlySensor,
)

PRM = "PRM1"


def _stat(label: str, kwh: float, cents: float) -> dict[str, Any]:
    return {"label": label, "value": kwh, "costInclTax": {"estimatedAmount": cents}}


def _reading(day: str, *stats: dict[str, Any]) -> dict[str, Any]:
    return {"startAt": f"{day}T12:00:00+01:00", "metaData": {"statistics": list(stats)}}


def _data(readings: list[dict[str, Any]], monthly_ttc: float | None = 10.0) -> dict:
    subscription = {"monthly_ttc_eur": monthly_ttc} if monthly_ttc is not None else {}
    return {
        "supply_points": {"electricity": [{"prm": PRM}]},
        "electricity_by_prm": {PRM: {"readings": readings, "index": None}},
        "agreements": [
            {
                "prm": PRM,
                "is_active": True,
                "tariffs": {"subscription": subscription, "consumption": {}},
            }
        ],
    }


def _sensor(data: dict, description: Any) -> OctopusDerivedMonthlySensor:
    coordinator = MagicMock()
    coordinator.data = data
    return OctopusDerivedMonthlySensor(coordinator, PRM, description)


HPHC_READINGS = [
    # mois précédent : ignoré
    _reading("2026-11-30", _stat("HEURES_PLEINES", 50.0, 1000)),
    _reading(
        "2026-12-01",
        _stat("HEURES_PLEINES", 6.0, 120),
        _stat("HEURES_CREUSES", 4.0, 60),
        _stat("ABONNEMENT", 0.0, 33),
    ),
    _reading(
        "2026-12-02",
        _stat("HEURES_PLEINES", 4.0, 80),
        _stat("HEURES_CREUSES", 6.0, 90),
    ),
]


def test_off_peak_ratio_hphc() -> None:
    """Ratio HC en % du mois affiché, mois précédent exclu."""
    sensor = _sensor(_data(HPHC_READINGS), DERIVED_OFF_PEAK_RATIO_SENSOR)

    assert sensor.native_value == 50.0
    assert sensor.extra_state_attributes == {
        "current_month": "2026-12",
        "peak_kwh": 10.0,
        "off_peak_kwh": 10.0,
        "peak_ratio": 50.0,
    }
    assert sensor.last_reset is None


def test_off_peak_ratio_unequal_split() -> None:
    """30 kWh HC sur 40 kWh = 75 %."""
    readings = [
        _reading(
            "2026-12-02",
            _stat("HEURES_PLEINES", 10.0, 0),
            _stat("HEURES_CREUSES", 30.0, 0),
        )
    ]
    sensor = _sensor(_data(readings), DERIVED_OFF_PEAK_RATIO_SENSOR)

    assert sensor.native_value == 75.0
    assert sensor.extra_state_attributes["peak_ratio"] == 25.0


def test_off_peak_ratio_two_seasons_sums_both_seasons() -> None:
    """Deux saisons : été + hiver additionnés côté HP et côté HC."""
    readings = [
        _reading(
            "2026-12-02",
            _stat("HEURES_PLEINES_HIVER", 3.0, 0),
            _stat("HEURES_CREUSES_HIVER", 9.0, 0),
            _stat("HEURES_PLEINES_ETE", 1.0, 0),
            _stat("HEURES_CREUSES_ETE", 3.0, 0),
        )
    ]
    sensor = _sensor(_data(readings), DERIVED_OFF_PEAK_RATIO_SENSOR)

    assert sensor.native_value == 75.0


def test_off_peak_ratio_unknown_without_consumption() -> None:
    """Aucune conso du mois : pas de division par zéro, état inconnu."""
    sensor = _sensor(_data([]), DERIVED_OFF_PEAK_RATIO_SENSOR)

    assert sensor.native_value is None
    assert sensor.extra_state_attributes["peak_ratio"] is None


def test_monthly_total_cost_adds_subscription() -> None:
    """Coût total = conso HP + HC du mois (centimes → €) + abonnement mensuel."""
    sensor = _sensor(
        _data(HPHC_READINGS, monthly_ttc=10.0), DERIVED_MONTHLY_TOTAL_COST_SENSOR
    )

    # (120 + 60 + 80 + 90) / 100 = 3.50 € de conso + 10 € d'abonnement
    assert sensor.native_value == 13.5
    assert sensor.extra_state_attributes == {
        "current_month": "2026-12",
        "consumption_cost": 3.5,
        "subscription_cost": 10.0,
    }
    assert sensor.last_reset is not None
    assert sensor.last_reset.strftime("%Y-%m-%d") == "2026-12-01"


def test_monthly_total_cost_base_contract() -> None:
    """Le coût total fonctionne aussi pour un contrat BASE."""
    readings = [_reading("2026-12-02", _stat("BASE", 20.0, 400))]
    sensor = _sensor(
        _data(readings, monthly_ttc=9.0), DERIVED_MONTHLY_TOTAL_COST_SENSOR
    )

    assert sensor.native_value == 13.0


def test_monthly_total_cost_without_readings_is_subscription_only() -> None:
    """Sans relevé, le total se réduit à l'abonnement."""
    sensor = _sensor(_data([], monthly_ttc=7.5), DERIVED_MONTHLY_TOTAL_COST_SENSOR)

    assert sensor.native_value == 7.5


@pytest.mark.parametrize(
    "description", [DERIVED_OFF_PEAK_RATIO_SENSOR, DERIVED_MONTHLY_TOTAL_COST_SENSOR]
)
def test_derived_sensors_are_diagnostic_and_disabled_by_default(
    description: Any,
) -> None:
    """Catégorie diagnostic et désactivés par défaut."""
    sensor = _sensor(_data([]), description)

    assert sensor.entity_category is EntityCategory.DIAGNOSTIC
    assert sensor.entity_registry_enabled_default is False
    assert sensor.translation_key == description.key


async def _setup(index_tariff: str | None, classes: list[str]) -> set[str]:
    data = {
        "supply_points": {
            "electricity": [
                {
                    "prm": PRM,
                    "id": "mp",
                    "meterKind": "LINKY",
                    "provider_temporal_classes": [{"code": c} for c in classes],
                }
            ],
            "gas": [],
        },
        "electricity_by_prm": {
            PRM: {
                "readings": [],
                "index": {"tariff_type": index_tariff} if index_tariff else None,
            }
        },
        "agreements": [],
        "ledgers": {},
        "gas": [],
        "payment_requests": {},
    }
    coordinator = MagicMock()
    coordinator.data = data
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(
            coordinator=coordinator,
            account_number="A-1",
            intelligent_coordinator=None,
            fan_club_coordinator=None,
        )
    )
    added: list = []
    await sensor_platform.async_setup_entry(MagicMock(), entry, added.extend)
    return {e.unique_id.removeprefix(f"octopus_french_{PRM}_") for e in added}


async def test_ratio_created_for_hphc_and_tempo_but_not_base() -> None:
    """Part HC : HP/HC, deux saisons et Tempo ; jamais pour BASE."""
    hphc = await _setup("HPHC", ["HP", "HC"])
    two_season = await _setup("HPHC_2_SAISONS", ["HPB", "HCB", "HPH", "HCH"])
    tempo = await _setup(None, ["HPP", "HCP"])
    base = await _setup("BASE", ["BASE"])

    for keys in (hphc, two_season, tempo):
        assert "off_peak_ratio" in keys
        assert "monthly_total_cost" in keys
    assert "off_peak_ratio" not in base
    assert "monthly_total_cost" in base
