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

from custom_components.octopus_french.api.intelligent import (
    OctopusHistoryComplexityError,
    OctopusHistoryError,
)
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


# -- tour 1 de review ---------------------------------------------------------


def test_first_run_after_the_13th_counts_the_13th_not_the_12th(
    credit: CreditEstimate,
) -> None:
    """
    protects=(B1) installation le 14 : les sessions déjà observées du 13 comptent, celles du 12 non ; cumul_depuis reste 2026-12-13
    fails_when=la borne glisse à la date de démarrage et ignore le 13
    no_claim=le Store de l'historique contient déjà les sessions au démarrage
    """
    day14 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    old = _session("2026-12-12T10:00:00Z", "2026-12-12T11:00:00Z", 9.0)
    _fold(credit, [old, *DAY], now=day14)
    assert credit.attributes(day14)["kwh"] == 13.64
    assert credit.attributes(day14)["cumul_depuis"] == "2026-12-13"


def test_late_correction_after_archiving(credit: CreditEstimate) -> None:
    """
    protects=une session encore dans l'historique reste corrigeable (BOOST tardif) après le mois précédent ; sortie de l'historique = archivée sans doubler
    fails_when=le crédit global garde une session requalifiée BOOST, ou compte deux fois une session archivée
    no_claim=l'archive ne garde que kWh et nombre de sessions
    """
    dec = _session("2026-12-13T01:00:00Z", "2026-12-13T02:00:00Z", 10.0)
    _fold(credit, [dec])
    feb = datetime(2027, 2, 5, 12, tzinfo=UTC)
    _fold(credit, [dec], now=feb)
    assert credit.attributes(feb)["credit_estime_cumul_depuis_debut_eur"] == 0.8
    boost = {**dec, "type": "BOOST", "source": "charging_sessions"}
    _fold(credit, [boost], now=feb)
    assert credit.attributes(feb)["credit_estime_cumul_depuis_debut_eur"] == 0.0
    smart = {**boost, "type": "SMART"}
    _fold(credit, [smart], now=feb)
    assert credit.attributes(feb)["credit_estime_cumul_depuis_debut_eur"] == 0.8
    _fold(credit, [], now=feb)  # sortie de l'historique : archivée une fois
    assert credit.attributes(feb)["credit_estime_cumul_depuis_debut_eur"] == 0.8
    _fold(credit, [], now=feb + timedelta(hours=1))
    assert credit.attributes(feb)["credit_estime_cumul_depuis_debut_eur"] == 0.8


def test_mode_b_is_none_when_the_schedule_disappears(credit: CreditEstimate) -> None:
    """
    protects=planning HC disparu avec tarifs présents : variante B None (pas de prorata périmé), plat intact ; retour du planning = variante recalculée
    fails_when=la fraction HP précédente est réutilisée
    no_claim=les tarifs restent disponibles pendant la transition
    """
    _fold(credit, DAY)
    assert credit.attributes(NOW)["variante_mode_b_eur"] == 1.06
    _fold(credit, DAY, schedule=None)
    attrs = credit.attributes(NOW)
    assert attrs["variante_mode_b_eur"] is None
    assert attrs["kwh_hp"] is None
    assert credit.native_value(NOW) == 1.09
    _fold(credit, DAY)
    assert credit.attributes(NOW)["variante_mode_b_eur"] == 1.06


def test_late_balance_only_after_an_earlier_collection(credit: CreditEstimate) -> None:
    """
    protects=solde de départ marqué tardif seulement si une collecte antérieure au cycle courant existe
    fails_when=un solde disponible dès le premier cycle réussi est marqué tardif
    no_claim=l'ordre update puis note_collection est celui du coordinateur
    """
    _fold(credit, DAY)  # premier cycle : solde disponible
    credit.note_collection(NOW, True)
    assert credit.attributes(NOW)["solde_cagnotte_debut_cumul_tardif"] is False
    other = CreditEstimate(credit._store.hass, "late")
    _fold(other, DAY, balance=None)
    other.note_collection(NOW, True)
    _fold(other, DAY, now=NOW + timedelta(minutes=30), balance=42.0)
    attrs = other.attributes(NOW + timedelta(minutes=30))
    assert attrs["solde_cagnotte_debut_cumul"] == 42.0
    assert attrs["solde_cagnotte_debut_cumul_tardif"] is True


