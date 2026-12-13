"""Lot 2 : collecte, cadence, replis, événements, entités et diagnostics."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import AsyncMock, MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_french.api.intelligent import (
    OctopusHistoryBadRequestError,
    OctopusHistoryComplexityError,
    OctopusHistoryError,
    OctopusHistoryFieldDisabledError,
)
from custom_components.octopus_french.const import DISPATCH_EVENT_COMPLETED, DOMAIN
from custom_components.octopus_french.coordinator_intelligent import (
    OctopusIntelligentDataUpdateCoordinator,
)
from custom_components.octopus_french.octopus_french import (
    OctopusConnectionError,
    OctopusFrenchApiClient,
    OctopusRateLimitError,
)
from custom_components.octopus_french.sensor import (
    OctopusIntelligentCompletedDispatchesSensor,
    OctopusIntelligentSmartChargeEnergySensor,
)

DEV = "00000000-0000-0000-0000-00000000d001"
DEV2 = "00000000-0000-0000-0000-00000000d002"
T0 = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
HC = {"ranges": [{"start": "22:00", "end": "06:00"}], "range_count": 1}


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def _page_from_fixture(name: str) -> dict[str, Any]:
    conn = _fixture(name)["data"]["devices"][0]["chargingSessions"]
    return {
        "nodes": [e["node"] for e in conn["edges"]],
        "has_next_page": conn["pageInfo"]["hasNextPage"],
        "end_cursor": conn["pageInfo"]["endCursor"],
    }


def _page(nodes: list | None = None, has_next=False, cursor=None) -> dict[str, Any]:
    return {"nodes": nodes or [], "has_next_page": has_next, "end_cursor": cursor}


def _node(start: datetime, kwh: str = "5.0", kind: str = "SMART") -> dict[str, Any]:
    return {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
        "type": kind,
        "energyAdded": {"value": kwh, "unit": "KILOWATT_HOURS"},
        "dispatches": [],
    }


def _device(device_id: str = DEV) -> dict[str, Any]:
    return {
        "id": device_id,
        "name": "Véhicule test",
        "status": {"currentState": "SMART_CONTROL_CAPABLE", "isSuspended": False},
        "preferences": {"schedules": []},
    }


@pytest.fixture
def coordinator(
    hass: HomeAssistant, hass_storage, freezer: FrozenDateTimeFactory
) -> OctopusIntelligentDataUpdateCoordinator:
    """Coordinateur réel, client simulé, horloge monotone suivant l'horloge gelée."""
    freezer.move_to(T0)
    entry = MockConfigEntry(domain=DOMAIN, data={}, entry_id="entry-test")
    entry.add_to_hass(hass)
    api = MagicMock()
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry)
    coord._monotonic = lambda: dt_util.utcnow().timestamp()
    client = MagicMock()
    client.get_devices = AsyncMock(return_value=[_device()])
    client.get_vehicle_charging_preferences = AsyncMock(return_value={})
    client.get_flex_planned_dispatches = AsyncMock(return_value=[])
    client.get_charging_sessions_page = AsyncMock(return_value=_page())
    client.get_completed_dispatches = AsyncMock(return_value=[])
    coord.intelligent_client = client
    return coord


async def _cycle(coord, freezer: FrozenDateTimeFactory, minutes: float = 0) -> None:
    freezer.tick(timedelta(minutes=minutes))
    await coord.async_refresh()


def _events(hass: HomeAssistant) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []
    hass.bus.async_listen(DISPATCH_EVENT_COMPLETED, lambda e: captured.append(e.data))
    return captured


def _s2_calls(coord) -> int:
    return coord.intelligent_client.get_charging_sessions_page.await_count


async def test_first_import_is_silent_then_new_keys_fire_once(
    hass, coordinator, freezer
) -> None:
    """
    protects=premier import silencieux (3 sessions stockées, 0 événement), puis 3 nouvelles = 3 événements, rejeu x5 = 0 événement et 0 cumul (CA9)
    fails_when=le premier import inonde le bus, un rejeu ré-émet, ou le cumul change au rejeu
    no_claim=événements captés sur le bus de test ; pas d'automatisation réelle
    """
    events = _events(hass)
    first = [_node(T0 - timedelta(days=d, hours=2)) for d in (1, 2, 3)]
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        first
    )
    await _cycle(coordinator, freezer)
    await hass.async_block_till_done()
    assert len(coordinator.history.data["sessions"]) == 3
    assert events == []
    new = [_node(T0 - timedelta(hours=h + 5)) for h in (0, 2, 4)]
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        first + new
    )
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 3
    total = coordinator.history.totals(DEV)["smart_kwh"]
    for _ in range(5):
        await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 3
    assert coordinator.history.totals(DEV)["smart_kwh"] == total == 30.0


async def test_pagination_21_sessions_in_two_pages_is_complete(
    coordinator, freezer
) -> None:
    """
    protects=21 sessions servies en 20 + 1 : 21 stockées, history_complete vrai, curseur avancé (CA16)
    fails_when=la 2e page n'est pas lue ou l'historique est déclaré incomplet
    no_claim=l'ordre et le sens réels de la pagination par date ne sont pas vérifiés (lot 0)
    """
    nodes = [_node(T0 - timedelta(hours=2 + i)) for i in range(21)]
    pages = [_page(nodes[:20], True, "c1"), _page(nodes[20:])]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = pages
    await _cycle(coordinator, freezer)
    meta = coordinator.history.meta(DEV)
    assert len(coordinator.history.data["sessions"]) == 21
    assert meta["history_complete"] is True
    assert meta["cursor"] is not None
    calls = coordinator.intelligent_client.get_charging_sessions_page.await_args_list
    assert calls[1].args[2] == "c1"  # after = endCursor de la page précédente


async def test_five_page_cap_marks_incomplete_and_resumes_at_cursor(
    coordinator, freezer
) -> None:
    """
    protects=hasNextPage encore vrai après 5 pages : history_complete faux, reprise au dernier curseur à la collecte suivante (CA16)
    fails_when=plus de 5 pages sont lues, ou la reprise repart de zéro
    no_claim=la reprise passe l'endCursor tel quel dans `after` comme la spec ; sa validité n'est pas vérifiée
    """
    batches = iter(
        [_page([_node(T0 - timedelta(hours=3 + i))], True, f"c{i}") for i in range(5)]
    )
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        lambda *a, **k: next(batches)
    )
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 5
    meta = coordinator.history.meta(DEV)
    assert meta["history_complete"] is False
    assert meta["resume_after"] == "c4"
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = None
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page()
    await _cycle(coordinator, freezer, 31)
    assert (
        coordinator.intelligent_client.get_charging_sessions_page.await_args_list[
            5
        ].args[2]
        == "c4"
    )
    assert coordinator.history.meta(DEV)["history_complete"] is True
    assert "resume_after" not in coordinator.history.meta(DEV)


async def test_cadence_two_collects_per_hour_and_force_update_adds_none(
    coordinator, freezer
) -> None:
    """
    protects=60 min simulées après la collecte de démarrage : 2 collectes ; six rafraîchissements forcés n'en ajoutent aucune (CA19)
    fails_when=la cadence suit le nombre de cycles, ou force_update déclenche une collecte
    no_claim=l'horloge est gelée ; force_update simulé par async_refresh
    """
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 1
    for _ in range(6):
        await _cycle(coordinator, freezer, 1)
    assert _s2_calls(coordinator) == 1
    for _ in range(11):
        await _cycle(coordinator, freezer, 5)  # jusqu'à ~+61 min
    assert _s2_calls(coordinator) == 3  # démarrage + 2


