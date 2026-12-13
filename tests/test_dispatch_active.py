"""Lot 1 : capteur binaire « Smart-charge en cours » et mémoire des fenêtres S3."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_french.api.intelligent import (
    OctopusPlannedDispatchesError,
)
from custom_components.octopus_french.binary_sensor import (
    OctopusIntelligentDispatchActiveBinarySensor,
)
from custom_components.octopus_french.const import DOMAIN
from custom_components.octopus_french.coordinator_intelligent import (
    OctopusIntelligentDataUpdateCoordinator,
)
from custom_components.octopus_french.octopus_french import (
    OctopusAuthError,
    OctopusConnectionError,
)
from custom_components.octopus_french.sensor import (
    OctopusIntelligentPlannedDispatchesSensor,
)

DEV = "00000000-0000-0000-0000-00000000d001"
DEV2 = "00000000-0000-0000-0000-00000000d002"
T0 = datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC)


def _win(start: str, end: str, kind: str = "SMART", kwh: str | None = "4.0") -> dict:
    return {"start": start, "end": end, "type": kind, "energyAddedKwh": kwh}


W_13_14 = _win("2026-12-12T13:00:00+00:00", "2026-12-12T14:00:00+00:00")


def _device(
    device_id: str = DEV, state: str = "SMART_CONTROL_CAPABLE", suspended=False
):
    return {
        "id": device_id,
        "name": "Véhicule test",
        "status": {"currentState": state, "isSuspended": suspended},
        "preferences": {"schedules": []},
    }


@pytest.fixture
def coordinator(hass: HomeAssistant) -> OctopusIntelligentDataUpdateCoordinator:
    """Coordinateur réel, client API simulé (aucun appel réseau)."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    api = MagicMock()
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry)
    client = MagicMock()
    client.get_devices = AsyncMock(return_value=[_device()])
    client.get_vehicle_charging_preferences = AsyncMock(return_value={})
    client.get_flex_planned_dispatches = AsyncMock(return_value=[W_13_14])
    coord.intelligent_client = client
    return coord


async def _refresh(coord: OctopusIntelligentDataUpdateCoordinator) -> None:
    await coord.async_refresh()


def _sensor(coord) -> OctopusIntelligentDispatchActiveBinarySensor:
    return OctopusIntelligentDispatchActiveBinarySensor(coord, DEV, "Véhicule test")


def _recompute(sensor: OctopusIntelligentDispatchActiveBinarySensor) -> bool | None:
    sensor._update_attrs()
    return sensor.is_on


async def test_window_edges(coordinator, freezer: FrozenDateTimeFactory) -> None:
    """
    protects=on exactement sur start <= now < end d'une fenêtre SMART (CA2)
    fails_when=on avant start, encore on à end, ou bornes décalées d'une seconde
    no_claim=fenêtre issue d'une fixture ; le comportement réel de Kraken n'est pas vérifié
    """
    freezer.move_to(T0)
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    freezer.move_to("2026-12-12T12:59:59+00:00")
    assert _recompute(sensor) is False
    freezer.move_to("2026-12-12T13:00:00+00:00")
    assert _recompute(sensor) is True
    assert sensor.extra_state_attributes["current_start"] == "2026-12-12T13:00:00+00:00"
    assert sensor.extra_state_attributes["current_end"] == "2026-12-12T14:00:00+00:00"
    freezer.move_to("2026-12-12T14:00:00+00:00")
    assert _recompute(sensor) is False
    assert sensor.extra_state_attributes["current_start"] is None


async def test_in_progress_status_alone_never_turns_on(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=SMART_CONTROL_IN_PROGRESS est un indice, pas un « on » (CA3)
    fails_when=le statut seul allume le capteur à 18h, ou il reste on après la fin de fenêtre
    no_claim=ne prouve pas ce que Kraken met dans ce statut hors fenêtre
    """
    window = _win("2026-12-12T23:00:00+00:00", "2026-12-13T00:00:00+00:00")
    coordinator.intelligent_client.get_devices.return_value = [
        _device(state="SMART_CONTROL_IN_PROGRESS")
    ]
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [window]
    freezer.move_to("2026-12-12T18:00:00+00:00")
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    assert _recompute(sensor) is False
    assert sensor.extra_state_attributes["smart_control_hint"] is True
    assert sensor.extra_state_attributes["next_start"] == "2026-12-12T23:00:00+00:00"
    freezer.move_to("2026-12-12T23:00:00+00:00")
    assert _recompute(sensor) is True
    freezer.move_to("2026-12-13T00:00:00+00:00")
    assert _recompute(sensor) is False


@pytest.mark.parametrize(
    ("state", "suspended"),
    [
        ("BOOSTING", False),
        ("SMART_CONTROL_OFF", False),
        ("SMART_CONTROL_NOT_AVAILABLE", False),
        ("LOST_CONNECTION", False),
        ("RETIRED", False),
        ("PENDING_RETIREMENT", False),
        ("SMART_CONTROL_IN_PROGRESS", True),
    ],
)
async def test_boost_suspension_and_blocking_states_win(
    coordinator, freezer: FrozenDateTimeFactory, state, suspended
) -> None:
    """
    protects=boost, suspension et états bloquants priment sur une fenêtre SMART en cours (CA4)
    fails_when=le capteur reste on pendant un boost ou une suspension
    no_claim=la liste des états bloquants vient de la spec, pas d'une observation
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(state=state, suspended=suspended)
    ]
    freezer.move_to("2026-12-12T13:30:00+00:00")
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    assert _recompute(sensor) is False
    assert sensor.extra_state_attributes["is_suspended"] is suspended


