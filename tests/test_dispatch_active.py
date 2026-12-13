"""Lot 1 : capteur binaire « Smart-charge en cours » et mémoire des fenêtres S3."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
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


def _published(sensor: OctopusIntelligentDispatchActiveBinarySensor) -> str:
    """État tel que HA le publie : unavailable prime sur on/off."""
    sensor._update_attrs()
    if not sensor.available:
        return "unavailable"
    return "on" if sensor.is_on else "off"


async def _refresh_at(coord, freezer: FrozenDateTimeFactory, when: str) -> None:
    """Nouvelle réponse S3 exploitable à l'instant donné (cycle réel)."""
    freezer.move_to(when)
    await coord.async_refresh()


async def test_window_edges(coordinator, freezer: FrozenDateTimeFactory) -> None:
    """
    protects=on exactement sur start <= now < end d'une fenêtre SMART, avec disponibilité (CA2)
    fails_when=on avant start, encore on à end, bornes décalées d'une seconde, ou état publié unavailable
    no_claim=fenêtre issue d'une fixture ; le comportement réel de Kraken n'est pas vérifié
    """
    await _refresh_at(coordinator, freezer, "2026-12-12T12:58:00+00:00")
    sensor = _sensor(coordinator)
    await _refresh_at(coordinator, freezer, "2026-12-12T12:59:00+00:00")
    freezer.move_to("2026-12-12T12:59:59+00:00")
    assert _published(sensor) == "off"
    await _refresh_at(coordinator, freezer, "2026-12-12T13:00:00+00:00")
    assert _published(sensor) == "on"
    assert sensor.extra_state_attributes["current_start"] == "2026-12-12T13:00:00+00:00"
    assert sensor.extra_state_attributes["current_end"] == "2026-12-12T14:00:00+00:00"
    await _refresh_at(coordinator, freezer, "2026-12-12T13:55:00+00:00")
    assert _published(sensor) == "on"
    freezer.move_to("2026-12-12T14:00:00+00:00")
    assert _published(sensor) == "off"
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
    await _refresh_at(coordinator, freezer, "2026-12-12T18:00:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "off"
    assert sensor.extra_state_attributes["smart_control_hint"] is True
    assert sensor.extra_state_attributes["next_start"] == "2026-12-12T23:00:00+00:00"
    await _refresh_at(coordinator, freezer, "2026-12-12T22:55:00+00:00")
    freezer.move_to("2026-12-12T23:00:00+00:00")
    assert _published(sensor) == "on"
    await _refresh_at(coordinator, freezer, "2026-12-12T23:55:00+00:00")
    freezer.move_to("2026-12-13T00:00:00+00:00")
    assert _published(sensor) == "off"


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
    protects=le capteur garde son état à 59 min et devient unavailable à 61 min sans nouvelle réponse S3, même quand le cycle échoue vraiment (CA8)
    fails_when=la disponibilité dépend de last_update_success, ou ignore l'âge de la dernière réponse exploitable
    no_claim=l'horloge est gelée ; l'évaluation est celle du rappel minute (_update_attrs)
    """
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [
        _win("2026-12-12T13:00:00+00:00", "2026-12-12T15:00:00+00:00")
    ]
    await _refresh_at(coordinator, freezer, "2026-12-12T13:00:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "on"
    # Cycle réellement en échec : last_update_success devient faux.
    coordinator.intelligent_client.get_devices.side_effect = OctopusConnectionError(
        "net"
    )
    await _refresh_at(coordinator, freezer, "2026-12-12T13:30:00+00:00")
    assert coordinator.last_update_success is False
    freezer.move_to("2026-12-12T13:59:00+00:00")
    assert _published(sensor) == "on"
    freezer.move_to("2026-12-12T14:01:00+00:00")
    assert coordinator.last_update_success is False
    assert _published(sensor) == "unavailable"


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


# --- Erreur de lecture des appareils (bloquant 1) --------------------------------


async def test_devices_read_error_keeps_boost_status_in_cycle(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=une erreur de lecture des appareils pendant un cycle conserve statut, fenêtres et horodatage
    fails_when=la liste vide d'erreur efface BOOSTING et rallume le capteur dans une fenêtre SMART
    no_claim=l'erreur est simulée par OctopusDevicesError ; la forme réelle de l'erreur Kraken n'est pas vue
    """
    from custom_components.octopus_french.api.intelligent import OctopusDevicesError

    coordinator.intelligent_client.get_devices.return_value = [
        _device(state="BOOSTING")
    ]
    await _refresh_at(coordinator, freezer, "2026-12-12T13:10:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "off"
    before = dict(coordinator.data["planned_fetched_at"])
    coordinator.intelligent_client.get_devices.side_effect = OctopusDevicesError("e")
    await _refresh_at(coordinator, freezer, "2026-12-12T13:15:00+00:00")
    assert coordinator.data["devices"][0]["status"]["currentState"] == "BOOSTING"
    assert coordinator.data["dispatches"][DEV] == [W_13_14]
    assert coordinator.data["planned_fetched_at"] == before
    assert _published(sensor) == "off"


async def test_devices_read_error_keeps_boost_status_in_device_refresh(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=async_refresh_devices ne remplace pas les appareils sur erreur de lecture
    fails_when=l'interrupteur déclenche un rafraîchissement en erreur et le capteur repasse on pendant un boost
    no_claim=même simulation d'erreur que le cycle complet
    """
    from custom_components.octopus_french.api.intelligent import OctopusDevicesError

    coordinator.intelligent_client.get_devices.return_value = [
        _device(state="BOOSTING")
    ]
    await _refresh_at(coordinator, freezer, "2026-12-12T13:10:00+00:00")
    sensor = _sensor(coordinator)
    coordinator.intelligent_client.get_devices.side_effect = OctopusDevicesError("e")
    await coordinator.async_refresh_devices()
    assert coordinator.data["devices"][0]["status"]["currentState"] == "BOOSTING"
    assert _published(sensor) == "off"


@pytest.mark.parametrize(
    "response",
    [
        {"errors": [{"message": "x"}]},
        {"errors": [{"message": "x"}], "data": {"devices": []}},
        {"data": None},
        {"data": {"devices": None}},
        None,
    ],
)
async def test_get_devices_error_response_raises(response) -> None:
    """
    protects=get_devices distingue une réponse en erreur d'une liste vide valide
    fails_when=une réponse en erreur rend [] comme « aucun appareil »
    no_claim=aucun appel réseau réel
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusDevicesError,
        OctopusIntelligentApiClient,
    )

    api = MagicMock()
    api.execute_with_auth = AsyncMock(return_value=response)
    with pytest.raises(OctopusDevicesError):
        await OctopusIntelligentApiClient(api).get_devices("A-TEST")
    api.execute_with_auth.return_value = {"data": {"devices": []}}
    assert await OctopusIntelligentApiClient(api).get_devices("A-TEST") == []


async def test_devices_error_on_first_refresh_keeps_previous_behaviour(
    coordinator,
) -> None:
    """
    protects=au premier rafraîchissement une réponse en erreur reste « aucun appareil » (comportement antérieur, comptes sans Intelligent)
    fails_when=le premier cycle échoue sur un compte sans appareil
    no_claim=ne dit pas si Kraken répond en erreur pour un compte sans Intelligent
    """
    from custom_components.octopus_french.api.intelligent import OctopusDevicesError

    coordinator.intelligent_client.get_devices.side_effect = OctopusDevicesError("e")
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.data["devices"] == []


# --- Réponse S3 illisible, vrai execute_with_auth (bloquant 2) -------------------


class _Resp:
    status = 200
    headers: ClassVar[dict[str, str]] = {}

    def __init__(self, body: Any) -> None:
        self._body = body

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return ""

    async def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.mark.parametrize(
    "bad_body",
    [
        None,
        ["not", "an", "object"],
        json.JSONDecodeError("trunc", "{", 1),
        {"errors": [None]},
        {"errors": None},
        {"errors": "boom"},
        {"errors": [{"extensions": "x", "message": 7}]},
    ],
    ids=[
        "json-null",
        "json-list",
        "truncated-json",
        "errors-null-item",
        "errors-null",
        "errors-string",
        "errors-odd-item",
    ],
)
async def test_unreadable_s3_response_is_isolated_per_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, bad_body
) -> None:
    """
    protects=une réponse S3 illisible d'un appareil n'empêche pas la mise à jour de l'autre (section 4.2)
    fails_when=TypeError ou JSONDecodeError sort de la frontière S3 et fait échouer le cycle de tous les appareils
    no_claim=transport HTTP simulé (session.post) ; le vrai execute_with_auth est utilisé
    """
    from custom_components.octopus_french.octopus_french import OctopusFrenchApiClient

    good = _win("2026-12-12T15:00:00+00:00", "2026-12-12T16:00:00+00:00")

    def post(url, json=None, **_kw):
        query, variables = json["query"], json["variables"]
        if "query devices" in query:
            return _Resp({"data": {"devices": [_device(DEV), _device(DEV2)]}})
        if "vehicleChargingPreferences" in query:
            return _Resp({"data": {"vehicleChargingPreferences": {}}})
        if variables["deviceId"] == DEV2:
            return _Resp(bad_body)
        return _Resp({"data": {"flexPlannedDispatches": [good]}})

    session = MagicMock()
    session.post = MagicMock(side_effect=post)
    api = OctopusFrenchApiClient("user@example.fr", "pw", session)
    api.token_manager = MagicMock(is_valid=True, token="t")
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry)
    freezer.move_to(T0)
    await coord.async_refresh()
    assert coord.last_update_success is True
    assert coord.data["dispatches"][DEV] == [good]
    assert coord.data["dispatches"][DEV2] == []
    assert DEV2 not in coord.data["planned_fetched_at"]