async def test_short_429_replayed_by_transport_is_one_collect(
    coordinator, freezer
) -> None:
    """
    protects=un échec de collecte (429) est retenté au créneau suivant, pas à chaque cycle (CA19)
    fails_when=l'échec remet le délai à zéro et re-collecte au cycle suivant
    no_claim=le rejeu transport lui-même est testé dans test_rate_limit
    """
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusRateLimitError("429")
    )
    await _cycle(coordinator, freezer)
    await _cycle(coordinator, freezer, 5)
    await _cycle(coordinator, freezer, 5)
    assert _s2_calls(coordinator) == 1
    assert coordinator.last_update_success is True
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = None
    await _cycle(coordinator, freezer, 21)
    assert _s2_calls(coordinator) == 2


async def test_quota_pause_cycle_never_collects(coordinator, freezer) -> None:
    """
    protects=un cycle sauté pour quota ne déclenche pas de collecte et ne remet pas le délai à zéro
    fails_when=la pause quota collecte ou décale l'échéance de 30 min
    no_claim=pause simulée par async_should_skip_cycle
    """
    await _cycle(coordinator, freezer)
    coordinator.api_client.async_should_skip_cycle.return_value = True
    await _cycle(coordinator, freezer, 29)
    assert _s2_calls(coordinator) == 1
    coordinator.api_client.async_should_skip_cycle.return_value = False
    await _cycle(coordinator, freezer, 2)
    assert _s2_calls(coordinator) == 2


async def test_early_collect_once_after_a_smart_window_ends(
    coordinator, freezer
) -> None:
    """
    protects=collecte anticipée au premier cycle après la fin d'une fenêtre SMART, une seule par fenêtre
    fails_when=la fenêtre terminée relance une collecte à chaque cycle, ou aucune anticipation
    no_claim=fenêtre S3 simulée
    """
    window = {
        "start": (T0 + timedelta(minutes=2)).isoformat(),
        "end": (T0 + timedelta(minutes=8)).isoformat(),
        "type": "SMART",
        "energyAddedKwh": "3",
    }
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [window]
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 1
    await _cycle(coordinator, freezer, 5)  # fenêtre en cours
    assert _s2_calls(coordinator) == 1
    await _cycle(coordinator, freezer, 5)  # fenêtre terminée
    assert _s2_calls(coordinator) == 2
    await _cycle(coordinator, freezer, 5)
    assert _s2_calls(coordinator) == 2


async def test_field_disabled_falls_back_to_s1_and_never_retries_s2(
    coordinator, freezer
) -> None:
    """
    protects=KT-CT-1113 : S1 appelée dans la même collecte, plus aucun appel S2, history_source completed_dispatches (CA20)
    fails_when=S2 est retentée à chaque collecte ou S1 n'est pas appelée
    no_claim=désactivation jusqu'au redémarrage, non persistée
    """
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryFieldDisabledError("KT-CT-1113")
    )
    coordinator.intelligent_client.get_completed_dispatches.return_value = _fixture(
        "completed_dispatches.json"
    )["data"]["completedDispatches"]
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 1
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 1
    assert coordinator.history.meta(DEV)["history_source"] == "completed_dispatches"
    await _cycle(coordinator, freezer, 31)
    assert _s2_calls(coordinator) == 1
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 2
    assert len(coordinator.history.data["sessions"]) == 3  # S1 : UNKNOWN, aucun crédit
    assert coordinator.history.totals(DEV)["smart_kwh"] == 0.0


async def test_unqualified_400_retries_s2_twice_then_disables(
    coordinator, freezer
) -> None:
    """
    protects=HTTP 400 non qualifié : S1 à chaque collecte, S2 retentée aux deux collectes suivantes, désactivée après la troisième (CA20)
    fails_when=S2 est désactivée dès le premier 400 ou jamais
    no_claim=le texte HTTP 400 vient du transport actuel
    """
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryBadRequestError("HTTP 400")
    )
    for _ in range(5):
        await _cycle(coordinator, freezer, 31)
    assert _s2_calls(coordinator) == 3
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 5


async def test_complexity_error_reduces_then_disables(coordinator, freezer) -> None:
    """
    protects=KT-CT-1188 : nouvelle tentative avec first=5 sans problems, puis traitement 1113 si l'erreur persiste
    fails_when=la requête réduite n'est pas utilisée ou la boucle continue indéfiniment
    no_claim=n'établit pas que la forme réduite passe la complexité réelle
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.side_effect = OctopusHistoryComplexityError("KT-CT-1188")
    await _cycle(coordinator, freezer)
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 0
    await _cycle(coordinator, freezer, 31)
    reduced = page.await_args_list[1]
    assert reduced.args[3] == 5
    assert reduced.kwargs["include_problems"] is False
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 1
    await _cycle(coordinator, freezer, 31)
    assert _s2_calls(coordinator) == 2


async def test_two_devices_with_s2_disabled_never_call_s1(coordinator, freezer) -> None:
    """
    protects=deux appareils et S2 désactivée : aucun appel S1, history_source none (CA22)
    fails_when=S1 (niveau compte) est attribuée à un appareil arbitraire
    no_claim=S1 ne distingue pas les appareils
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryFieldDisabledError("x")
    )
    await _cycle(coordinator, freezer)
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 0
    assert coordinator.history.meta(DEV)["history_source"] == "none"
    assert coordinator.history.meta(DEV2)["history_source"] == "none"


@pytest.mark.parametrize(
    "failure",
    [
        OctopusConnectionError("net"),
        OctopusHistoryError("errors"),
        RuntimeError("x"),
        ValueError("v"),
        TypeError("t"),
        KeyError("k"),
    ],
)
async def test_collect_failure_keeps_cycle_lot1_data_and_history(
    coordinator, freezer, failure
) -> None:
    """
    protects=un échec de collecte laisse last_update_success vrai, les fenêtres du lot 1 à jour et l'historique existant intact (CA21)
    fails_when=l'échec fait échouer le cycle, efface des sessions ou invente un crédit
    no_claim=pannes simulées au niveau du client
    """
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    snapshot = (
        dict(coordinator.history.data["sessions"]),
        dict(coordinator.history.totals(DEV)),
    )
    window = {
        "start": T0.isoformat(),
        "end": (T0 + timedelta(hours=1)).isoformat(),
        "type": "SMART",
        "energyAddedKwh": "1",
    }
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [window]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = failure
    await _cycle(coordinator, freezer, 31)
    assert coordinator.last_update_success is True
    assert coordinator.data["dispatches"][DEV] == [window]
    assert (
        dict(coordinator.history.data["sessions"]),
        dict(coordinator.history.totals(DEV)),
    ) == snapshot