@pytest.mark.parametrize("kind", ["BOOST", "TEST", None])
async def test_non_smart_windows_do_not_count(
    coordinator, freezer: FrozenDateTimeFactory, kind
) -> None:
    """
    protects=seules les fenêtres SMART allument le capteur (CA5)
    fails_when=une fenêtre BOOST, TEST ou sans type allume le capteur
    no_claim=n'établit pas qu'un type absent de la réponse réelle ne peut pas être SMART
    """
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [
        _win("2026-12-12T13:00:00+00:00", "2026-12-12T14:00:00+00:00", kind)
    ]
    freezer.move_to("2026-12-12T13:30:00+00:00")
    await _refresh(coordinator)
    assert _recompute(_sensor(coordinator)) is False


async def test_window_missing_from_next_answer_turns_off(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=une fenêtre disparue d'une réponse exploitable éteint le capteur à cette mise à jour (CA6)
    fails_when=la fenêtre interrompue reste mémorisée jusqu'à son end
    no_claim=n'établit pas la fréquence réelle des interruptions
    """
    freezer.move_to("2026-12-12T13:10:00+00:00")
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    assert _recompute(sensor) is True
    freezer.move_to("2026-12-12T13:15:00+00:00")
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = []
    await _refresh(coordinator)
    assert _recompute(sensor) is False
    assert coordinator.data["dispatches"][DEV] == []


@pytest.mark.parametrize(
    "failure",
    [
        OctopusPlannedDispatchesError("errors"),
        OctopusConnectionError("net"),
        RuntimeError("quota"),
    ],
    ids=["unusable", "network", "runtime"],
)
async def test_failed_s3_keeps_windows_and_timestamp(
    coordinator, freezer: FrozenDateTimeFactory, failure
) -> None:
    """
    protects=une réponse S3 inexploitable ne touche ni fenêtres ni planned_fetched_at et ne fait pas échouer le cycle (CA7)
    fails_when=l'erreur vide la liste, rafraîchit l'horodatage ou met last_update_success à faux
    no_claim=réponses simulées ; les erreurs réelles de Kraken n'ont pas été observées
    """
    freezer.move_to(T0)
    await _refresh(coordinator)
    before = dict(coordinator.data["planned_fetched_at"])
    windows = list(coordinator.data["dispatches"][DEV])
    freezer.move_to(T0 + timedelta(minutes=5))
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = failure
    await _refresh(coordinator)
    assert coordinator.last_update_success is True
    assert coordinator.data["dispatches"][DEV] == windows == [W_13_14]
    assert coordinator.data["planned_fetched_at"] == before


async def test_auth_error_still_fails_the_cycle(coordinator) -> None:
    """
    protects=les erreurs d'authentification gardent leur traitement actuel (section 4.2)
    fails_when=l'erreur d'authentification S3 est avalée comme une simple réponse inexploitable
    no_claim=ne teste pas le flux de réauthentification de HA
    """
    await _refresh(coordinator)
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = (
        OctopusAuthError("expired")
    )
    await _refresh(coordinator)
    assert coordinator.last_update_success is False


async def test_s3_failure_is_isolated_per_device(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=l'échec S3 d'un appareil ne gèle pas les fenêtres d'un autre
    fails_when=une erreur sur le véhicule 2 empêche la mise à jour du véhicule 1
    no_claim=deux appareils simulés
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]
    freezer.move_to(T0)
    await _refresh(coordinator)
    new_window = _win("2026-12-12T15:00:00+00:00", "2026-12-12T16:00:00+00:00")

    async def fake(device_id: str):
        if device_id == DEV2:
            raise OctopusPlannedDispatchesError("errors")
        return [new_window]

    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = fake
    freezer.move_to(T0 + timedelta(minutes=5))
    await _refresh(coordinator)
    assert coordinator.last_update_success is True
    assert coordinator.data["dispatches"][DEV] == [new_window]
    assert coordinator.data["dispatches"][DEV2] == [W_13_14]
    assert (
        coordinator.data["planned_fetched_at"][DEV]
        > coordinator.data["planned_fetched_at"][DEV2]
    )


async def test_quota_pause_and_device_refresh_keep_windows(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=une pause quota et async_refresh_devices ne modifient ni fenêtres ni horodatage (CA7)
    fails_when=l'un des deux efface ou rafraîchit les fenêtres mémorisées
    no_claim=la pause quota est simulée par async_should_skip_cycle ; rateLimitInfo n'est pas appelé
    """
    freezer.move_to(T0)
    await _refresh(coordinator)
    snapshot = (
        list(coordinator.data["dispatches"][DEV]),
        dict(coordinator.data["planned_fetched_at"]),
    )
    freezer.move_to(T0 + timedelta(minutes=5))
    coordinator.api_client.async_should_skip_cycle.return_value = True
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = (
        AssertionError("ne doit pas être appelé pendant la pause")
    )
    await _refresh(coordinator)
    await coordinator.async_refresh_devices()
    assert (
        list(coordinator.data["dispatches"][DEV]),
        dict(coordinator.data["planned_fetched_at"]),
    ) == snapshot


async def test_availability_60_minute_limit(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=le capteur garde son état à 59 min et devient unavailable à 61 min, quels que soient les cycles intermédiaires (CA8)
    fails_when=la disponibilité suit last_update_success, ou ne dépend pas de l'âge de la dernière réponse exploitable
    no_claim=l'horloge est gelée ; aucun vrai cycle de 5 min n'est attendu
    """
    freezer.move_to("2026-12-12T13:00:00+00:00")
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    assert sensor.available is True
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = (
        OctopusPlannedDispatchesError("errors")
    )
    freezer.move_to("2026-12-12T13:59:00+00:00")
    await _refresh(coordinator)  # cycle réussi côté coordinateur, S3 en erreur
    assert sensor.available is True
    assert _recompute(sensor) is True
    freezer.move_to("2026-12-12T14:01:00+00:00")
    await _refresh(coordinator)
    assert coordinator.last_update_success is True
    assert sensor.available is False


async def test_unavailable_before_first_usable_answer(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=pas de réponse S3 exploitable depuis le démarrage donne unavailable, pas off
    fails_when=le capteur affiche off alors que rien n'est connu
    no_claim=ne couvre pas la reprise après redémarrage de HA en plein dispatch (cas 5)
    """
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = (
        OctopusPlannedDispatchesError("errors")
    )
    freezer.move_to(T0)
    await _refresh(coordinator)
    sensor = _sensor(coordinator)
    assert coordinator.data["planned_fetched_at"] == {}
    assert sensor.available is False


async def test_planned_sensor_exposes_type_and_energy(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=dispatches_json porte type et energy_added_kwh en plus des clés actuelles (CA1)
    fails_when=une clé existante disparaît ou type/energy_added_kwh manquent
    no_claim=n'établit pas le format réel de energyAddedKwh (string supposée, convertie en float)
    """
    import json

    freezer.move_to(T0)
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [
        W_13_14,
        _win("2026-12-12T16:00:00+00:00", "2026-12-12T17:00:00+00:00", "BOOST", None),
    ]
    await _refresh(coordinator)
    sensor = OctopusIntelligentPlannedDispatchesSensor(
        coordinator, DEV, "Véhicule test"
    )
    detail: list[dict[str, Any]] = json.loads(
        sensor.extra_state_attributes["dispatches_json"]
    )
    assert {"start", "end", "start_local", "end_local", "duration_minutes"} <= set(
        detail[0]
    )
    assert (detail[0]["type"], detail[0]["energy_added_kwh"]) == ("SMART", 4.0)
    assert (detail[1]["type"], detail[1]["energy_added_kwh"]) == ("BOOST", None)


async def test_platform_setup_creates_one_entity_per_device(coordinator) -> None:
    """
    protects=un capteur par appareil Intelligent, unique_id et translation_key de la spec (section 4.2)
    fails_when=l'entité n'est pas créée quand le coordinateur principal n'a pas de données, ou unique_id différent
    no_claim=setup simulé sans HA complet ; l'enregistrement dans le registre d'entités n'est pas testé
    """
    from types import SimpleNamespace

    from custom_components.octopus_french import binary_sensor as platform

    await _refresh(coordinator)
    main = MagicMock()
    main.data = None
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(
            coordinator=main, intelligent_coordinator=coordinator
        )
    )
    added: list = []
    await platform.async_setup_entry(MagicMock(), entry, lambda e: added.extend(e))
    assert [e.unique_id for e in added] == [f"octopus_french_{DEV}_dispatch_active"]
    assert added[0].translation_key == "dispatch_active"
    assert added[0].device_class == "running"
