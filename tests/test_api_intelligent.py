"""Test the intelligent API client."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.octopus_french.api.intelligent import (
    QUERY_DEVICES,
    OctopusIntelligentApiClient,
)


@pytest.fixture
def mock_api_client():
    """Mock the main API client."""
    client = MagicMock()
    client.execute_with_auth = AsyncMock()
    return client


@pytest.fixture
def intelligent_client(mock_api_client):
    """Create intelligent client."""
    return OctopusIntelligentApiClient(mock_api_client)


@pytest.mark.asyncio
async def test_trigger_boost_charge_success(intelligent_client, mock_api_client):
    """Test successful boost charge trigger."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {"updateBoostCharge": {"id": "abc-123", "name": "Tesla Model 3"}}
    }

    result, refusal_reasons = await intelligent_client.trigger_boost_charge("abc-123")

    assert result == {"id": "abc-123", "name": "Tesla Model 3"}
    assert refusal_reasons == []
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_trigger_boost_charge_refused(intelligent_client, mock_api_client):
    """Test boost charge refused."""
    mock_api_client.execute_with_auth.return_value = {
        "errors": [
            {
                "message": "Unable to trigger boost charge.",
                "extensions": {
                    "errorCode": "KT-CT-4357",
                    "boostChargeRefusalReasons": ["BC_DEVICE_DISCONNECTED"],
                },
            }
        ],
        "data": {"updateBoostCharge": None},
    }

    result, refusal_reasons = await intelligent_client.trigger_boost_charge("abc-123")

    assert result is None
    assert refusal_reasons == ["BC_DEVICE_DISCONNECTED"]
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_trigger_boost_charge_fully_charged(intelligent_client, mock_api_client):
    """Test boost charge refused when device is already fully charged."""
    mock_api_client.execute_with_auth.return_value = {
        "errors": [
            {
                "message": "Unable to trigger boost charge.",
                "locations": [{"line": 2, "column": 3}],
                "path": ["updateBoostCharge"],
                "extensions": {
                    "errorType": "APPLICATION",
                    "errorCode": "KT-CT-4357",
                    "errorDescription": "An internal error occurred. Please try again later.",
                    "boostChargeRefusalReasons": ["BC_DEVICE_FULLY_CHARGED"],
                },
            }
        ],
        "data": {"updateBoostCharge": None},
    }

    result, refusal_reasons = await intelligent_client.trigger_boost_charge("abc-123")

    assert result is None
    assert refusal_reasons == ["BC_DEVICE_FULLY_CHARGED"]
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_cancel_boost_charge(intelligent_client, mock_api_client):
    """Test cancel boost charge."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {"updateBoostCharge": {"id": "abc-123", "name": "Tesla Model 3"}}
    }

    result, refusal_reasons = await intelligent_client.cancel_boost_charge("abc-123")

    assert result == {"id": "abc-123", "name": "Tesla Model 3"}
    assert refusal_reasons == []
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_get_devices(intelligent_client, mock_api_client):
    """Test getting device list."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "devices": [
                {
                    "id": "abc-123",
                    "name": "Tesla Model 3",
                    "status": {
                        "current": "LIVE",
                        "currentState": "SMART_CONTROL_IN_PROGRESS",
                    },
                }
            ]
        }
    }

    result = await intelligent_client.get_devices("A-XXXX")

    assert result == [
        {
            "id": "abc-123",
            "name": "Tesla Model 3",
            "status": {"current": "LIVE", "currentState": "SMART_CONTROL_IN_PROGRESS"},
        }
    ]
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_get_vehicle_charging_preferences(intelligent_client, mock_api_client):
    """Test getting charging preferences."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "vehicleChargingPreferences": {
                "weekdayTargetSoc": 100,
                "weekdayTargetTime": "07:30",
                "weekendTargetSoc": 100,
                "weekendTargetTime": "07:30",
            }
        }
    }

    result = await intelligent_client.get_vehicle_charging_preferences("A-XXXX")

    assert result == {
        "weekdayTargetSoc": 100,
        "weekdayTargetTime": "07:30",
        "weekendTargetSoc": 100,
        "weekendTargetTime": "07:30",
    }
    mock_api_client.execute_with_auth.assert_called_once()


@pytest.mark.asyncio
async def test_get_flex_planned_dispatches(intelligent_client, mock_api_client):
    """Test getting planned dispatch windows."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "flexPlannedDispatches": [
                {
                    "start": "2026-04-22T21:00:00+00:00",
                    "end": "2026-04-22T22:00:00+00:00",
                }
            ]
        }
    }

    result = await intelligent_client.get_flex_planned_dispatches("abc-123")

    assert result == [
        {"start": "2026-04-22T21:00:00+00:00", "end": "2026-04-22T22:00:00+00:00"}
    ]
    mock_api_client.execute_with_auth.assert_called_once()