async def test_malformed_s2_pages_never_erase_or_invent(coordinator, freezer) -> None:
    """
    protects=page S2 mal formée (null, edges null) : aucune session effacée ni inventée, cumuls inchangés
    fails_when=une page nulle est lue comme « aucune session » et vide l'historique
    no_claim=réponses simulées ; la forme réelle n'est pas observée
    """
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    sessions = dict(coordinator.history.data["sessions"])
    for failure in (OctopusHistoryError("edges missing"), OctopusHistoryError("null")):
        coordinator.intelligent_client.get_charging_sessions_page.side_effect = failure
        await _cycle(coordinator, freezer, 31)
        assert coordinator.history.data["sessions"] == sessions
    assert coordinator.history.totals(DEV)["smart_kwh"] == 5.0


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
        [1],
        json.JSONDecodeError("t", "{", 1),
        {"errors": [None]},
        {"errors": None},
        {"data": {"devices": None}},
    ],
    ids=[
        "null",
        "list",
        "truncated",
        "errors-null-item",
        "errors-null",
        "devices-null",
    ],
)
async def test_real_transport_unreadable_s2_keeps_history(
    hass, hass_storage, freezer, bad_body
) -> None:
    """
    protects=avec le vrai execute_with_auth, une réponse S2 illisible ne fait pas échouer le cycle et n'altère pas l'historique
    fails_when=TypeError/AttributeError/JSONDecodeError sort de la collecte
    no_claim=transport HTTP simulé (session.post), pas Kraken
    """
    freezer.move_to(T0)
    mode = {"bad": False}

    def post(url, json=None, **_kw):
        query = json["query"]
        if "query devices" in query:
            return _Resp({"data": {"devices": [_device()]}})
        if "vehicleChargingPreferences" in query:
            return _Resp({"data": {"vehicleChargingPreferences": {}}})
        if "flexPlannedDispatches" in query:
            return _Resp({"data": {"flexPlannedDispatches": []}})
        if mode["bad"]:
            return _Resp(bad_body)
        return _Resp(_fixture("charging_sessions_page2.json"))

    session = MagicMock()
    session.post = MagicMock(side_effect=post)
    api = OctopusFrenchApiClient("user@example.fr", "pw", session)
    api.token_manager = MagicMock(is_valid=True, token="t")
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    entry = MockConfigEntry(domain=DOMAIN, data={}, entry_id="entry-test")
    entry.add_to_hass(hass)
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry)
    coord._monotonic = lambda: dt_util.utcnow().timestamp()
    freezer.move_to(T0 + timedelta(days=8))
    await coord.async_refresh()
    assert len(coord.history.data["sessions"]) == 1
    mode["bad"] = True
    freezer.tick(timedelta(minutes=31))
    await coord.async_refresh()
    assert coord.last_update_success is True
    assert len(coord.history.data["sessions"]) == 1
    assert coord.history.totals(DEV)["smart_kwh"] == 8.0


async def test_fixture_pages_end_to_end(coordinator, freezer) -> None:
    """
    protects=les fixtures page 1 et 2 (SMART avec dispatches, BOOST tronqué, SMART sans détail) donnent 18 kWh pilotés et les problèmes typés
    fails_when=le BOOST est compté, ou un dispatch est ignoré
    no_claim=fixtures d'après le schéma public
    """
    pages = [
        _page_from_fixture("charging_sessions_page1.json"),
        _page_from_fixture("charging_sessions_page2.json"),
    ]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = pages
    await _cycle(coordinator, freezer)
    assert coordinator.history.totals(DEV)["smart_kwh"] == 18.0
    boost = next(
        s for s in coordinator.history.data["sessions"].values() if s["type"] == "BOOST"
    )
    assert boost["problems"] == [{"kind": "truncation", "cause": "DISCONNECTED"}]
    assert boost["smart_kwh"] == 0.0


async def test_sensors_publish_totals_attributes_and_size_limit(
    hass, coordinator, freezer
) -> None:
    """
    protects=états des trois capteurs, totaux par mois de charge, attribut sessions <= 20 entrées et < 16 Ko (CA23)
    fails_when=l'attribut dépasse 20 sessions ou 16 Ko, ou le cumul hors HC est créé sans planning
    no_claim=les entités ne sont pas enregistrées dans HA ici
    """
    coordinator.hc_schedule = lambda: HC
    nodes = [_node(T0 - timedelta(hours=2 + i * 3), "2.0") for i in range(25)]
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        nodes
    )
    await _cycle(coordinator, freezer)
    coordinator.history.record_coverage(DEV, datetime(2026, 10, 31, tzinfo=UTC), T0)
    completed = OctopusIntelligentCompletedDispatchesSensor(coordinator, DEV, "V")
    energy = OctopusIntelligentSmartChargeEnergySensor(coordinator, DEV, "V")
    outside = OctopusIntelligentSmartChargeEnergySensor(
        coordinator, DEV, "V", outside_hc=True
    )
    assert energy.native_value == 50.0
    assert 0 <= outside.native_value <= 50.0
    assert completed.unique_id == f"octopus_french_{DEV}_completed_dispatches"
    assert energy.unique_id == f"octopus_french_{DEV}_smart_charge_energy"
    assert outside.unique_id == f"octopus_french_{DEV}_smart_charge_energy_outside_hc"
    assert energy.state_class == "total_increasing"
    attrs = completed.extra_state_attributes
    assert len(attrs["sessions"]) == 20
    assert len(json.dumps(attrs, default=str)) < 16384
    assert attrs["history_source"] == "charging_sessions"
    assert attrs["history_complete"] is True
    assert attrs["smart_kwh_current_month"] == pytest.approx(
        sum(2.0 for n in nodes if n["start"].startswith("2026-12"))
    )
    assert completed.native_value == max(
        datetime.fromisoformat(n["end"]) for n in nodes
    )


async def test_outside_sensor_only_with_a_single_prm_schedule(
    hass, coordinator
) -> None:
    """
    protects=le capteur hors HC n'est créé que si le prorata est calculable (planning d'un seul PRM)
    fails_when=le capteur est créé sans planning, ou hc_schedule() lève
    no_claim=resolve_hc_schedule non testé ici (testé ailleurs)
    """
    assert coordinator.hc_schedule() is None
    coordinator.main_coordinator = SimpleNamespace(
        data={"supply_points": {"electricity": [{"prm": "P1"}, {"prm": "P2"}]}}
    )
    assert coordinator.hc_schedule() is None
    coordinator.main_coordinator = SimpleNamespace(
        data={"supply_points": {"electricity": None}}
    )
    assert coordinator.hc_schedule() is None


async def test_history_is_persisted_and_survives_reload(
    hass, hass_storage, coordinator, freezer
) -> None:
    """
    protects=les sessions et cumuls sont écrits dans le Store et relus après rechargement ; rejeu sans doublon
    fails_when=le rechargement repart de zéro ou recrédite
    no_claim=Store simulé par hass_storage
    """
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    assert "octopus_french.dispatches.entry-test" in hass_storage
    reloaded = OctopusIntelligentDataUpdateCoordinator(
        hass, coordinator.api_client, "A-TEST", coordinator.config_entry
    )
    await reloaded.history.async_load()
    assert reloaded.history.totals(DEV)["smart_kwh"] == 5.0
    reloaded.history.ingest(
        list(coordinator.history.data["sessions"].values()), T0, None
    )
    assert reloaded.history.totals(DEV)["smart_kwh"] == 5.0
    assert len(reloaded.history.data["sessions"]) == 1


async def test_diagnostics_mask_device_ids_everywhere(
    hass, hass_storage, coordinator, freezer
) -> None:
    """
    protects=le diagnostic sérialisé ne contient l'identifiant fictif d'appareil nulle part et ne résume l'historique que par des comptes (CA24)
    fails_when=l'id apparaît en valeur, clé de dictionnaire, identifiant composite ou attribut imbriqué
    no_claim=identifiant fictif ; le diagnostic réel de Florian n'a pas été produit
    """
    from custom_components.octopus_french.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    fake = "00000000-dead-beef-0000-000000000000"
    coordinator.intelligent_client.get_devices.return_value = [_device(fake)]
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [
        {
            "start": T0.isoformat(),
            "end": (T0 + timedelta(hours=1)).isoformat(),
            "type": "SMART",
            "energyAddedKwh": "1",
        }
    ]
    await _cycle(coordinator, freezer)
    entry = coordinator.config_entry
    entry.runtime_data = SimpleNamespace(
        coordinator=SimpleNamespace(data={}),
        intelligent_coordinator=coordinator,
        fan_club_coordinator=None,
    )
    report = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(report, default=str)
    assert fake not in dumped
    assert fake.replace("-", "") not in dumped
    summary = report["dispatch_history"]
    assert summary["sessions"] == 1
    (device_summary,) = summary["devices"].values()
    assert device_summary["history_source"] == "charging_sessions"
    assert "smart_kwh" not in json.dumps(summary)


# --- Revue tour 1 de la PR #3 ----------------------------------------------------


