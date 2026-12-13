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
