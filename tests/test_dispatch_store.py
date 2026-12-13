"""Lot 2 : modèle de session, crédit monotone, prorata hors HC, totaux, purge."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.octopus_french.dispatch_store import (
    DispatchHistory,
    compute_piloted,
    normalise_charging_session,
    normalise_completed_dispatch,
    outside_hc_fraction,
    parse_utc,
)

DEV = "00000000-0000-0000-0000-00000000d001"
NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
HC = {"ranges": [{"start": "22:00", "end": "06:00"}], "range_count": 1}


def node(
    start: str,
    end: str,
    kind: str = "SMART",
    kwh: Any = "10.0",
    dispatches: list | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Nœud S2 minimal (schéma public)."""
    return {
        "start": start,
        "end": end,
        "type": kind,
        "energyAdded": {"value": kwh, "unit": "KILOWATT_HOURS"}
        if kwh is not None
        else None,
        "dispatches": dispatches or [],
        **extra,
    }


def disp(start: str, end: str, kwh: Any, kind: str = "SMART") -> dict[str, Any]:
    """Dispatch S2/S3."""
    return {"start": start, "end": end, "type": kind, "energyAddedKwh": kwh}


@pytest.fixture
def history(hass: HomeAssistant, hass_storage) -> DispatchHistory:
    """Historique sur Store simulé (aucun fichier réel)."""
    return DispatchHistory(hass, "entry-test")


def s2(n: dict[str, Any], now: datetime = NOW) -> dict[str, Any]:
    """Normalise un nœud S2 (échoue si le nœud est inexploitable)."""
    session = normalise_charging_session(n, DEV, now)
    assert session is not None
    return session


async def reload(hass: HomeAssistant, history: DispatchHistory) -> DispatchHistory:
    """Sauvegarde puis recharge l'historique, comme un rechargement d'entrée."""
    await history.async_save()
    fresh = DispatchHistory(hass, "entry-test")
    await fresh.async_load()
    return fresh


A, B = "2026-12-12T13:00:00+00:00", "2026-12-12T15:00:00+00:00"