def test_query_devices_requests_is_suspended():
    """QUERY_DEVICES doit demander isSuspended (état du Smart Control switch)."""
    assert "isSuspended" in QUERY_DEVICES


@pytest.mark.asyncio
async def test_suspend_smart_control_success(intelligent_client, mock_api_client):
    """Suspend renvoie True et envoie l'action SUSPEND."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {"updateDeviceSmartControl": {"id": "abc-123", "name": "Tesla"}}
    }

    result = await intelligent_client.suspend_smart_control("abc-123")

    assert result is True
    _, variables = mock_api_client.execute_with_auth.call_args[0]
    assert variables == {"deviceId": "abc-123", "action": "SUSPEND"}


@pytest.mark.asyncio
async def test_unsuspend_smart_control_success(intelligent_client, mock_api_client):
    """Unsuspend renvoie True et envoie l'action UNSUSPEND."""
    mock_api_client.execute_with_auth.return_value = {
        "data": {"updateDeviceSmartControl": {"id": "abc-123", "name": "Tesla"}}
    }

    result = await intelligent_client.unsuspend_smart_control("abc-123")

    assert result is True
    _, variables = mock_api_client.execute_with_auth.call_args[0]
    assert variables == {"deviceId": "abc-123", "action": "UNSUSPEND"}


@pytest.mark.asyncio
async def test_update_smart_control_error(intelligent_client, mock_api_client):
    """Une réponse en erreur renvoie False."""
    mock_api_client.execute_with_auth.return_value = {
        "errors": [{"message": "boom"}],
        "data": None,
    }

    assert await intelligent_client.suspend_smart_control("abc-123") is False


@pytest.mark.asyncio
async def test_update_smart_control_empty_response(intelligent_client, mock_api_client):
    """Une réponse vide renvoie False."""
    mock_api_client.execute_with_auth.return_value = None

    assert await intelligent_client.unsuspend_smart_control("abc-123") is False


# --- Lot 1 : S3 enrichi et réponse exploitable -----------------------------------


def _fixture(name):
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def test_flex_planned_query_requests_type_and_energy():
    """
    protects=la requête S3 demande type et energyAddedKwh (CA1)
    fails_when=la requête ne demande que start/end : le type SMART/BOOST/TEST reste inconnu
    no_claim=ne prouve pas que ces champs sont activés sur le compte (KT-CT-1113 possible)
    """
    from custom_components.octopus_french.api.intelligent import (
        QUERY_FLEX_PLANNED_DISPATCHES,
    )

    assert "type" in QUERY_FLEX_PLANNED_DISPATCHES
    assert "energyAddedKwh" in QUERY_FLEX_PLANNED_DISPATCHES


@pytest.mark.asyncio
async def test_flex_planned_returns_fixture_windows(
    intelligent_client, mock_api_client
):
    """
    protects=une réponse exploitable rend les fenêtres telles quelles, type compris
    fails_when=le client filtre ou perd type/energyAddedKwh
    no_claim=fixture construite d'après le schéma public, pas une réponse réelle
    """
    mock_api_client.execute_with_auth.return_value = _fixture(
        "flex_planned_dispatches.json"
    )
    result = await intelligent_client.get_flex_planned_dispatches("dev-1")
    assert [w["type"] for w in result] == ["SMART", "BOOST", "TEST"]
    assert result[0]["energyAddedKwh"] == "4.5"