async def test_diagnostics_never_export_the_sessions_attribute(
    hass, hass_storage, coordinator, freezer
) -> None:
    """
    protects=le rapport de diagnostic entier n'exporte pas l'attribut sessions (horaires, coûts) d'un état HA enregistré
    fails_when=le détail d'une recharge, reconnaissable par son coût 987654, apparaît dans le rapport
    no_claim=état posé à la main dans la machine à états ; masque des seuls identifiants d'appareil vérifié ailleurs
    """
    from homeassistant.helpers import entity_registry as er

    from custom_components.octopus_french.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    entry = coordinator.config_entry
    entry.runtime_data = SimpleNamespace(
        coordinator=SimpleNamespace(data={}),
        intelligent_coordinator=coordinator,
        fan_club_coordinator=None,
    )
    registry = er.async_get(hass)
    reg = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"octopus_french_{DEV}_completed_dispatches",
        config_entry=entry,
        suggested_object_id="completed",
    )
    hass.states.async_set(
        reg.entity_id,
        "2026-12-13T10:00:00+00:00",
        {
            "history_source": "charging_sessions",
            "sessions": [{"cost_minor_units": 987654, "device_id": DEV}],
        },
    )
    report = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(report, default=str)
    assert "987654" not in dumped
    assert DEV not in dumped
    (state,) = (v for v in report["entities"].values() if v["state"])
    assert state["attributes"]["history_source"] == "charging_sessions"
    assert "sessions" not in state["attributes"]


async def test_partial_devices_list_never_authorises_s1(coordinator, freezer) -> None:
    """
    protects=S1 (niveau compte) seulement si la liste d'appareils est complète et n'en confirme qu'un (CA22)
    fails_when=une réponse partielle (A, un null, errors) d'un compte à deux véhicules attribue les dispatches du compte à A
    no_claim=réponse partielle simulée au niveau execute_with_auth ; les lots 1 restent servis par les appareils exploitables
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusIntelligentApiClient,
    )

    api = MagicMock()
    api.execute_with_auth = AsyncMock(
        return_value={
            "errors": [{"message": "device B failed"}],
            "data": {"devices": [_device(DEV), None]},
        }
    )
    real = OctopusIntelligentApiClient(api)
    coordinator.intelligent_client.get_devices = real.get_devices
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryFieldDisabledError("KT-CT-1113")
    )
    await _cycle(coordinator, freezer)
    assert [d["id"] for d in coordinator.data["devices"]] == [DEV]
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 0
    assert coordinator.history.meta(DEV)["history_source"] == "none"
    # Réponse complète à un seul appareil : S1 autorisée.
    api.execute_with_auth.return_value = {"data": {"devices": [_device(DEV)]}}
    await _cycle(coordinator, freezer, 31)
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 1


async def test_empty_store_two_devices_s2_disabled_publishes_null_months(
    coordinator, freezer
) -> None:
    """
    protects=Store vide, deux appareils, S2 désactivée : totaux mensuels null (source none), jamais 0
    fails_when=le drapeau absent est traité comme complet
    no_claim=attribut lu sur le capteur sans enregistrement HA
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryFieldDisabledError("x")
    )
    await _cycle(coordinator, freezer)
    attrs = OctopusIntelligentCompletedDispatchesSensor(
        coordinator, DEV, "V"
    ).extra_state_attributes
    assert attrs["smart_kwh_current_month"] is None
    assert attrs["smart_kwh_previous_month"] is None


async def test_first_network_failure_publishes_null_months(
    coordinator, freezer
) -> None:
    """
    protects=premier échec réseau : totaux null, pas 0
    fails_when=aucune collecte réussie est lue comme une couverture complète
    no_claim=panne simulée
    """
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusConnectionError("net")
    )
    await _cycle(coordinator, freezer)
    attrs = OctopusIntelligentCompletedDispatchesSensor(
        coordinator, DEV, "V"
    ).extra_state_attributes
    assert attrs["smart_kwh_current_month"] is None
    assert attrs["smart_kwh_previous_month"] is None


async def test_s1_fallback_keeps_incomplete_flag_of_interrupted_s2(
    coordinator, freezer
) -> None:
    """
    protects=un repli S1 ne remet pas history_complete à vrai quand une pagination S2 est interrompue
    fails_when=le drapeau d'incomplétude est effacé et le mois présenté comme fiable
    no_claim=S1 ne couvre que ~12 h ; ce test ne dit rien de la reprise de S2 en production
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    batches = iter(
        [_page([_node(T0 - timedelta(hours=3 + i))], True, f"c{i}") for i in range(5)]
    )
    page.side_effect = lambda *a, **k: next(batches)
    await _cycle(coordinator, freezer)
    assert coordinator.history.meta(DEV)["history_complete"] is False
    page.side_effect = OctopusHistoryFieldDisabledError("x")
    await _cycle(coordinator, freezer, 31)
    meta = coordinator.history.meta(DEV)
    assert meta["history_source"] == "completed_dispatches"
    assert meta["history_complete"] is False
    attrs = OctopusIntelligentCompletedDispatchesSensor(
        coordinator, DEV, "V"
    ).extra_state_attributes
    assert attrs["smart_kwh_current_month"] is None


async def test_first_start_mid_month_does_not_cover_the_month(
    coordinator, freezer
) -> None:
    """
    protects=la fin de pagination depuis J-7 ne couvre pas le mois entier (CA17, section 5)
    fails_when=décembre est présenté comme fiable alors que la lecture commence le 6/12
    no_claim=profondeur de lecture 7 jours (spec)
    """
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    attrs = OctopusIntelligentCompletedDispatchesSensor(
        coordinator, DEV, "V"
    ).extra_state_attributes
    assert attrs["history_complete"] is True
    assert attrs["smart_kwh_current_month"] is None
    assert attrs["smart_kwh_previous_month"] is None


def _smart_window(start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "type": "SMART",
        "energyAddedKwh": "3",
    }


async def test_early_collect_survives_s3_dropping_the_ended_window(
    coordinator, freezer
) -> None:
    """
    protects=fenêtre finissant à 12:08, retirée par S3 à 12:10 : la collecte anticipée a lieu à 12:10, pas à 12:30
    fails_when=la fenêtre retirée avant la recherche des fins fait sauter la collecte anticipée
    no_claim=échéances gardées en mémoire seulement (perdues au redémarrage, rattrapées par la cadence de 30 min)
    """
    window = _smart_window(T0 + timedelta(minutes=2), T0 + timedelta(minutes=8))
    page = coordinator.intelligent_client.get_flex_planned_dispatches
    page.return_value = [window]
    await _cycle(coordinator, freezer)  # 12:00, collecte de démarrage
    await _cycle(coordinator, freezer, 5)  # 12:05, fenêtre en cours
    assert _s2_calls(coordinator) == 1
    page.return_value = []
    await _cycle(coordinator, freezer, 5)  # 12:10, fenêtre déjà retirée
    assert _s2_calls(coordinator) == 2
    await _cycle(coordinator, freezer, 5)
    assert _s2_calls(coordinator) == 2


async def test_new_windows_are_persisted_without_a_collection(
    hass, hass_storage, coordinator, freezer
) -> None:
    """
    protects=une fenêtre découverte à +5 min est sauvegardée même sans collecte, et corrobore un S1 après redémarrage
    fails_when=le redémarrage à +10 min suivi d'une liste S3 vide prive S1 de sa corroboration
    no_claim=redémarrage simulé par un nouveau coordinateur sur le même Store
    """
    from custom_components.octopus_french.dispatch_store import (
        normalise_completed_dispatch,
    )

    await _cycle(coordinator, freezer)  # collecte de démarrage, aucune fenêtre
    window = _smart_window(T0 + timedelta(minutes=6), T0 + timedelta(minutes=8))
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [window]
    await _cycle(coordinator, freezer, 5)
    assert _s2_calls(coordinator) == 1  # pas de collecte, mais :
    reloaded = OctopusIntelligentDataUpdateCoordinator(
        hass, coordinator.api_client, "A-TEST", coordinator.config_entry
    )
    await reloaded.history.async_load()
    assert [w["start"] for w in reloaded.history.data["windows"][DEV]] == [
        window["start"]
    ]
    item = {"start": window["start"], "end": window["end"], "delta": "-2"}
    s1 = normalise_completed_dispatch(item, DEV, T0 + timedelta(minutes=30))
    reloaded.history.ingest([s1], T0 + timedelta(minutes=30), None)
    assert reloaded.history.device_sessions(DEV)[0]["type"] == "SMART"


async def test_s3_outage_does_not_refresh_window_observation_time(
    coordinator, freezer
) -> None:
    """
    protects=en panne S3, la date d'observation des fenêtres reste celle de la dernière réponse réelle
    fails_when=chaque cycle réécrit seen avec l'heure courante : fenêtre prolongée indéfiniment
    no_claim=rétention de 48 h non rejouée ici
    """
    window = _smart_window(T0 + timedelta(hours=1), T0 + timedelta(hours=2))
    coordinator.intelligent_client.get_flex_planned_dispatches.return_value = [window]
    await _cycle(coordinator, freezer)
    seen = coordinator.history.data["windows"][DEV][0]["seen"]
    coordinator.intelligent_client.get_flex_planned_dispatches.side_effect = (
        OctopusConnectionError("net")
    )
    for _ in range(6):
        await _cycle(coordinator, freezer, 5)
    assert coordinator.history.data["windows"][DEV][0]["seen"] == seen


async def test_interrupted_first_import_stays_silent_until_complete(
    hass, coordinator, freezer
) -> None:
    """
    protects=premier import paginé interrompu par le plafond de 5 pages : aucun événement à la reprise, puis un événement par nouvelle clé une fois l'import terminé
    fails_when=les anciennes clés de la page reprise déclenchent des événements historiques
    no_claim=pagination simulée ; l'endCursor est rejoué tel quel comme dans la spec
    """
    events = _events(hass)
    page = coordinator.intelligent_client.get_charging_sessions_page
    first = iter(
        [
            _page([_node(T0 - timedelta(days=1, hours=i))], True, f"c{i}")
            for i in range(5)
        ]
    )
    page.side_effect = lambda *a, **k: next(first)
    await _cycle(coordinator, freezer)
    assert coordinator.history.meta(DEV)["history_complete"] is False
    page.side_effect = None
    page.return_value = _page(
        [_node(T0 - timedelta(days=2, hours=i)) for i in range(3)]
    )
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert events == []
    assert coordinator.history.meta(DEV)["initialized"] is True
    page.return_value = _page([_node(T0 - timedelta(hours=2))])
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_400_threshold_counts_collections_not_devices(
    coordinator, freezer
) -> None:
    """
    protects=trois appareils en 400 dans la même collecte comptent pour une seule collecte consécutive
    fails_when=S2 est désactivée dès la première collecte
    no_claim=S1 reste désactivée pour trois appareils (liste complète à trois éléments)
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
        _device("d3"),
    ]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryBadRequestError("HTTP 400")
    )
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 3
    await _cycle(coordinator, freezer, 31)
    assert _s2_calls(coordinator) == 6  # retentée à la 2e collecte