async def test_monotonic_credit_survives_reload(hass, history) -> None:
    """
    protects=6,5 -> 6 -> 6,5 kWh avec rechargement donne un cumul de 6,5 et overcredited 0,5 à l'étape 2 (CA10)
    fails_when=la baisse est retranchée, ou le remontée est recomptée (cumul 7 ou 13)
    no_claim=Store simulé en mémoire ; pas de lecture disque réelle
    """
    history.ingest([s2(node(A, B, kwh="6.5"))], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 6.5
    history = await reload(hass, history)
    history.ingest([s2(node(A, B, kwh="6.0"))], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 6.5
    assert history.overcredited_kwh(DEV) == pytest.approx(0.5)
    history = await reload(hass, history)
    history.ingest([s2(node(A, B, kwh="6.5"))], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 6.5
    assert history.overcredited_kwh(DEV) == 0


async def test_session_then_dispatch_detail_counts_once(hass, history) -> None:
    """
    protects=session de 10 kWh puis la même avec dispatches 4 + 6 : cumul final 10 (CA11)
    fails_when=le détail s'ajoute à la session (cumul 20) : double comptage
    no_claim=n'établit pas que l'API publie dans cet ordre
    """
    history.ingest([s2(node(A, B, kwh="10.0"))], NOW, None)
    history = await reload(hass, history)
    detail = [
        disp(A, "2026-12-12T13:40:00+00:00", "4.0"),
        disp("2026-12-12T14:00:00+00:00", B, "6.0"),
    ]
    history.ingest([s2(node(A, B, kwh="10.0", dispatches=detail))], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 10.0
    session = history.device_sessions(DEV)[0]
    assert session["smart_kwh"] == 10.0
    assert len(session["piloted"]) == 2


async def test_replay_changes_nothing_and_reports_no_new_key(history) -> None:
    """
    protects=rejouer la même réponse ne crédite rien et ne rend aucune nouvelle clé (CA9)
    fails_when=un rejeu double le cumul ou recrée une session
    no_claim=ne couvre pas l'émission réelle d'événements (voir test_dispatch_history)
    """
    batch = [s2(node(A, B))]
    assert len(history.ingest(batch, NOW, None)) == 1
    for _ in range(5):
        assert history.ingest(batch, NOW, None) == []
    assert history.totals(DEV)["smart_kwh"] == 10.0
    assert len(history.data["sessions"]) == 1


@pytest.mark.parametrize(
    ("delta", "energy"), [("-7.25", 7.25), ("2", None), (None, None), ("x", None)]
)
async def test_s1_signed_delta_without_corroboration_credits_nothing(
    history, delta, energy
) -> None:
    """
    protects=S1 : delta signé conservé, session UNKNOWN, énergie = -delta si négatif, aucun crédit (CA12)
    fails_when=un delta positif ou null devient une énergie, ou une session UNKNOWN crédite
    no_claim=la convention de signe vient de la doc publique, pas d'une réponse réelle
    """
    item = {
        "start": "2026-12-12T20:00:00+00:00",
        "end": "2026-12-12T22:00:00+00:00",
        "delta": delta,
    }
    session = normalise_completed_dispatch(item, DEV, NOW)
    assert session is not None
    history.ingest([session], NOW, None)
    stored = history.device_sessions(DEV)[0]
    assert stored["type"] == "UNKNOWN"
    assert stored["session_energy_kwh"] == energy
    assert stored["delta_kwh"] == (float(delta) if delta in {"-7.25", "2"} else None)
    assert history.totals(DEV) == {"smart_kwh": 0.0, "smart_outside_hc_kwh": 0.0}


S1_ITEM = {
    "start": "2026-12-12T20:00:00+00:00",
    "end": "2026-12-12T22:00:00+00:00",
    "delta": "-7.25",
}
S1_WINDOW = {
    "start": "2026-12-12T19:55:00+00:00",
    "end": "2026-12-12T22:05:00+00:00",
    "type": "SMART",
}


async def test_s1_corroborated_by_smart_window_is_credited(history) -> None:
    """
    protects=S1 recouvert par une fenêtre S3 SMART mémorisée : SMART, cumul +7,25 (CA13)
    fails_when=la session reste UNKNOWN, ou un BOOST qui la recouvre est ignoré
    no_claim=la corroboration suppose que la fenêtre annoncée est la charge réelle
    """
    history.update_windows(DEV, [S1_WINDOW], NOW)
    history.ingest([normalise_completed_dispatch(S1_ITEM, DEV, NOW)], NOW, None)
    assert history.device_sessions(DEV)[0]["type"] == "SMART"
    assert history.totals(DEV)["smart_kwh"] == 7.25


async def test_s1_with_overlapping_boost_window_stays_unknown(history) -> None:
    """
    protects=une fenêtre BOOST qui recouvre un S1 empêche sa requalification
    fails_when=le S1 est crédité malgré un boost
    no_claim=n'établit pas que le boost a réellement eu lieu
    """
    boost = {**S1_WINDOW, "type": "BOOST", "start": "2026-12-12T21:00:00+00:00"}
    history.update_windows(DEV, [S1_WINDOW, boost], NOW)
    history.ingest([normalise_completed_dispatch(S1_ITEM, DEV, NOW)], NOW, None)
    assert history.device_sessions(DEV)[0]["type"] == "UNKNOWN"
    assert history.totals(DEV)["smart_kwh"] == 0.0


@pytest.mark.parametrize("confirmed", ["SMART", "BOOST"])
async def test_s2_absorbs_s1_without_double_count(history, confirmed) -> None:
    """
    protects=S1 non corroboré puis confirmé par S2 : crédité une fois (SMART) ou jamais (BOOST), source charging_sessions (CA13)
    fails_when=la session S1 reste en double ou le cumul compte 14,5
    no_claim=l'inclusion d'intervalle est le seul critère d'absorption
    """
    history.ingest([normalise_completed_dispatch(S1_ITEM, DEV, NOW)], NOW, None)
    history.ingest(
        [
            s2(
                node(
                    "2026-12-12T19:50:00+00:00",
                    "2026-12-12T22:10:00+00:00",
                    confirmed,
                    "7.25",
                )
            )
        ],
        NOW,
        None,
    )
    sessions = history.device_sessions(DEV)
    assert [(s["type"], s["source"]) for s in sessions] == [
        (confirmed, "charging_sessions")
    ]
    assert history.totals(DEV)["smart_kwh"] == (7.25 if confirmed == "SMART" else 0.0)


async def test_s2_after_corroborated_s1_adds_nothing(history) -> None:
    """
    protects=S1 déjà crédité 7,25 puis S2 SMART de 7,25 : le crédit est reporté, +0
    fails_when=le crédit S1 est perdu à l'absorption et recompté
    no_claim=montants identiques supposés
    """
    history.update_windows(DEV, [S1_WINDOW], NOW)
    history.ingest([normalise_completed_dispatch(S1_ITEM, DEV, NOW)], NOW, None)
    history.ingest(
        [
            s2(
                node(
                    "2026-12-12T19:50:00+00:00",
                    "2026-12-12T22:10:00+00:00",
                    "SMART",
                    "7.25",
                )
            )
        ],
        NOW,
        None,
    )
    assert history.totals(DEV)["smart_kwh"] == 7.25
    assert len(history.data["sessions"]) == 1


async def test_s1_not_stored_when_a_s2_session_contains_it(history) -> None:
    """
    protects=un S1 contenu dans une S2 existante n'est pas (re)stocké
    fails_when=le S1 recrée une session doublon après la S2
    no_claim=ne couvre pas un recouvrement partiel
    """
    history.ingest(
        [
            s2(
                node(
                    "2026-12-12T19:50:00+00:00",
                    "2026-12-12T22:10:00+00:00",
                    "BOOST",
                    "7.25",
                )
            )
        ],
        NOW,
        None,
    )
    history.update_windows(DEV, [S1_WINDOW], NOW)
    history.ingest([normalise_completed_dispatch(S1_ITEM, DEV, NOW)], NOW, None)
    assert len(history.data["sessions"]) == 1
    assert history.totals(DEV)["smart_kwh"] == 0.0


async def test_cost_stays_on_session_and_problems_are_typed(history) -> None:
    """
    protects=coût 150 centimes EUR sur la session seule ; troncature DISCONNECTED typée (CA14, CA15)
    fails_when=un coût est ventilé sur un dispatch, ou le type de problème est perdu
    no_claim=les sous-champs Money/Energy viennent de la doc publique relue par la revue
    """
    n = node(
        A,
        B,
        dispatches=[
            disp(A, "2026-12-12T13:40:00+00:00", "4"),
            disp("2026-12-12T14:00:00+00:00", B, "6"),
        ],
        cost={
            "amountAsMinorUnits": 150,
            "currencyDetails": {"iso4217CurrencyCode": "EUR"},
        },
        problems=[{"truncationCause": "DISCONNECTED"}, {}, None],
    )
    session = s2(n)
    assert (session["cost_minor_units"], session["cost_currency"]) == (150, "EUR")
    assert all(
        "cost" not in d and "cost_minor_units" not in d for d in session["dispatches"]
    )
    assert session["problems"] == [{"kind": "truncation", "cause": "DISCONNECTED"}]


async def test_session_without_dispatch_energy_falls_back_to_session_level(
    history,
) -> None:
    """
    protects=énergie à un seul niveau : dispatch SMART sans énergie -> énergie de session
    fails_when=la somme partielle des dispatches est utilisée
    no_claim=n'établit pas la fiabilité de l'énergie de session
    """
    n = node(A, B, kwh="9.0", dispatches=[disp(A, B, None)])
    history.ingest([s2(n)], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 9.0


async def test_smart_session_with_unknown_energy_credits_nothing_and_blanks_month(
    history,
) -> None:
    """
    protects=énergie SMART inconnue : aucun crédit inventé, total du mois null
    fails_when=une énergie absente est lue comme 0 et le mois affiche une valeur partielle
    no_claim=ne dit pas si Kraken omet réellement energyAdded
    """
    history.ingest(
        [
            s2(node(A, B, kwh=None)),
            s2(node("2026-12-10T13:00:00+00:00", "2026-12-10T14:00:00+00:00", kwh="3")),
        ],
        NOW,
        None,
    )
    assert history.totals(DEV)["smart_kwh"] == 3.0
    history.record_coverage(DEV, datetime(2026, 10, 31, tzinfo=UTC), NOW)
    totals = history.monthly_totals(DEV, NOW, True)
    assert totals["smart_kwh_current_month"] is None
    assert totals["smart_kwh_previous_month"] == 0.0


async def test_boost_requalified_session_keeps_credit_and_is_overcredited(
    history,
) -> None:
    """
    protects=session SMART créditée puis requalifiée BOOST : crédit gardé, overcredited augmente
    fails_when=le crédit est retranché ou l'écart n'est pas visible
    no_claim=cas rare supposé
    """
    history.ingest([s2(node(A, B, "SMART", "6"))], NOW, None)
    history.ingest([s2(node(A, B, "BOOST", "6"))], NOW, None)
    assert history.totals(DEV)["smart_kwh"] == 6.0
    assert history.overcredited_kwh(DEV) == 6.0
    assert history.device_sessions(DEV)[0]["type"] == "BOOST"


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "x",
        3,
        [],
        {},
        {"start": "x", "end": "y"},
        {"start": A},
        node(B, A),
        node(A, "2026-12-14T00:00:00+00:00"),
    ],
    ids=[
        "none",
        "str",
        "int",
        "list",
        "empty",
        "unparsable",
        "no-end",
        "end-before-start",
        "future-end",
    ],
)
async def test_malformed_or_unfinished_nodes_are_skipped(bad) -> None:
    """
    protects=éléments nuls ou mal formés et session non terminée ignorés, sans exception
    fails_when=un nœud None lève, ou une session dont end est futur est stockée
    no_claim=n'indique pas la fréquence de ces cas dans l'API réelle
    """
    assert normalise_charging_session(bad, DEV, NOW) is None
    assert normalise_completed_dispatch(bad, DEV, NOW) is None


async def test_nonfinite_numbers_are_not_energy() -> None:
    """
    protects=NaN, infini et booléens ne deviennent jamais une énergie
    fails_when=un NaN entre dans les cumuls
    no_claim=Decimal en chaîne uniquement
    """
    session = normalise_charging_session(node(A, B, kwh="NaN"), DEV, NOW)
    assert session is not None
    assert session["session_energy_kwh"] is None
    flag = node(A, B)
    flag["energyAdded"] = {"value": True, "unit": "KILOWATT_HOURS"}
    other = normalise_charging_session(flag, DEV, NOW)
    assert other is not None
    assert other["session_energy_kwh"] is None


def _fraction(start: str, end: str) -> float:
    return outside_hc_fraction(parse_utc(start), parse_utc(end), HC)


def test_outside_hc_prorata_example_and_end_change(history) -> None:
    """
    protects=21:00-23:00 locale, 10 kWh, HC dès 22:00 : hors HC 5,0 ; end 22:30 : 6,67 et crédit +1,67 (CA18)
    fails_when=le prorata est mal calculé ou le crédit hors HC ne suit pas le changement d'end
    no_claim=puissance supposée constante
    """
    start = "2026-12-12T20:00:00+00:00"  # 21:00 locale (CET)
    history.ingest(
        [s2(node(start, "2026-12-12T22:00:00+00:00", "SMART", "10"))], NOW, HC
    )
    assert history.totals(DEV)["smart_outside_hc_kwh"] == pytest.approx(5.0)
    history.ingest(
        [s2(node(start, "2026-12-12T21:30:00+00:00", "SMART", "10"))], NOW, HC
    )
    session = history.device_sessions(DEV)[0]
    assert session["smart_outside_hc_kwh"] == pytest.approx(6.6667, abs=1e-3)
    assert history.totals(DEV)["smart_outside_hc_kwh"] == pytest.approx(
        6.6667, abs=1e-3
    )


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (
            "2026-12-12T21:00:00+00:00",
            "2026-12-12T23:00:00+00:00",
            0.0,
        ),  # 22h-00h locale
        ("2026-12-12T08:00:00+00:00", "2026-12-12T10:00:00+00:00", 1.0),  # 9h-11h
        ("2026-12-12T22:30:00+00:00", "2026-12-13T00:30:00+00:00", 0.0),  # minuit
        (
            "2026-12-12T04:00:00+00:00",
            "2026-12-12T07:00:00+00:00",
            2 / 3,
        ),  # 5h-8h locale
        # changement d'heure (29/03/2026 02:00 -> 03:00) : 01:00 CET -> 05:00 CEST, tout en HC
        ("2026-03-29T00:00:00+00:00", "2026-03-29T03:00:00+00:00", 0.0),
        # 05:00 CEST -> 07:00 CEST : HC jusqu'à 06:00 CEST (04:00Z) : 1 h sur 2
        ("2026-03-29T03:00:00+00:00", "2026-03-29T05:00:00+00:00", 0.5),
    ],
    ids=["hc", "peak", "midnight", "straddle", "dst-all-hc", "dst-straddle"],
)
def test_outside_hc_fraction_cases(start, end, expected) -> None:
    """
    protects=intervalle entièrement en HC / hors HC / à cheval, minuit et changement d'heure (section 5)
    fails_when=le prorata ignore le fuseau local, minuit ou le changement d'heure
    no_claim=planning HC fixe 22h-6h ; Tempo et plannings multiples non testés ici
    """
    assert _fraction(start, end) == pytest.approx(expected)


def test_outside_hc_zero_length_interval() -> None:
    """
    protects=un dispatch de durée nulle ne divise pas par zéro
    fails_when=ZeroDivisionError
    no_claim=classe l'instant, sans énergie réelle
    """
    assert _fraction("2026-12-12T20:00:00+00:00", "2026-12-12T20:00:00+00:00") == 1.0


def test_outside_hc_unavailable_without_schedule() -> None:
    """
    protects=sans planning HC, la valeur hors HC est null (jamais inventée)
    fails_when=0 est affiché comme si tout était en HC
    no_claim=un seul PRM requis, décidé par le coordinateur
    """
    session = {
        "type": "SMART",
        "start": A,
        "end": B,
        "session_energy_kwh": 5.0,
        "dispatches": [],
    }
    compute_piloted(session, None)
    assert session["smart_kwh"] == 5.0
    assert session["smart_outside_hc_kwh"] is None


async def test_monthly_totals_use_charge_month_not_publication(history) -> None:
    """
    protects=dispatch du 31 à 23:30 locale publié le 1er : mois précédent (CA17)
    fails_when=le total suit la date de publication ou l'heure UTC
    no_claim=mois locaux Europe/Paris
    """
    first_of_month = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    n = node(
        "2026-11-30T22:30:00+00:00", "2026-11-30T23:30:00+00:00", "SMART", "4"
    )  # 23:30 locale le 30/11
    history.ingest([s2(n, first_of_month)], first_of_month, None)
    # 31/12 23:30 locale = 22:30Z : on vérifie aussi le cas décembre -> janvier
    jan = datetime(2027, 1, 1, 8, 0, tzinfo=UTC)
    n2 = node("2026-12-31T22:30:00+00:00", "2026-12-31T23:30:00+00:00", "SMART", "5")
    history.ingest([s2(n2, jan)], jan, None)
    history.record_coverage(DEV, datetime(2026, 10, 31, tzinfo=UTC), jan)
    totals = history.monthly_totals(DEV, jan, False)
    assert totals["smart_kwh_previous_month"] == 5.0
    assert totals["smart_kwh_current_month"] == 0.0
    assert totals["smart_outside_hc_kwh_previous_month"] is None  # prorata indisponible


async def test_incomplete_history_blanks_month_totals(history) -> None:
    """
    protects=history_complete faux : totaux mensuels null
    fails_when=un total partiel est affiché comme complet
    no_claim=granularité : tout l'historique, pas mois par mois
    """
    history.ingest([s2(node(A, B))], NOW, None)
    history.meta(DEV)["history_complete"] = False
    totals = history.monthly_totals(DEV, NOW, True)
    assert totals["smart_kwh_current_month"] is None
    assert totals["smart_kwh_previous_month"] is None


async def test_purge_drops_oldest_and_keeps_cumuls(history) -> None:
    """
    protects=2 001 sessions : la plus ancienne est supprimée, les cumuls ne changent pas ; les sessions de plus de 400 jours aussi (CA23)
    fails_when=la purge retranche des cumuls ou garde plus de 2 000 sessions
    no_claim=sessions synthétiques d'une minute
    """
    from datetime import timedelta

    base = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
    sessions = [
        s2(
            node(
                (base - timedelta(minutes=2 * i + 1)).isoformat(),
                (base - timedelta(minutes=2 * i)).isoformat(),
                "SMART",
                "1",
            )
        )
        for i in range(2001)
    ]
    history.ingest(sessions, NOW, None)
    total_before = history.totals(DEV)["smart_kwh"]
    oldest = min(history.data["sessions"].values(), key=lambda s: s["start"])["start"]
    history.purge(NOW)
    assert len(history.data["sessions"]) == 2000
    assert oldest not in {s["start"] for s in history.data["sessions"].values()}
    assert history.totals(DEV)["smart_kwh"] == total_before == 2001.0
    old = s2(node("2025-01-01T00:00:00+00:00", "2025-01-01T01:00:00+00:00"))
    history.ingest([old], NOW, None)
    history.purge(NOW)
    assert len(history.data["sessions"]) == 2000


async def test_unreadable_store_starts_empty(hass, hass_storage) -> None:
    """
    protects=un fichier Store mal formé démarre à vide sans exception ni donnée inventée
    fails_when=load lève ou garde une structure invalide
    no_claim=ne couvre pas la migration de version
    """
    hass_storage["octopus_french.dispatches.entry-test"] = {
        "version": 1,
        "key": "octopus_french.dispatches.entry-test",
        "data": {"sessions": ["not", "a", "dict"]},
    }
    fresh = DispatchHistory(hass, "entry-test")
    await fresh.async_load()
    assert fresh.data["sessions"] == {}


# --- Revue PR #3 : couverture par mois --------------------------------------------


async def test_month_without_coverage_is_null_never_zero(history) -> None:
    """
    protects=un Store vide ou jamais collecté publie null pour les deux mois, jamais 0 kWh
    fails_when=l'absence de couverture est lue comme « complet » et affiche 0
    no_claim=n'établit pas la profondeur réellement servie par l'API
    """
    totals = history.monthly_totals(DEV, NOW, True)
    assert all(value is None for value in totals.values())


async def test_month_started_before_first_collection_is_null(history) -> None:
    """
    protects=premier démarrage le 20/12 avec 7 jours lus : novembre ET décembre restent null
    fails_when=la fin de pagination valide un mois que l'historique lu ne couvre pas entièrement
    no_claim=la fenêtre de lecture (7 jours) est celle de la spec
    """
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    history.ingest([s2(node(A, B, kwh="4"), now)], now, None)
    history.record_coverage(DEV, datetime(2026, 12, 13, 12, 0, tzinfo=UTC), now)
    totals = history.monthly_totals(DEV, now, True)
    assert totals["smart_kwh_current_month"] is None
    assert totals["smart_kwh_previous_month"] is None


async def test_covered_months_may_be_zero_and_gap_resets_coverage(history) -> None:
    """
    protects=un mois entièrement couvert sans session vaut 0 ; une lacune entre deux lectures ne comble pas le trou
    fails_when=une couverture disjointe est fusionnée et valide un mois partiel
    no_claim=couverture mesurée sur les dates de lecture, pas sur les sessions
    """
    history.record_coverage(
        DEV, datetime(2026, 10, 31, tzinfo=UTC), datetime(2026, 11, 20, tzinfo=UTC)
    )
    history.record_coverage(
        DEV, datetime(2026, 12, 5, tzinfo=UTC), NOW
    )  # lacune du 20/11 au 5/12
    assert history.meta(DEV)["covered_since"] == "2026-12-05T00:00:00+00:00"
    totals = history.monthly_totals(DEV, NOW, True)
    assert totals["smart_kwh_previous_month"] is None
    history.record_coverage(
        DEV, datetime(2026, 11, 30, tzinfo=UTC), NOW
    )  # chevauche : étend
    assert history.monthly_totals(DEV, NOW, True)["smart_kwh_current_month"] == 0.0


async def test_stale_coverage_blanks_the_current_month(history) -> None:
    """
    protects=collectes en échec depuis plus de 2 h : le mois en cours devient null
    fails_when=un total périmé reste présenté comme fiable
    no_claim=tolérance de 2 h choisie, non issue de la spec
    """
    history.record_coverage(
        DEV,
        datetime(2026, 10, 31, tzinfo=UTC),
        datetime(2026, 12, 13, 8, 0, tzinfo=UTC),
    )
    assert history.monthly_totals(DEV, NOW, True)["smart_kwh_current_month"] is None
    assert history.monthly_totals(DEV, NOW, True)["smart_kwh_previous_month"] == 0.0


@pytest.mark.parametrize("delta", ["2", "0", None, "x"])
async def test_s1_non_import_delta_stays_unknown_even_under_smart_window(
    history, delta
) -> None:
    """
    protects=un S1 de delta positif, nul ou null reste UNKNOWN sous une fenêtre SMART : pas de date de dernière smart-charge, total mensuel non invalidé (section 5)
    fails_when=la corroboration requalifie SMART un S1 sans énergie importée
    no_claim=la convention de signe vient de la doc publique
    """
    item = {**S1_ITEM, "delta": delta}
    history.update_windows(DEV, [S1_WINDOW], NOW)
    history.ingest([normalise_completed_dispatch(item, DEV, NOW)], NOW, None)
    assert history.device_sessions(DEV)[0]["type"] == "UNKNOWN"
    assert history.last_smart_end(DEV) is None
    history.record_coverage(DEV, datetime(2026, 10, 31, tzinfo=UTC), NOW)
    assert history.monthly_totals(DEV, NOW, True)["smart_kwh_current_month"] == 0.0