@pytest.mark.asyncio
async def test_flex_planned_empty_list_is_usable(intelligent_client, mock_api_client):
    """
    protects=une liste vide réelle reste une réponse exploitable
    fails_when=une liste vide est confondue avec une erreur
    no_claim=aucun appel réseau réel
    """
    mock_api_client.execute_with_auth.return_value = {
        "data": {"flexPlannedDispatches": []}
    }
    assert await intelligent_client.get_flex_planned_dispatches("dev-1") == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        {"errors": [{"message": "boom"}], "data": {"flexPlannedDispatches": []}},
        {"errors": [{"message": "boom"}]},
        {"data": None},
        {"data": {"flexPlannedDispatches": None}},
        {"data": {}},
        {"data": {"flexPlannedDispatches": {"start": "x"}}},
        None,
    ],
    ids=[
        "errors+data",
        "errors",
        "data-null",
        "field-null",
        "field-absent",
        "not-list",
        "none",
    ],
)
async def test_flex_planned_unusable_response_raises(
    intelligent_client, mock_api_client, response
):
    """
    protects=une réponse inexploitable lève au lieu de rendre [] (section 4.2)
    fails_when=une erreur GraphQL ou un champ null est lu comme « aucune fenêtre »
    no_claim=ne couvre pas les exceptions réseau, traitées par le coordinateur
    """
    from custom_components.octopus_french.api.intelligent import (
        OctopusPlannedDispatchesError,
    )

    mock_api_client.execute_with_auth.return_value = response
    with pytest.raises(OctopusPlannedDispatchesError):
        await intelligent_client.get_flex_planned_dispatches("dev-1")


# --- Lot 2 : requêtes S2 et S1 ---------------------------------------------------

from custom_components.octopus_french.api.intelligent import (  # noqa: E402
    OctopusHistoryBadRequestError,
    OctopusHistoryComplexityError,
    OctopusHistoryError,
    OctopusHistoryFieldDisabledError,
    build_charging_sessions_query,
)
from custom_components.octopus_french.octopus_french import (  # noqa: E402
    OctopusConnectionError,
    OctopusRateLimitError,
)

_DEV = "00000000-0000-0000-0000-00000000d001"


def test_charging_sessions_query_shapes():
    """
    protects=la requête S2 porte pagination, fragments véhicule/borne, coût, énergie et problems ; la forme réduite retire problems
    fails_when=problems reste dans la requête réduite (complexité) ou un fragment manque
    no_claim=la requête n'est pas validée contre le schéma réel (lot 0)
    """
    full = build_charging_sessions_query(True)
    reduced = build_charging_sessions_query(False)
    for text in (
        "chargingSessions(first: $first, after: $after)",
        "SmartFlexVehicle",
        "SmartFlexChargePoint",
        "pageInfo { hasNextPage endCursor }",
        "energyAdded { value unit }",
        "amountAsMinorUnits",
        "dispatches { start end type energyAddedKwh }",
    ):
        assert text in full
        assert text in reduced
    assert "problems" in full
    assert "problems" not in reduced
    assert full.count("{") == full.count("}")
    assert reduced.count("{") == reduced.count("}")