async def test_400_series_is_broken_by_another_outcome(coordinator, freezer) -> None:
    """
    protects=séquence 400, panne réseau, 400, 400 : S2 n'est pas désactivée ; un troisième 400 consécutif la désactive
    fails_when=le compteur ignore la panne intermédiaire
    no_claim=un appareil ; la série se compte par collecte
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    for outcome in (
        OctopusHistoryBadRequestError("HTTP 400"),
        OctopusConnectionError("net"),
        OctopusHistoryBadRequestError("HTTP 400"),
        OctopusHistoryBadRequestError("HTTP 400"),
    ):
        page.side_effect = outcome
        await _cycle(coordinator, freezer, 31)
    assert coordinator._s2_disabled is False
    await _cycle(coordinator, freezer, 31)
    assert coordinator._s2_disabled is True


async def test_manual_refresh_at_30_min_never_collects_with_shifted_cycle(
    coordinator, freezer
) -> None:
    """
    protects=force_update à +30 min alors que le cycle périodique est décalé à +32 min ne lance pas S2 et ne réinitialise pas le délai (CA19)
    fails_when=un rafraîchissement manuel qui tombe sur l'échéance de 30 min déclenche la collecte
    no_claim=force_update simulé par async_manual_refresh ; le service lui-même est couvert par test_fan_club
    """
    await _cycle(coordinator, freezer)  # démarrage : 1 collecte
    freezer.tick(timedelta(minutes=30))
    await coordinator.async_manual_refresh()
    assert _s2_calls(coordinator) == 1
    assert coordinator._manual_refresh is False
    await _cycle(coordinator, freezer, 2)  # cycle périodique à +32 min
    assert _s2_calls(coordinator) == 2


async def test_force_update_service_goes_through_manual_refresh(
    hass: HomeAssistant, coordinator
) -> None:
    """
    protects=le service force_update utilise le rafraîchissement manuel du coordinateur Intelligent
    fails_when=le service appelle async_request_refresh et peut lancer une collecte
    no_claim=entrée de configuration simulée, coordinateurs remplacés par des mocks
    """
    from homeassistant.config_entries import ConfigEntryState

    from custom_components.octopus_french import async_setup

    await async_setup(hass, {})
    entry = coordinator.config_entry
    manual = AsyncMock()
    coordinator.async_manual_refresh = manual
    coordinator.async_request_refresh = AsyncMock()
    main = SimpleNamespace(async_request_refresh=AsyncMock())
    entry.runtime_data = SimpleNamespace(
        coordinator=main, intelligent_coordinator=coordinator, fan_club_coordinator=None
    )
    object.__setattr__(entry, "state", ConfigEntryState.LOADED)
    await hass.services.async_call(DOMAIN, "force_update", blocking=True)
    manual.assert_awaited_once()
    coordinator.async_request_refresh.assert_not_called()


async def test_device_specific_error_does_not_starve_the_other_device(
    coordinator, freezer
) -> None:
    """
    protects=une réponse S2 inexploitable pour A n'empêche pas la collecte de B, à chaque créneau
    fails_when=l'exception de A sort de la boucle avant B : B ne reçoit jamais d'historique
    no_claim=deux appareils simulés ; les pannes globales (réseau, quota) arrêtent toujours la passe
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]

    async def page(account, device_id, *args, **kwargs):
        if device_id == DEV:
            raise OctopusHistoryError("chargingSessions missing")
        return _page([_node(T0 - timedelta(hours=3))])

    coordinator.intelligent_client.get_charging_sessions_page.side_effect = page
    for minutes in (0, 31, 31):
        await _cycle(coordinator, freezer, minutes)
        assert coordinator.history.meta(DEV2)["history_source"] == "charging_sessions"
    assert coordinator.history.totals(DEV2)["smart_kwh"] == 5.0
    # Lot 2b: two devices, S2 unusable for A: S1 is account level, so A is "none".
    assert coordinator.history.meta(DEV)["history_source"] == "none"
    assert coordinator.last_update_success is True