def test_no_first_success_uses_tracking_start(credit: CreditEstimate) -> None:
    """
    protects=aucune collecte réussie pendant 13 h de suivi : drapeau levé ; première réussite via S1 après ce délai : trou daté
    fails_when=la référence reste nulle et le drapeau faux
    no_claim=aucun rattrapage n'est inventé
    """
    _fold(credit, DAY)
    assert credit.attributes(NOW)["collecte_possible_trou"] is False
    later = NOW + timedelta(hours=13)
    assert credit.attributes(later)["collecte_possible_trou"] is True
    fresh = CreditEstimate(credit._store.hass, "fresh")
    _fold(fresh, DAY)
    fresh.note_collection(later, True, via_s1_only=True)
    assert fresh.attributes(later)["trou_detecte_le"] == later.isoformat()


async def test_failed_s2_attempt_does_not_hide_a_gap(
    hass: HomeAssistant, coordinator, freezer
) -> None:
    """
    protects=(B2) 13 h d'arrêt, S2 en erreur de complexité (pas de S1) puis S2 réduite en échec et repli S1 : la date de réussite n'avance qu'au succès effectif, le trou est détecté
    fails_when=le préfixe s2_ du chemin avance la date au premier échec et masque le trou
    no_claim=un seul véhicule ; S1 renvoie une liste vide
    """
    client = coordinator.intelligent_client
    await coordinator.async_refresh()
    first_ok = coordinator.credit.data["last_collect_ok_at"]
    assert first_ok is not None
    assert (
        coordinator.credit.attributes(dt_util.utcnow())["collecte_possible_trou"]
        is False
    )
    client.get_charging_sessions_page.side_effect = OctopusHistoryComplexityError(
        "x", ("KT-CT-1188",), ()
    )
    freezer.tick(timedelta(hours=13))
    await coordinator.async_refresh()
    assert coordinator.credit.data["last_collect_ok_at"] == first_ok
    client.get_charging_sessions_page.side_effect = OctopusHistoryError(
        "x", ("KT-CT-7899",), ()
    )
    freezer.tick(timedelta(minutes=31))
    await coordinator.async_refresh()
    attrs = coordinator.credit.attributes(dt_util.utcnow())
    assert attrs["collecte_possible_trou"] is True
    assert attrs["trou_detecte_le"] is not None
    assert coordinator.credit.data["last_collect_ok_at"] != first_ok


async def test_first_coordinator_cycle_balance_is_not_late(
    hass: HomeAssistant, coordinator
) -> None:
    """
    protects=premier cycle réussi avec solde disponible : solde_cagnotte_debut_cumul_tardif faux
    fails_when=note_collection avant update marque le solde tardif
    no_claim=solde simulé par le coordinateur principal
    """
    await coordinator.async_refresh()
    attrs = coordinator.credit.attributes(dt_util.utcnow())
    assert attrs["solde_cagnotte_debut_cumul"] == 40.0
    assert attrs["solde_cagnotte_debut_cumul_tardif"] is False


async def test_real_schedule_resolution_prorata(
    hass: HomeAssistant, coordinator, freezer
) -> None:
    """
    protects=le planning HC est résolu par resolve_hc_schedule (libellé compteur) et non simulé : session 06:00-08:00 locale, HC jusqu'à 07:30 -> 1,0 kWh HP sur 4 ; plages et sessions anonymisées
    fails_when=la lecture des plages réelles est faussée ou ignorée
    no_claim=libellé de compteur fabriqué, aucun appel API ; pas le planning du compte réel
    """
    del coordinator.hc_schedule  # utilise la vraie résolution
    coordinator.main_coordinator.data["supply_points"]["electricity"] = [
        {"prm": "P1", "offPeakLabel": "HC (23H30-7H30)"}
    ]
    node = _node(datetime(2026, 12, 13, 5, tzinfo=UTC), "4.0")
    node["end"] = datetime(2026, 12, 13, 7, tzinfo=UTC).isoformat()
    coordinator.intelligent_client.get_charging_sessions_page.return_value = {
        "nodes": [node],
        "has_next_page": False,
        "end_cursor": None,
    }
    await coordinator.async_refresh()
    attrs = coordinator.credit.attributes(dt_util.utcnow())
    assert attrs["kwh"] == 4.0
    assert attrs["kwh_hp"] == pytest.approx(1.0)
    assert attrs["kwh_hc"] == pytest.approx(3.0)