@pytest.mark.asyncio
async def test_charging_sessions_page_parses_fixture(
    intelligent_client, mock_api_client
):
    """
    protects=une page S2 exploitable rend nœuds, hasNextPage et endCursor
    fails_when=la pagination ou les nœuds sont mal extraits
    no_claim=fixture construite d'après le schéma public
    """
    mock_api_client.execute_with_auth.return_value = _fixture(
        "charging_sessions_page1.json"
    )
    page = await intelligent_client.get_charging_sessions_page(
        "A", _DEV, "2026-12-06T00:00:00+00:00", 20
    )
    assert len(page["nodes"]) == 2
    assert page["has_next_page"] is True
    assert page["end_cursor"] == "cursor-page-1"
    variables = mock_api_client.execute_with_auth.call_args.args[1]
    assert variables == {
        "accountNumber": "A",
        "deviceId": _DEV,
        "after": "2026-12-06T00:00:00+00:00",
        "first": 20,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            {"errors": [{"extensions": {"errorCode": "KT-CT-1113"}}]},
            OctopusHistoryFieldDisabledError,
        ),
        (
            {"errors": [{"message": 'Cannot query field "energyAdded" on type X'}]},
            OctopusHistoryFieldDisabledError,
        ),
        (
            {"errors": [{"extensions": {"errorCode": "KT-CT-1188"}}]},
            OctopusHistoryComplexityError,
        ),
        (
            {
                "errors": [{"extensions": {"errorCode": "KT-CT-9999"}}],
                "data": {"devices": []},
            },
            OctopusHistoryError,
        ),
        ({"errors": [None]}, OctopusHistoryError),
        ({"errors": None}, OctopusHistoryError),
        ({"errors": "boom"}, OctopusHistoryError),
        ({"errors": [{"extensions": "x", "message": 3}]}, OctopusHistoryError),
        (None, OctopusHistoryError),
        ([], OctopusHistoryError),
        ({"data": None}, OctopusHistoryError),
        ({"data": {"devices": None}}, OctopusHistoryError),
        ({"data": {"devices": [None]}}, OctopusHistoryError),
        ({"data": {"devices": [{"id": "x"}]}}, OctopusHistoryError),
        (
            {
                "data": {
                    "devices": [{"chargingSessions": {"edges": None, "pageInfo": {}}}]
                }
            },
            OctopusHistoryError,
        ),
        (
            {
                "data": {
                    "devices": [{"chargingSessions": {"edges": [], "pageInfo": None}}]
                }
            },
            OctopusHistoryError,
        ),
    ],
    ids=[
        "1113",
        "validation",
        "1188",
        "other-code",
        "errors-null-item",
        "errors-null",
        "errors-str",
        "errors-odd",
        "none",
        "list",
        "data-null",
        "devices-null",
        "device-null",
        "no-connection",
        "edges-null",
        "pageinfo-null",
    ],
)
async def test_charging_sessions_unusable_responses_raise(
    intelligent_client, mock_api_client, response, expected
):
    """
    protects=toute réponse S2 en erreur, nulle ou mal formée lève l'exception qualifiée et ne rend jamais « aucune session »
    fails_when=un null est lu comme une page vide, ou une erreur mal formée lève AttributeError
    no_claim=les codes d'erreur sont ceux de la doc publique ; les messages de validation réels ne sont pas observés
    """
    mock_api_client.execute_with_auth.return_value = response
    with pytest.raises(expected) as caught:
        await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)
    assert type(caught.value) is expected


@pytest.mark.asyncio
async def test_charging_sessions_null_edges_and_nodes_are_filtered(
    intelligent_client, mock_api_client
):
    """
    protects=des arêtes ou nœuds null dans une page exploitable sont ignorés
    fails_when=None entre dans la liste de nœuds
    no_claim=nullabilité issue du schéma public
    """
    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "devices": [
                {
                    "id": _DEV,
                    "chargingSessions": {
                        "pageInfo": {"hasNextPage": False, "endCursor": ""},
                        "edges": [None, {"node": None}, {"node": {"start": "x"}}, "z"],
                    },
                }
            ]
        }
    }
    page = await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)
    assert page["nodes"] == [{"start": "x"}]
    assert page["has_next_page"] is False
    assert page["end_cursor"] is None