async def test_global_quota_error_still_stops_the_whole_pass(
    coordinator, freezer
) -> None:
    """
    protects=une erreur de quota sur A arrête la passe (pause globale respectée), B n'est pas appelé
    fails_when=l'isolation par appareil contourne la pause quota
    no_claim=429 simulé par OctopusRateLimitError
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusRateLimitError("429")
    )
    await _cycle(coordinator, freezer)
    assert _s2_calls(coordinator) == 1


async def test_open_pagination_blanks_the_month_despite_previous_coverage(
    coordinator, freezer
) -> None:
    """
    protects=collecte complète puis pagination ouverte (5 pages) : le mois en cours publie null, pas les kWh partiels
    fails_when=la couverture précédente reste acceptée pendant que history_complete est faux
    no_claim=pages simulées ; mois précédent non évalué ici
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.return_value = _page([_node(T0 - timedelta(hours=3))])
    await _cycle(coordinator, freezer)
    sensor = OctopusIntelligentCompletedDispatchesSensor(coordinator, DEV, "V")
    assert sensor.extra_state_attributes["history_complete"] is True
    batches = iter(
        [_page([_node(T0 - timedelta(hours=4 + i))], True, f"c{i}") for i in range(5)]
    )
    page.side_effect = lambda *a, **k: next(batches)
    await _cycle(coordinator, freezer, 31)
    attrs = sensor.extra_state_attributes
    assert attrs["history_complete"] is False
    assert attrs["smart_kwh_current_month"] is None


# --- Lot 2b : diagnostic S2 (KT-CT-7899) -------------------------------------------

_KT7899 = {
    "errors": [
        {
            "message": "An internal error occurred.",
            "path": ["devices", 0, "chargingSessions"],
            "extensions": {"errorType": "APPLICATION", "errorCode": "KT-CT-7899"},
        }
    ],
    "data": {"devices": None},
}


async def test_kt_ct_7899_on_s2_falls_back_to_s1_in_the_same_collection(
    coordinator, freezer, caplog
) -> None:
    """
    protects=KT-CT-7899 sur S2 (réponse prod du 13/12) : S1 appelée dans la MÊME collecte, history_source completed_dispatches, S2 retentée à la collecte suivante, un seul warning par cause
    fails_when=l'erreur générique OctopusHistoryError sort de _collect_device sans S1 (history_source reste none) ou le warning est répété à chaque collecte
    no_claim=n'établit pas la cause côté Kraken (erreur interne documentée sur tous les champs) ; réponse simulée
    """
    from custom_components.octopus_french.api.intelligent import _check_history_errors

    try:
        _check_history_errors(_KT7899)
    except OctopusHistoryError as err:
        failure = err
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = failure
    coordinator.intelligent_client.get_completed_dispatches.return_value = _fixture(
        "completed_dispatches.json"
    )["data"]["completedDispatches"]
    with caplog.at_level("WARNING"):
        await _cycle(coordinator, freezer)
        await _cycle(coordinator, freezer, 31)
        await _cycle(coordinator, freezer, 31)
    assert _s2_calls(coordinator) == 3
    assert coordinator.intelligent_client.get_completed_dispatches.await_count == 3
    assert coordinator.history.meta(DEV)["history_source"] == "completed_dispatches"
    assert len(coordinator.history.data["sessions"]) == 3
    diag = coordinator.history_diagnostics
    assert diag["path"] == "s1"
    (cause,) = diag["s2_failures"]
    assert cause["kind"] == "error"
    assert cause["codes"] == ["KT-CT-7899"]
    assert cause["paths"] == ["devices.[].chargingSessions"]
    assert diag["s1_failures"] == []
    assert diag["s2_consecutive_failures"] == 3
    lines = [
        r.getMessage() for r in caplog.records if "history: paths=" in r.getMessage()
    ]
    assert len(lines) == 1
    assert "s1" in lines[0]
    assert "KT-CT-7899" in lines[0]
    assert DEV not in caplog.text
    assert "A-TEST" not in caplog.text