# --- Revue tour 2, point 1 : éléments nuls dans la liste S3 ----------------------


async def test_null_window_in_s3_list_is_dropped(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=[null, fenêtre SMART en cours] reste exploitable : binaire on et capteur planifié à 1 fenêtre
    fails_when=le None mémorisé fait lever .get() dans le capteur binaire ou le capteur planifié
    no_claim=la nullabilité des éléments vient du schéma public, pas d'une réponse observée
    """
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [
        None,
        W_13_14,
    ]
    await _refresh_at(coordinator, freezer, "2026-12-12T13:30:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "on"
    planned = OctopusIntelligentPlannedDispatchesSensor(coordinator, DEV, "V")
    assert planned.extra_state_attributes["count"] == 1


async def test_null_window_filtered_by_real_s3_client() -> None:
    """
    protects=get_flex_planned_dispatches filtre les éléments nuls avant mémorisation
    fails_when=la liste rendue contient None
    no_claim=aucun appel réseau réel
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusIntelligentApiClient,
    )

    api = MagicMock()
    api.execute_with_auth = AsyncMock(
        return_value={"data": {"flexPlannedDispatches": [None, W_13_14, "x"]}}
    )
    result = await OctopusIntelligentApiClient(api).get_flex_planned_dispatches("d")
    assert result == [W_13_14]


