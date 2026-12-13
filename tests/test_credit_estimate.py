"""Lot 4 : crédit cagnotte estimé (mode estimation) : cumul, dédoublonnage, mois, Store."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_french.const import DOMAIN
from custom_components.octopus_french.coordinator_intelligent import (
    OctopusIntelligentDataUpdateCoordinator,
)
from custom_components.octopus_french.credit_estimate import CreditEstimate
from custom_components.octopus_french.sensor import (
    OctopusIntelligentCreditEstimateSensor,
)

DEV = "00000000-0000-0000-0000-00000000d001"
NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
HC = {"ranges": [{"start": "22:00", "end": "06:00"}], "range_count": 1}
RATES = (0.2106, 0.1565)


def _session(
    start: str,
    end: str,
    kwh: Any,
    kind: str = "UNKNOWN",
    source: str = "completed_dispatches",
    device: str = DEV,
) -> dict[str, Any]:
    return {
        "device_id": device,
        "start": start,
        "end": end,
        "type": kind,
        "source": source,
        "session_energy_kwh": kwh,
    }


# Journée du 13/12 (heure de Paris = UTC+1) : 6 sessions, 13,64 kWh, dont 0,6 kWh
# à cheval sur 06:00 (moitié en HP).
DAY = [
    _session("2026-12-12T23:00:00Z", "2026-12-13T00:00:00Z", 3.26),
    _session("2026-12-13T00:00:00Z", "2026-12-13T01:00:00Z", 3.26),
    _session("2026-12-13T01:00:00Z", "2026-12-13T02:00:00Z", 3.26),
    _session("2026-12-13T02:00:00Z", "2026-12-13T03:00:00Z", 2.0),
    _session("2026-12-13T03:00:00Z", "2026-12-13T04:00:00Z", 1.26),
    _session("2026-12-13T04:30:00Z", "2026-12-13T05:30:00Z", 0.6),
]


@pytest.fixture
def credit(hass: HomeAssistant, hass_storage) -> CreditEstimate:
    return CreditEstimate(hass, "entry-credit")


def _fold(
    credit: CreditEstimate,
    sessions: list[dict[str, Any]],
    now: datetime = NOW,
    schedule: Any = HC,
    rates: Any = RATES,
    balance: Any = 40.0,
) -> None:
    credit.update(sessions, now, schedule, rates, balance)


def test_control_day_flat_and_mode_b(credit: CreditEstimate) -> None:
    """
    protects=6 sessions du 13/12 = 13,64 kWh -> 1,09 EUR plat ; mode B ~1,06 EUR avec un planning 22h-6h
    fails_when=le plat n'est pas 0,08 EUR/kWh, ou le prorata HP/HC ou les tarifs (lus, non codés en dur) sont faux
    no_claim=planning HC 22:00-06:00 de test, pas le planning réel du compte
    """
    _fold(credit, DAY)
    assert credit.native_value(NOW) == 1.09
    attrs = credit.attributes(NOW)
    assert attrs["kwh"] == 13.64
    assert attrs["nb_sessions"] == 6
    assert attrs["kwh_hp"] == pytest.approx(0.3)
    assert attrs["kwh_hc"] == pytest.approx(13.34)
    assert attrs["variante_mode_b_eur"] == 1.06
    assert attrs["tarif_hp_eur_kwh"] == 0.2106
    assert attrs["tarif_hc_eur_kwh"] == 0.1565
    assert attrs["regle_eur_par_kwh"] == 0.08
    assert attrs["cumul_depuis"] == "2026-12-13"
    assert "UNKNOWN" not in attrs["hypothese"] or "pilotées" in attrs["hypothese"]
    assert attrs["sessions_type_inconnu"] == 6


def test_replay_and_energy_change_never_double_credit(credit: CreditEstimate) -> None:
    """
    protects=rejeu x5 = même cumul ; une énergie qui évolue ajuste par delta ; S2 contenant une session S1 ne double pas
    fails_when=une session est comptée deux fois (rejeu, changement d'énergie, S1 puis S2)
    no_claim=la clé est (device, start) comme dans le Store de l'historique
    """
    for _ in range(5):
        _fold(credit, DAY)
    assert credit.native_value(NOW) == 1.09
    changed = [{**DAY[0], "session_energy_kwh": 5.26}, *DAY[1:]]
    _fold(credit, changed)
    assert credit.attributes(NOW)["kwh"] == 15.64  # +2.0 kWh : delta, pas de doublon
    s2 = _session(
        "2026-12-13T05:00:00Z",
        "2026-12-13T06:00:00Z",
        1.0,
        "SMART",
        "charging_sessions",
    )
    s1 = _session("2026-12-13T05:10:00Z", "2026-12-13T05:50:00Z", 0.7)
    _fold(credit, [s1])
    assert credit.attributes(NOW)["kwh"] == 16.34
    _fold(credit, [s2, s1])
    assert credit.attributes(NOW)["kwh"] == 16.64  # S1 remplacée par la S2 (1,0)
    _fold(credit, [s2, s1])
    assert credit.attributes(NOW)["kwh"] == 16.64


async def test_restart_keeps_the_cumul(
    hass: HomeAssistant, hass_storage, credit: CreditEstimate
) -> None:
    """
    protects=le cumul, la base de solde et cumul_depuis survivent à un redémarrage (Store) ; rejeu après redémarrage sans doublon
    fails_when=le rechargement repart de zéro, recrédite, ou change la date de début
    no_claim=Store simulé par hass_storage
    """
    _fold(credit, DAY)
    credit.note_collection(NOW, True)
    await credit.async_save()
    assert "octopus_french.credit_estimate.entry-credit" in hass_storage
    reloaded = CreditEstimate(hass, "entry-credit")
    await reloaded.async_load()
    later = NOW + timedelta(hours=3)
    _fold(reloaded, DAY, now=later, balance=41.0)
    assert reloaded.native_value(later) == 1.09
    attrs = reloaded.attributes(later)
    assert attrs["solde_cagnotte_debut_cumul"] == 40.0  # figé au premier démarrage
    assert attrs["solde_cagnotte_actuel"] == 41.0
    assert attrs["variation_reelle_eur"] == 1.0
    assert attrs["cumul_depuis"] == "2026-12-13"


def test_month_reset_and_previous_month(credit: CreditEstimate) -> None:
    """
    protects=reset au 1er (heure de Paris), mois précédent conservé (valeur, kWh, sessions) puis archivé dans le cumul total
    fails_when=le 31/12 à 23:30 UTC (= 00:30 le 1er à Paris) compte encore dans décembre, ou le mois précédent est perdu
    no_claim=cumul_depuis ne bouge pas au changement de mois
    """
    _fold(credit, DAY)
    new_year = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)  # 1er janvier à Paris
    _fold(credit, [], now=new_year)
    assert credit.native_value(new_year) == 0.0
    attrs = credit.attributes(new_year)
    assert attrs["mois"] == "2027-01"
    assert attrs["mois_precedent"] == {
        "mois": "2026-12",
        "credit_eur": 1.09,
        "variante_mode_b_eur": 1.06,
        "kwh": 13.64,
        "nb_sessions": 6,
    }
    jan = _session("2027-01-01T02:00:00Z", "2027-01-01T03:00:00Z", 10.0)
    _fold(credit, [jan], now=new_year + timedelta(hours=4))
    assert credit.native_value(new_year + timedelta(hours=4)) == 0.8
    march = datetime(2027, 2, 5, 12, tzinfo=UTC)
    _fold(credit, [], now=march)  # décembre sort des mois gardés : archivé
    assert credit.attributes(march)["credit_estime_cumul_depuis_debut_eur"] == 1.89


def test_boost_excluded_when_identified(credit: CreditEstimate) -> None:
    """
    protects=UNKNOWN compté (S2 en panne) ; une session identifiée BOOST est exclue, même si elle avait été comptée avant
    fails_when=un BOOST est crédité, ou l'exclusion n'est pas réversible au prochain passage
    no_claim=un type SMART identifié est compté comme UNKNOWN
    """
    s = _session("2026-12-13T01:00:00Z", "2026-12-13T02:00:00Z", 10.0)
    _fold(credit, [s])
    assert credit.native_value(NOW) == 0.8
    _fold(credit, [{**s, "type": "BOOST", "source": "charging_sessions"}])
    assert credit.native_value(NOW) == 0.0
    attrs = credit.attributes(NOW)
    assert attrs["nb_sessions"] == 0
    assert attrs["sessions_boost_exclues"] == 1


def test_missing_values_and_no_schedule_keep_flat(credit: CreditEstimate) -> None:
    """
    protects=énergie absente/invalide ignorée ; sans planning HC ou sans tarifs, variante B None et plat intact ; solde absent -> variation None
    fails_when=une valeur absente lève, compte 0 par défaut, ou casse le plat
    no_claim=les valeurs unavailable du solde et des tarifs sont modélisées par None
    """
    bad = [
        _session("2026-12-13T01:00:00Z", "2026-12-13T02:00:00Z", None),
        _session("2026-12-13T03:00:00Z", "2026-12-13T04:00:00Z", "unavailable"),
        _session("2026-12-13T05:00:00Z", "2026-12-13T06:00:00Z", -1.0),
        {"device_id": DEV, "start": "pas une date", "end": None},
    ]
    _fold(credit, bad + DAY[:2], schedule=None, rates=None, balance=None)
    attrs = credit.attributes(NOW)
    assert credit.native_value(NOW) == round(6.52 * 0.08, 2)
    assert attrs["variante_mode_b_eur"] is None
    assert attrs["kwh_hp"] is None
    assert attrs["solde_cagnotte_debut_cumul"] is None
    assert attrs["variation_reelle_eur"] is None
    _fold(credit, [], schedule=HC, rates=None, balance=40.0)
    assert credit.attributes(NOW)["variante_mode_b_eur"] is None  # tarifs absents
    assert credit.attributes(NOW)["solde_cagnotte_debut_cumul_tardif"] is False


def test_nothing_before_first_observation(credit: CreditEstimate) -> None:
    """
    protects=pas de rattrapage avant le 13/12 ; avant la première observation le capteur est inconnu (None)
    fails_when=une session du 12/12 (heure de Paris) est comptée
    no_claim=la date de début est une constante (2026-12-13)
    """
    assert credit.native_value(NOW) is None
    old = _session("2026-12-12T10:00:00Z", "2026-12-12T11:00:00Z", 9.0)
    _fold(credit, [old])
    assert credit.native_value(NOW) == 0.0


def test_collection_gap_flag(credit: CreditEstimate) -> None:
    """
    protects=trou possible si S1 seul sert après plus de 12 h de silence ; pas de trou en S2 ; trou en cours si la dernière collecte est trop ancienne
    fails_when=un silence de 30 min lève le drapeau, ou 13 h de silence en S1 ne le lève pas
    no_claim=aucun rattrapage n'est inventé : le drapeau est informatif
    """
    _fold(credit, DAY)
    credit.note_collection(NOW, True, via_s1_only=True)
    credit.note_collection(NOW + timedelta(minutes=30), True, via_s1_only=True)
    assert (
        credit.attributes(NOW + timedelta(minutes=30))["collecte_possible_trou"]
        is False
    )
    credit.note_collection(NOW + timedelta(hours=14), True, via_s1_only=False)
    assert credit.attributes(NOW + timedelta(hours=14))["trou_detecte_le"] is None
    later = NOW + timedelta(hours=30)
    credit.note_collection(later, True, via_s1_only=True)
    attrs = credit.attributes(later)
    assert attrs["collecte_possible_trou"] is True
    assert attrs["trou_detecte_le"] == later.isoformat()
    assert attrs["derniere_collecte_reussie"] == later.isoformat()
    stale = later + timedelta(hours=13)
    fresh = CreditEstimate(credit._store.hass, "other")
    fresh.data["last_collect_ok_at"] = later.isoformat()
    assert fresh.attributes(stale)["collecte_possible_trou"] is True


# -- coordinateur + capteur ---------------------------------------------------


def _node(start: datetime, kwh: str, kind: str = "SMART") -> dict[str, Any]:
    return {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
        "type": kind,
        "energyAdded": {"value": kwh, "unit": "KILOWATT_HOURS"},
        "dispatches": [],
    }


@pytest.fixture
def coordinator(
    hass: HomeAssistant, hass_storage, freezer: FrozenDateTimeFactory
) -> OctopusIntelligentDataUpdateCoordinator:
    freezer.move_to(NOW)
    entry = MockConfigEntry(domain=DOMAIN, data={}, entry_id="entry-test")
    entry.add_to_hass(hass)
    api = MagicMock()
    api.async_should_skip_cycle = AsyncMock(return_value=False)
    main = SimpleNamespace(
        data={
            "supply_points": {"electricity": [{"prm": "P1"}]},
            "agreements": [
                {
                    "prm": "P1",
                    "is_active": True,
                    "tariffs": {
                        "consumption": {
                            "heures_pleines": {"price_ttc": 0.2106},
                            "heures_creuses": {"price_ttc": 0.1565},
                        }
                    },
                }
            ],
            "ledgers": {"POT_LEDGER": {"balance": 4000}},
        }
    )
    coord = OctopusIntelligentDataUpdateCoordinator(hass, api, "A-TEST", entry, main)
    coord._monotonic = lambda: dt_util.utcnow().timestamp()
    coord.hc_schedule = lambda: HC
    client = MagicMock()
    client.get_devices = AsyncMock(
        return_value=[{"id": DEV, "name": "V", "status": {}, "preferences": {}}]
    )
    client.get_vehicle_charging_preferences = AsyncMock(return_value={})
    client.get_flex_planned_dispatches = AsyncMock(return_value=[])
    nodes = [
        _node(datetime(2026, 12, 13, 2, tzinfo=UTC), "3.0"),
        _node(datetime(2026, 12, 13, 4, tzinfo=UTC), "2.0"),
    ]
    client.get_charging_sessions_page = AsyncMock(
        return_value={"nodes": nodes, "has_next_page": False, "end_cursor": None}
    )
    client.get_completed_dispatches = AsyncMock(return_value=[])
    coord.intelligent_client = client
    return coord


async def test_coordinator_feeds_the_sensor_without_identifiers(
    hass: HomeAssistant, coordinator, freezer
) -> None:
    """
    protects=un cycle réel alimente le capteur (5 kWh -> 0,40 EUR, tarifs et solde lus de l'intégration) ; aucun identifiant dans les attributs ; unique_id stable
    fails_when=le capteur reste vide après collecte, expose un device_id/numéro de compte, ou son unique_id change
    no_claim=l'entity_id dépend de la langue de l'instance (nom traduit)
    """
    await coordinator.async_refresh()
    sensor = OctopusIntelligentCreditEstimateSensor(coordinator, "A-TEST")
    assert sensor.native_value == 0.4
    assert sensor.unique_id == "octopus_french_A-TEST_credit_estimate"
    assert sensor.state_class == "total"
    assert sensor.native_unit_of_measurement == "€"
    attrs = sensor.extra_state_attributes
    assert attrs["kwh"] == 5.0
    assert attrs["solde_cagnotte_debut_cumul"] == 40.0
    assert attrs["tarif_hp_eur_kwh"] == 0.2106
    assert attrs["derniere_collecte_reussie"] is not None
    assert attrs["collecte_possible_trou"] is False
    blob = json.dumps(attrs, default=str)
    assert DEV not in blob
    assert "A-TEST" not in blob
    freezer.tick(timedelta(minutes=31))
    await coordinator.async_refresh()
    assert sensor.native_value == 0.4  # rejeu : pas de double crédit


async def test_credit_failure_never_fails_the_cycle(coordinator) -> None:
    """
    protects=une erreur du calcul de crédit n'échoue pas le cycle de l'historique
    fails_when=l'exception remonte et le cycle passe en échec
    no_claim=l'erreur simulée est un TypeError dans update
    """

    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise TypeError("boom")

    coordinator.credit.update = boom  # type: ignore[method-assign]
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