async def test_s2_recovery_resets_the_failure_streak_and_logs_once(
    coordinator, freezer, caplog
) -> None:
    """
    protects=S2 de nouveau utilisable : chemin s2_full, série d'échecs remise à zéro, une ligne info de retour
    fails_when=la série reste bloquée ou le retour n'est pas journalisé
    no_claim=pages simulées
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ())
    await _cycle(coordinator, freezer)
    assert coordinator.history_diagnostics["s2_consecutive_failures"] == 1
    page.side_effect = None
    page.return_value = _page([_node(T0 - timedelta(hours=3))])
    with caplog.at_level("INFO"):
        await _cycle(coordinator, freezer, 31)
    assert coordinator.history_diagnostics["path"] == "s2_full"
    assert coordinator.history_diagnostics["s2_consecutive_failures"] == 0
    assert sum("back to s2_full" in r.getMessage() for r in caplog.records) == 1


async def test_s1_also_failing_is_logged_once_and_keeps_history(
    coordinator, freezer, caplog
) -> None:
    """
    protects=S2 puis S1 en KT-CT-7899 : aucune exception, historique intact, un seul warning (path=s1_failed)
    fails_when=le cycle échoue, l'historique est effacé ou le warning inonde les logs
    no_claim=réponses simulées
    """
    coordinator.intelligent_client.get_charging_sessions_page.return_value = _page(
        [_node(T0 - timedelta(hours=3))]
    )
    await _cycle(coordinator, freezer)
    sessions = dict(coordinator.history.data["sessions"])
    err = OctopusHistoryError("x", ("KT-CT-7899",), ("completedDispatches",))
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = err
    coordinator.intelligent_client.get_completed_dispatches.side_effect = err
    with caplog.at_level("WARNING"):
        await _cycle(coordinator, freezer, 31)
        await _cycle(coordinator, freezer, 31)
    assert coordinator.last_update_success is True
    assert coordinator.history.data["sessions"] == sessions
    assert coordinator.history_diagnostics["path"] == "s1_failed"
    lines = [r for r in caplog.records if "history: paths=" in r.getMessage()]
    assert len(lines) == 1


async def test_history_diagnostics_in_report_are_masked(
    hass, coordinator, freezer
) -> None:
    """
    protects=le rapport de diagnostic expose chemin, nature et codes Kraken, sans identifiant ni message
    fails_when=le rapport contient l'id d'appareil, le numéro de compte ou le texte de l'erreur
    no_claim=rapport construit sur un coordinateur simulé
    """
    from custom_components.octopus_french.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryError(f"boom {DEV} A-TEST", ("KT-CT-7899",), ("devices",))
    )
    await _cycle(coordinator, freezer)
    entry = coordinator.config_entry
    entry.runtime_data = SimpleNamespace(
        coordinator=SimpleNamespace(data={}),
        intelligent_coordinator=coordinator,
        fan_club_coordinator=None,
    )
    report = await async_get_config_entry_diagnostics(hass, entry)
    collection = report["dispatch_history"]["collection"]
    assert collection["path"] == "s1"
    assert collection["s2_failures"][0]["codes"] == ["KT-CT-7899"]
    dumped = json.dumps(report, default=str)
    assert DEV not in dumped
    assert "boom" not in dumped


def test_error_path_and_codes_are_sanitised() -> None:
    """
    protects=codes et chemins d'erreur filtrés : un chemin contenant un identifiant ou un code mal formé est ignoré, aucun message n'est conservé
    fails_when=un identifiant passe dans paths ou un code arbitraire dans codes
    no_claim=forme réelle des chemins Kraken non observée
    """
    from custom_components.octopus_french.api.intelligent import _check_history_errors

    response = {
        "errors": [
            {
                "message": "secret A-12345678",
                "path": ["devices", 0, "a b", "00000000-0000", "node"],
                "extensions": {"errorCode": "A-12345678"},
            },
            {"extensions": {"errorCode": "KT-CT-7899"}, "path": "devices"},
        ]
    }
    with pytest.raises(OctopusHistoryError) as excinfo:
        _check_history_errors(response)
    assert excinfo.value.codes == ("KT-CT-7899",)
    assert excinfo.value.paths == ("devices.[].node",)
    assert "secret" not in str(excinfo.value)


# --- Lot 2b, revue tour 1 ------------------------------------------------------


async def _real_client_coordinator(hass, freezer, post):
    freezer.move_to(T0)
    session = MagicMock()
    session.post = MagicMock(side_effect=post)
    api = OctopusFrenchApiClient("user@example.fr", "pw", session)
    api.token_manager = MagicMock(is_valid=True, token="t")
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    entry = MockConfigEntry(domain=DOMAIN, data={}, entry_id="entry-test")
    entry.add_to_hass(hass)
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry)
    coord._monotonic = lambda: dt_util.utcnow().timestamp()
    return coord, api


async def test_history_errors_never_log_raw_graphql_messages(
    hass, hass_storage, freezer, caplog
) -> None:
    """
    protects=avec le vrai execute_with_auth, un message GraphQL S1/S2 contenant un numéro de compte n'atteint aucun log ; le warning du coordinateur ne garde que codes et chemins
    fails_when=le warning brut « GraphQL query returned errors » de execute_with_auth est émis pour S2 ou S1
    no_claim=transport HTTP simulé ; les requêtes hors historique journalisent toujours le message
    """
    secret = "A-98765432"
    bad = {
        "errors": [
            {
                "message": f"An internal error occurred for {secret}",
                "path": ["devices", 0, "chargingSessions"],
                "extensions": {"errorCode": "KT-CT-7899"},
            }
        ]
    }

    def post(url, json=None, **_kw):
        query = json["query"]
        if "query devices" in query:
            return _Resp({"data": {"devices": [_device()]}})
        if "vehicleChargingPreferences" in query:
            return _Resp({"data": {"vehicleChargingPreferences": {}}})
        if "flexPlannedDispatches" in query:
            return _Resp({"data": {"flexPlannedDispatches": []}})
        return _Resp(bad)  # S2 and S1

    coord, api = await _real_client_coordinator(hass, freezer, post)
    with caplog.at_level("DEBUG"):
        await coord.async_refresh()
    assert coord.last_update_success is True
    assert secret not in caplog.text
    assert "KT-CT-7899" in caplog.text
    # Outside the history, the raw message is still logged (unchanged behaviour).
    caplog.clear()
    with caplog.at_level("WARNING"):
        await api.execute_with_auth("query x { y }")
    assert secret in caplog.text


async def test_s1_fallback_never_completes_the_s2_baseline_nor_fires_old_events(
    hass, coordinator, freezer
) -> None:
    """
    protects=S2 en échec et S1 vide au premier cycle : l'import initial S2 n'est pas terminé ; le rattrapage S2 suivant est silencieux (charge ancienne), puis une charge réellement nouvelle déclenche UN événement
    fails_when=S1 vide marque l'import initial comme terminé et la charge de J-2 déclenche un événement au rattrapage
    no_claim=sessions simulées ; S1 et S2 ne partagent pas de clé exacte ici
    """
    events = _events(hass)
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ())
    coordinator.intelligent_client.get_completed_dispatches.return_value = []
    await _cycle(coordinator, freezer)
    assert not coordinator.history.meta(DEV).get("initialized")
    page.side_effect = None
    page.return_value = _page([_node(T0 - timedelta(days=2))])
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert events == []
    assert coordinator.history.meta(DEV)["initialized"] is True
    page.return_value = _page(
        [_node(T0 - timedelta(days=2)), _node(T0 - timedelta(hours=1))]
    )
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_s1_between_interrupted_s2_pages_keeps_catch_up_silent(
    hass, coordinator, freezer
) -> None:
    """
    protects=premier import S2 interrompu par le plafond de pages, S1 intervient, puis reprise : aucune ancienne clé ne déclenche d'événement
    fails_when=S1 marque l'import comme terminé et la reprise S2 émet les anciennes sessions
    no_claim=pagination simulée
    """
    events = _events(hass)
    page = coordinator.intelligent_client.get_charging_sessions_page
    n = [0]

    async def paged(*_a, **_k):
        n[0] += 1
        return _page([_node(T0 - timedelta(days=1, hours=n[0] * 3))], True, f"c{n[0]}")

    page.side_effect = paged
    await _cycle(coordinator, freezer)
    assert coordinator.history.meta(DEV)["history_complete"] is False
    page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ())
    coordinator.intelligent_client.get_completed_dispatches.return_value = []
    await _cycle(coordinator, freezer, 31)
    page.side_effect = None
    page.return_value = _page([_node(T0 - timedelta(days=3))])
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert events == []
    assert coordinator.history.meta(DEV)["initialized"] is True


async def test_s2_and_s1_causes_are_kept_apart(coordinator, freezer, caplog) -> None:
    """
    protects=S2 en KT-CT-7899 puis S1 en erreur de validation : les deux causes sont conservées séparément, le compteur S2 ne compte pas l'échec S1, un changement de cause S1 est journalisé
    fails_when=la cause S1 remplace celle de S2, ou chaque échec S1 incrémente la série S2
    no_claim=erreurs simulées
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    s1 = coordinator.intelligent_client.get_completed_dispatches
    page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ("devices",))
    s1.side_effect = OctopusHistoryFieldDisabledError("v", ("KT-CT-1113",), ())
    with caplog.at_level("WARNING"):
        await _cycle(coordinator, freezer)
        diag = coordinator.history_diagnostics
        assert diag["s2_failures"][0]["codes"] == ["KT-CT-7899"]
        assert diag["s1_failures"][0]["codes"] == ["KT-CT-1113"]
        s1.side_effect = OctopusHistoryError("y", ("KT-CT-9999",), ())
        await _cycle(coordinator, freezer, 31)
    assert diag["s2_failures"][0]["codes"] == ["KT-CT-7899"]
    assert diag["s1_failures"][0]["codes"] == ["KT-CT-9999"]
    assert len([r for r in caplog.records if "history: paths=" in r.getMessage()]) == 2
    # S2 disabled afterwards: S1 failures must not feed the S2 failure series.
    coordinator._s2_disabled = True
    before = diag["s2_consecutive_failures"]
    await _cycle(coordinator, freezer, 31)
    assert diag["s2_consecutive_failures"] == before


async def test_two_devices_one_failing_logs_once_and_keeps_the_failure_visible(
    coordinator, freezer, caplog
) -> None:
    """
    protects=A échoue à chaque cycle, B réussit : un seul warning sur trois cycles, jamais de « retour à la normale », le diagnostic montre A en échec et B en S2, sans identifiant
    fails_when=B écrase l'état de A, ou le warning revient à chaque cycle
    no_claim=deux appareils simulés
    """
    coordinator.intelligent_client.get_devices.return_value = [
        _device(DEV),
        _device(DEV2),
    ]

    async def page(account, device_id, *a, **k):
        if device_id == DEV:
            raise OctopusHistoryError("x", ("KT-CT-7899",), ())
        return _page([_node(T0 - timedelta(hours=3))])

    coordinator.intelligent_client.get_charging_sessions_page.side_effect = page
    with caplog.at_level("INFO"):
        for minutes in (0, 31, 31):
            await _cycle(coordinator, freezer, minutes)
    assert len([r for r in caplog.records if "history: paths=" in r.getMessage()]) == 1
    assert "back to" not in caplog.text
    diag = coordinator.history_diagnostics
    assert diag["path"] == "mixed"
    assert diag["paths"] == {"none": 1, "s2_full": 1}
    assert diag["s2_failures"][0]["devices"] == 1
    assert DEV not in json.dumps(diag) and DEV2 not in json.dumps(diag)
    assert DEV not in caplog.text