@pytest.mark.asyncio
async def test_http_400_is_qualified_but_other_connection_errors_are_not(
    intelligent_client, mock_api_client
):
    """
    protects=HTTP 400 non qualifié -> OctopusHistoryBadRequestError ; réseau et quota restent leurs exceptions (section 4.3)
    fails_when=un 429 ou une panne réseau déclenche le repli S1
    no_claim=le texte « HTTP 400 » est celui du transport actuel
    """
    mock_api_client.execute_with_auth.side_effect = OctopusConnectionError(
        "GraphQL endpoint returned HTTP 400"
    )
    with pytest.raises(OctopusHistoryBadRequestError):
        await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)
    for err in (
        OctopusConnectionError("Unable to reach"),
        OctopusRateLimitError("429"),
    ):
        mock_api_client.execute_with_auth.side_effect = err
        with pytest.raises(type(err)):
            await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)


@pytest.mark.asyncio
async def test_completed_dispatches_fixture_and_unusable(
    intelligent_client, mock_api_client
):
    """
    protects=S1 : liste exploitable rendue sans éléments nuls ; null, erreurs et non-liste lèvent
    fails_when=completedDispatches null est lu comme « aucun dispatch »
    no_claim=fixture d'après le schéma public
    """
    mock_api_client.execute_with_auth.return_value = _fixture(
        "completed_dispatches.json"
    )
    assert len(await intelligent_client.get_completed_dispatches("A")) == 3
    mock_api_client.execute_with_auth.return_value = {
        "data": {"completedDispatches": [None, {"start": "x"}]}
    }
    assert await intelligent_client.get_completed_dispatches("A") == [{"start": "x"}]
    mock_api_client.execute_with_auth.return_value = {
        "data": {"completedDispatches": []}
    }
    assert await intelligent_client.get_completed_dispatches("A") == []
    for bad in (
        {"data": {"completedDispatches": None}},
        {"data": None},
        {"errors": [None]},
        None,
    ):
        mock_api_client.execute_with_auth.return_value = bad
        with pytest.raises(OctopusHistoryError):
            await intelligent_client.get_completed_dispatches("A")
    mock_api_client.execute_with_auth.return_value = {
        "errors": [{"extensions": {"errorCode": "KT-CT-1113"}}]
    }
    with pytest.raises(OctopusHistoryFieldDisabledError):
        await intelligent_client.get_completed_dispatches("A")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page_info", [{}, {"hasNextPage": "yes"}, {"hasNextPage": None}]
)
async def test_malformed_page_info_is_an_error_not_a_last_page(
    intelligent_client, mock_api_client, page_info
):
    """
    protects=un pageInfo sans booléen hasNextPage lève une erreur : la collecte ne certifie pas la couverture
    fails_when=pageInfo vide ou hasNextPage texte est lu comme dernière page
    no_claim=forme réelle des erreurs de l'API non observée
    """
    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "devices": [
                {"id": _DEV, "chargingSessions": {"edges": [], "pageInfo": page_info}}
            ]
        }
    }
    with pytest.raises(OctopusHistoryError):
        await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)


@pytest.mark.asyncio
async def test_charging_sessions_selected_by_device_id(
    intelligent_client, mock_api_client
):
    """
    protects=la connexion retenue est celle de l'appareil demandé, pas la première de la réponse
    fails_when=les sessions de l'appareil A sont enregistrées sous B
    no_claim=réponse multi-appareils simulée
    """

    def conn(kind):
        return {
            "edges": [{"node": {"start": kind}}],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }

    mock_api_client.execute_with_auth.return_value = {
        "data": {
            "devices": [
                {"id": "other", "chargingSessions": conn("A")},
                {"id": _DEV, "chargingSessions": conn("B")},
            ]
        }
    }
    page = await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)
    assert page["nodes"] == [{"start": "B"}]
    mock_api_client.execute_with_auth.return_value = {
        "data": {"devices": [{"id": "other", "chargingSessions": conn("A")}]}
    }
    with pytest.raises(OctopusHistoryError):
        await intelligent_client.get_charging_sessions_page("A", _DEV, "x", 20)