# -- tour 2 de review ---------------------------------------------------------


def test_s2_without_energy_never_erases_s1_kwh(credit: CreditEstimate) -> None:
    """
    protects=S1 2+3 kWh contigus ; une S2 englobante sans énergie (même début ou début plus tôt) garde 0,40 EUR ; une S2 avec énergie remplace ensuite par son total
    fails_when=la fiche du second créneau S1 disparaît avant qu'une énergie S2 exploitable arrive
    no_claim=l'historique absorbe le second créneau côté Store du lot 2, pas ici
    """
    a = _session("2026-12-13T01:00:00Z", "2026-12-13T02:00:00Z", 2.0)
    b = _session("2026-12-13T02:00:00Z", "2026-12-13T03:00:00Z", 3.0)
    _fold(credit, [a, b])
    assert credit.native_value(NOW) == 0.4
    same = _session(
        "2026-12-13T01:00:00Z",
        "2026-12-13T03:00:00Z",
        None,
        "SMART",
        "charging_sessions",
    )
    _fold(credit, [same])
    assert credit.native_value(NOW) == 0.4
    earlier = _session(
        "2026-12-13T00:30:00Z",
        "2026-12-13T03:00:00Z",
        None,
        "SMART",
        "charging_sessions",
    )
    _fold(credit, [earlier])
    assert credit.native_value(NOW) == 0.4
    total = {**same, "session_energy_kwh": 6.0}
    _fold(credit, [total])
    assert credit.native_value(NOW) == 0.48
    _fold(credit, [total, a])  # l'ancienne S1 contenue ne se recompte pas
    assert credit.native_value(NOW) == 0.48


def test_boost_straddling_the_tracking_start_reconciles_s1(
    credit: CreditEstimate,
) -> None:
    """
    protects=BOOST S2 démarrant le 12 (avant le suivi) et couvrant un créneau S1 du 13 déjà crédité : le créneau est retiré, 0 EUR
    fails_when=le filtre de date écarte le BOOST avant la réconciliation et laisse 0,24 EUR
    no_claim=le BOOST lui-même n'est jamais compté
    """
    s1 = _session("2026-12-12T23:00:00Z", "2026-12-12T23:30:00Z", 3.0)
    _fold(credit, [s1])
    assert credit.native_value(NOW) == 0.24
    boost = _session(
        "2026-12-12T22:45:00Z",
        "2026-12-12T23:45:00Z",
        9.0,
        "BOOST",
        "charging_sessions",
    )
    _fold(credit, [boost])
    assert credit.native_value(NOW) == 0.0
    _fold(credit, [s1])  # S1 rejouée : déjà décrite par le BOOST
    assert credit.native_value(NOW) == 0.0


def test_mode_b_none_without_schedule_even_for_an_empty_month(
    credit: CreditEstimate,
) -> None:
    """
    protects=planning absent + tarifs présents : variante B None (mois vide, mois de seuls BOOST), pas 0 EUR ; avec planning un mois vide donne 0
    fails_when=all([]) fait renvoyer 0 EUR sans planning
    no_claim=le plat reste 0,00 sur un mois vide
    """
    _fold(credit, [], schedule=None)
    assert credit.attributes(NOW)["variante_mode_b_eur"] is None
    assert credit.native_value(NOW) == 0.0
    boost = _session(
        "2026-12-13T01:00:00Z",
        "2026-12-13T02:00:00Z",
        5.0,
        "BOOST",
        "charging_sessions",
    )
    _fold(credit, [boost], schedule=None)
    assert credit.attributes(NOW)["variante_mode_b_eur"] is None
    _fold(credit, [boost], schedule=HC)
    assert credit.attributes(NOW)["variante_mode_b_eur"] == 0.0