async def test_bad_request_diagnostic_is_final_after_the_count(
    coordinator, freezer
) -> None:
    """
    protects=au cycle qui atteint le seuil de HTTP 400, le diagnostic montre déjà S2 désactivée avec sa raison et le compteur à jour ; la raison reste ensuite que S2 est ignorée
    fails_when=le diagnostic a une collecte de retard ou la cause est effacée quand S2 est ignorée
    no_claim=HTTP 400 simulé par l'exception dédiée
    """
    coordinator.intelligent_client.get_charging_sessions_page.side_effect = (
        OctopusHistoryBadRequestError("HTTP 400")
    )
    for _ in range(3):
        await _cycle(coordinator, freezer, 31)
    diag = coordinator.history_diagnostics
    assert diag["s2_disabled"] is True
    assert diag["s2_disabled_reason"] == "bad_request"
    assert diag["s2_bad_request_streak"] == 3
    await _cycle(coordinator, freezer, 31)
    assert diag["s2_disabled"] is True
    assert diag["s2_disabled_reason"] == "bad_request"
    assert diag["s2_failures"][0]["kind"] == "bad_request"


# --- Lot 2b, revue tour 2 ------------------------------------------------------


class _HttpResp(_Resp):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(None)
        self.status = status
        self.headers: dict[str, str] = {}
        self._text = text

    async def text(self) -> str:
        return self._text


async def test_http_400_body_is_never_logged_but_code_and_path_are_kept(
    hass, hass_storage, freezer, caplog
) -> None:
    """
    protects=vrai HTTP 400 sur S2 dont le corps reprend un numéro de compte : l'identifiant sentinelle est absent de TOUS les logs (toutes les tentatives), le code et le chemin sont conservés dans la cause
    fails_when=_async_execute journalise le corps (500 premiers caractères) d'un HTTP non 200 pour une requête d'historique
    no_claim=transport HTTP simulé ; les requêtes hors historique journalisent toujours le corps
    """
    secret = "A-55501234"
    body = json.dumps(
        {
            "errors": [
                {
                    "message": f"Cannot query field x on {secret}",
                    "path": ["devices", 0, "chargingSessions"],
                    "extensions": {"errorCode": "KT-CT-1234"},
                }
            ]
        }
    )

    def post(url, json=None, **_kw):
        query = json["query"]
        if "query devices" in query:
            return _Resp({"data": {"devices": [_device()]}})
        if "vehicleChargingPreferences" in query:
            return _Resp({"data": {"vehicleChargingPreferences": {}}})
        if "flexPlannedDispatches" in query:
            return _Resp({"data": {"flexPlannedDispatches": []}})
        return _HttpResp(400, body)

    coord, api = await _real_client_coordinator(hass, freezer, post)
    with caplog.at_level("DEBUG"):
        await coord.async_refresh()
        assert coord.last_update_success is True
        cause = coord.history_diagnostics["s2_failures"][0]
        assert cause["kind"] == "bad_request"
        assert cause["codes"] == ["KT-CT-1234"]
        assert cause["paths"] == ["devices.[].chargingSessions"]
    assert secret not in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING"):
        api._session.post = MagicMock(side_effect=lambda *a, **k: _HttpResp(400, body))
        with pytest.raises(OctopusConnectionError):
            await api.execute_with_auth("query x { y }")
    assert secret in caplog.text


async def test_quota_error_keeps_the_pause_without_the_raw_message(
    hass, hass_storage, freezer, caplog
) -> None:
    """
    protects=KT-CT-1199 en HTTP 200 sur S1/S2 avec un compte dans le message : pause active, collecte arrêtée, compte absent des logs et de l'exception
    fails_when=OctopusRateLimitError embarque le message brut et le warning de collecte l'affiche
    no_claim=transport simulé ; la requête hors historique garde son message
    """
    from custom_components.octopus_french.octopus_french import RATE_LIMIT_ERROR_CODE

    secret = "A-77712345"
    limited = {
        "errors": [
            {
                "message": f"Too many requests for {secret}",
                "extensions": {"errorCode": RATE_LIMIT_ERROR_CODE},
            }
        ]
    }

    def post(url, json=None, **_kw):
        query = json["query"]
        if "query devices" in query:
            return _Resp({"data": {"devices": [_device()]}})
        if "vehicleChargingPreferences" in query:
            return _Resp({"data": {"vehicleChargingPreferences": {}}})
        if "flexPlannedDispatches" in query:
            return _Resp({"data": {"flexPlannedDispatches": []}})
        return _Resp(limited)

    coord, api = await _real_client_coordinator(hass, freezer, post)
    with caplog.at_level("DEBUG"):
        await coord.async_refresh()
    assert coord.last_update_success is True
    assert api.pause_remaining > 0
    assert secret not in caplog.text
    assert coord.intelligent_client.api_client is api
    # Not S1: the whole collection stopped on the quota error.
    assert coord.history_diagnostics["path"] is None


async def test_first_s1_fallback_after_s2_import_announces_only_the_new_charge(
    hass, coordinator, freezer
) -> None:
    """
    protects=S2 (import terminé) -> S1 -> S2 : la charge démarrée après la couverture S2 déclenche exactement UN événement (depuis S1), la charge ancienne rapportée par S1 reste silencieuse, et le retour de S2 qui absorbe la session ne ré-émet pas
    fails_when=la notification de la nouvelle charge est perdue au premier repli, une ancienne charge est annoncée, ou S2 doublonne l'événement
    no_claim=sessions simulées ; la couverture S2 est son curseur de dernière collecte complète
    """
    events = _events(hass)
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.return_value = _page([_node(T0 - timedelta(days=2))])
    await _cycle(coordinator, freezer)  # S2 import complete at T0
    assert coordinator.history.meta(DEV)["initialized"] is True
    page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ())
    new_start = T0 + timedelta(minutes=5)
    coordinator.intelligent_client.get_completed_dispatches.return_value = [
        {
            "start": (T0 - timedelta(hours=5)).isoformat(),
            "end": (T0 - timedelta(hours=4)).isoformat(),
            "delta": "-3.0",
            "meta": None,
        },
        {
            "start": new_start.isoformat(),
            "end": (new_start + timedelta(minutes=15)).isoformat(),
            "delta": "-4.0",
            "meta": None,
        },
    ]
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 1
    assert events[0]["start"].startswith(new_start.strftime("%Y-%m-%dT%H:%M"))
    page.side_effect = None
    page.return_value = _page(
        [_node(T0 - timedelta(days=2)), _node(new_start, kind="SMART")]
    )
    await _cycle(coordinator, freezer, 31)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_cause_keeps_the_s2_mode_actually_tried(
    coordinator, freezer, caplog
) -> None:
    """
    protects=complexité en mode complet, puis KT-CT-7899 en mode réduit avec repli S1 : cause, warning et diagnostic indiquent s2_reduced pour la seconde, s2_full pour la première
    fails_when=le warning ou la cause d'un repli S1 ne distingue pas le mode S2 réellement tenté
    no_claim=erreurs simulées
    """
    page = coordinator.intelligent_client.get_charging_sessions_page
    page.side_effect = OctopusHistoryComplexityError("KT-CT-1188", ("KT-CT-1188",), ())
    with caplog.at_level("WARNING"):
        await _cycle(coordinator, freezer)
        assert coordinator.history_diagnostics["s2_failures"][0]["mode"] == "s2_full"
        page.side_effect = OctopusHistoryError("x", ("KT-CT-7899",), ())
        await _cycle(coordinator, freezer, 31)
    cause = coordinator.history_diagnostics["s2_failures"][0]
    assert cause["mode"] == "s2_reduced"
    assert cause["codes"] == ["KT-CT-7899"]
    assert coordinator.history_diagnostics["path"] == "s1"
    messages = [
        r.getMessage() for r in caplog.records if "history: paths=" in r.getMessage()
    ]
    assert "s2_full:complexity" in messages[0]
    assert "s2_reduced:error[KT-CT-7899]" in messages[-1]