# --- Revue tour 2, point 2 : panne des seules préférences ------------------------


async def test_preferences_outage_still_publishes_status_and_windows(
    coordinator, freezer: FrozenDateTimeFactory
) -> None:
    """
    protects=une panne des seules préférences conserve les précédentes et publie statuts et fenêtres reçus (CA4, CA6)
    fails_when=le cycle échoue et le capteur reste on malgré BOOSTING ou une fenêtre retirée
    no_claim=panne simulée par OctopusConnectionError ; autres requêtes supposées saines
    """
    coordinator.intelligent_client.get_vehicle_charging_preferences.return_value = {
        "weekdayTargetSoc": 80
    }
    await _refresh_at(coordinator, freezer, "2026-12-12T13:00:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "on"
    coordinator.intelligent_client.get_devices.return_value = [
        _device(state="BOOSTING")
    ]
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = []
    coordinator.intelligent_client.get_vehicle_charging_preferences.side_effect = (
        OctopusConnectionError("prefs down")
    )
    await _refresh_at(coordinator, freezer, "2026-12-12T13:05:00+00:00")
    assert coordinator.last_update_success is True
    assert coordinator.data["preferences"] == {"weekdayTargetSoc": 80}
    assert coordinator.data["dispatches"][DEV] == []
    assert _published(sensor) == "off"


# --- Revue tour 2, point 3 : liste d'appareils partielle -------------------------


async def test_partial_devices_list_with_errors_is_usable(
    hass: HomeAssistant,
) -> None:
    """
    protects=data.devices avec un véhicule valide reste exploitable malgré une clé errors (erreur sur ses préférences)
    fails_when=la liste partielle est rejetée, remplacée par [] au premier cycle et Intelligent désactivé jusqu'au rechargement
    no_claim=réponse partielle simulée ; la forme réelle des erreurs partielles de Kraken n'est pas vue
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusDevicesError,
        OctopusIntelligentApiClient,
    )

    api = MagicMock()
    api.execute_with_auth = AsyncMock(
        return_value={
            "errors": [{"message": "preferences failed"}],
            "data": {"devices": [_device(DEV), None]},
        }
    )
    client = OctopusIntelligentApiClient(api)
    assert [d["id"] for d in await client.get_devices("A")] == [DEV]
    api.execute_with_auth.return_value = {
        "errors": [{"message": "x"}],
        "data": {"devices": [None]},
    }
    with pytest.raises(OctopusDevicesError):
        await client.get_devices("A")


async def test_partial_devices_list_survives_first_cycle(coordinator) -> None:
    """
    protects=au premier cycle, la liste partielle fournit les appareils au coordinateur
    fails_when=data["devices"] est vide alors que le véhicule est présent
    no_claim=client API simulé au niveau get_devices
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusIntelligentApiClient,
    )

    api = MagicMock()
    api.execute_with_auth = AsyncMock(
        return_value={
            "errors": [{"message": "preferences failed"}],
            "data": {"devices": [_device(DEV)]},
        }
    )
    coordinator.intelligent_client.get_devices = OctopusIntelligentApiClient(
        api
    ).get_devices
    await coordinator.async_refresh()
    assert [d["id"] for d in coordinator.data["devices"]] == [DEV]


# --- Revue tour 2, point 4 : appareil absent de la liste -------------------------


@pytest.mark.parametrize("remaining", [[], [_device(DEV2)]], ids=["empty", "other"])
async def test_device_missing_from_valid_list_never_turns_on(
    coordinator, freezer: FrozenDateTimeFactory, remaining
) -> None:
    """
    protects=un rafraîchissement ciblé qui omet l'appareil ne rallume pas le capteur, sans effacer la mémoire S3
    fails_when=le statut BOOSTING disparaît avec l'appareil et le capteur passe on dans la fenêtre
    no_claim=liste valide simulée ; ne dit pas si Kraken retire réellement un véhicule ainsi
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(state="BOOSTING")
    ]
    await _refresh_at(coordinator, freezer, "2026-12-12T13:10:00+00:00")
    sensor = _sensor(coordinator)
    assert _published(sensor) == "off"
    coordinator.intelligent_client.get_devices.return_value = remaining
    await coordinator.async_refresh_devices()
    assert _published(sensor) == "off"
    assert coordinator.data["dispatches"][DEV] == [W_13_14]
    assert DEV in coordinator.data["planned_fetched_at"]