async def test_partial_vehicle_coverage_does_not_advance_success(
    hass: HomeAssistant, coordinator, freezer
) -> None:
    """
    protects=deux véhicules, S2 réussit pour l'un et échoue pour l'autre (chemin none) après 13 h : la date de réussite n'avance pas
    fails_when=le chemin none du second véhicule est ignoré et la date avance
    no_claim=véhicule 2 sans identifiant réel (identifiant de test)
    """
    dev2 = "00000000-0000-0000-0000-00000000d002"
    client = coordinator.intelligent_client
    client.get_devices.return_value = [
        {"id": DEV, "name": "V", "status": {}, "preferences": {}},
        {"id": dev2, "name": "W", "status": {}, "preferences": {}},
    ]
    await coordinator.async_refresh()
    first_ok = coordinator.credit.data["last_collect_ok_at"]
    assert first_ok is not None
    good = client.get_charging_sessions_page.return_value

    async def partial(_account, device_id, *_args, **_kwargs):
        if device_id == dev2:
            raise OctopusHistoryError("x", ("KT-CT-7899",), ())
        return good

    client.get_charging_sessions_page.side_effect = partial
    freezer.tick(timedelta(hours=13))
    await coordinator.async_refresh()
    assert coordinator.credit.data["last_collect_ok_at"] == first_ok
    assert (
        coordinator.credit.attributes(dt_util.utcnow())["collecte_possible_trou"]
        is True
    )


async def test_incomplete_s2_page_does_not_advance_success(
    hass: HomeAssistant, coordinator, freezer
) -> None:
    """
    protects=S2 avec page suivante sans curseur (history_complete faux) : la date de réussite n'avance pas
    fails_when=une collecte S2 incomplète est validée
    no_claim=un seul véhicule
    """
    client = coordinator.intelligent_client
    await coordinator.async_refresh()
    first_ok = coordinator.credit.data["last_collect_ok_at"]
    client.get_charging_sessions_page.return_value = {
        "nodes": [],
        "has_next_page": True,
        "end_cursor": None,
    }
    freezer.tick(timedelta(hours=13))
    await coordinator.async_refresh()
    assert coordinator.history.meta(DEV)["history_complete"] is False
    assert coordinator.credit.data["last_collect_ok_at"] == first_ok


def test_daily_credit_by_paris_day_and_sums_to_the_month(
    credit: CreditEstimate,
) -> None:
    """Crédit par jour (heure de Paris) : somme = crédit du mois, recharge du jour J à part."""
    _fold(credit, DAY)
    # Session de 23:00Z le 12/12 = 00:00 Paris le 13/12 : tout le 13/12.
    sessions = [
        *DAY,
        _session("2026-12-14T10:00:00Z", "2026-12-14T11:00:00Z", 5.0),
    ]
    _fold(credit, sessions, now=NOW + timedelta(days=1))
    attrs = credit.attributes(NOW + timedelta(days=1))
    per_day = attrs["credit_par_jour"]
    assert per_day == {"2026-12-13": round(13.64 * 0.08, 4), "2026-12-14": 0.4}
    assert round(sum(per_day.values()), 2) == credit.native_value(
        NOW + timedelta(days=1)
    )
    # Une recharge à J n'est pas dans le crédit arrêté à J-1.
    assert round(sum(v for d, v in per_day.items() if d <= "2026-12-13"), 2) == round(
        13.64 * 0.08, 2
    )


def test_daily_credit_excludes_boost_and_other_months(credit: CreditEstimate) -> None:
    _fold(
        credit,
        [
            *DAY,
            _session("2026-12-13T14:00:00Z", "2026-12-13T15:00:00Z", 9.0, kind="BOOST"),
        ],
    )
    per_day = credit.attributes(NOW)["credit_par_jour"]
    assert per_day == {"2026-12-13": round(13.64 * 0.08, 4)}
    assert credit.daily_credit("2026-11") == {}
