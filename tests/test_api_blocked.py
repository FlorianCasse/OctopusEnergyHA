"""Tests de la session dédiée, du User-Agent et du 403 CloudFront/WAF."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.octopus_french import _async_authenticate
from custom_components.octopus_french.config_flow import OctopusFrenchConfigFlow
from custom_components.octopus_french.const import DOMAIN, ISSUE_API_BLOCKED
from custom_components.octopus_french.coordinator import (
    OctopusFrenchDataUpdateCoordinator,
)
from custom_components.octopus_french.octopus_french import (
    OctopusBlockedError,
    OctopusConnectionError,
    OctopusFrenchApiClient,
    OctopusRateLimitError,
    build_user_agent,
)
from custom_components.octopus_french.repairs import async_update_issues

_CLOUDFRONT_BODY = (
    "<html><head><title>ERROR: The request could not be satisfied</title></head>"
    "<body><h1>403 ERROR</h1>Request blocked. We can't connect to the server for "
    "this app or website at this time. (CloudFront)</body></html>"
)


class _FakeResponse:
    def __init__(
        self, status: int, body: str = "{}", headers: dict[str, str] | None = None
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return self._body

    async def json(self) -> dict[str, Any]:
        return {"data": {"ok": True}}


def _client(*responses: _FakeResponse) -> tuple[OctopusFrenchApiClient, MagicMock]:
    session = MagicMock()
    session.post = MagicMock(side_effect=list(responses))
    return (
        OctopusFrenchApiClient(
            "user@example.fr",
            "pw",
            session,
            user_agent=build_user_agent("1.2.3"),
        ),
        session,
    )


def test_build_user_agent() -> None:
    """L'UA identifie l'intégration et sa version."""
    assert build_user_agent("4.4.0") == "ha-octopus-french/4.4.0"
    assert build_user_agent(None) == "ha-octopus-french/unknown"


async def test_requests_carry_explicit_user_agent() -> None:
    """Chaque requête porte l'UA explicite (celui de HA est sinon imposé)."""
    client, session = _client(_FakeResponse(200))

    assert await client._async_execute("{ x }") == {"data": {"ok": True}}

    headers = session.post.call_args.kwargs["headers"]
    assert headers["User-Agent"] == "ha-octopus-french/1.2.3"
    assert headers["Content-Type"] == "application/json"


async def test_auth_header_does_not_drop_user_agent() -> None:
    """Les en-têtes d'auth s'ajoutent à l'UA sans l'écraser."""
    client, session = _client(_FakeResponse(200))

    await client._async_execute("{ x }", headers={"Authorization": "JWT t"})

    headers = session.post.call_args.kwargs["headers"]
    assert headers["User-Agent"] == "ha-octopus-french/1.2.3"
    assert headers["Authorization"] == "JWT t"


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        (_CLOUDFRONT_BODY, {}),
        ("blocked", {"X-Cache": "Error from cloudfront"}),
    ],
)
async def test_403_cloudfront_raises_blocked_error_without_retry(
    body: str, headers: dict[str, str]
) -> None:
    """Un 403 CloudFront/WAF est distingué et n'est pas rejoué."""
    client, session = _client(_FakeResponse(403, body, headers))

    with pytest.raises(OctopusBlockedError, match="CloudFront"):
        await client._async_execute("{ x }")

    assert session.post.call_count == 1


async def test_403_relayed_by_cloudfront_is_not_classed_as_waf() -> None:
    """Via/X-Cache « Miss » sont sur toute réponse relayée : pas un blocage WAF."""
    client, _ = _client(
        _FakeResponse(
            403,
            '{"detail": "forbidden"}',
            {
                "Via": "1.1 abc.cloudfront.net (CloudFront)",
                "X-Cache": "Miss from cloudfront",
            },
        )
    )

    with pytest.raises(OctopusConnectionError) as err:
        await client._async_execute("{ x }")

    assert not isinstance(err.value, OctopusBlockedError)


@pytest.mark.parametrize(
    "error", [OctopusBlockedError("403"), OctopusRateLimitError("429")]
)
async def test_mid_cycle_block_is_not_swallowed_by_section_handlers(
    hass: HomeAssistant, error: Exception
) -> None:
    """Un 403 WAF / 429 pendant les relevés fait échouer le cycle (pas de données à 0)."""
    coordinator = OctopusFrenchDataUpdateCoordinator.__new__(
        OctopusFrenchDataUpdateCoordinator
    )
    coordinator.hass = hass
    coordinator.data = None
    coordinator.account_number = "A-1"
    api = AsyncMock()
    api.get_account_data.return_value = {
        "account_id": "acc",
        "account_number": "A-1",
        "supply_points": {"electricity": [{"prm": "P1"}], "gas": []},
        "ledgers": {},
    }
    api.get_energy_readings.side_effect = error
    coordinator.api_client = api

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()

    if isinstance(error, OctopusBlockedError):
        assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_API_BLOCKED)


async def test_blocked_error_is_a_connection_error() -> None:
    """Le code existant qui attrape OctopusConnectionError reste valide."""
    assert issubclass(OctopusBlockedError, OctopusConnectionError)


async def test_other_403_stays_a_plain_connection_error() -> None:
    """Un 403 sans marqueur CloudFront n'est pas pris pour un blocage WAF."""
    client, _ = _client(_FakeResponse(403, '{"detail": "forbidden"}'))

    with pytest.raises(OctopusConnectionError) as err:
        await client._async_execute("{ x }")

    assert not isinstance(err.value, OctopusBlockedError)


async def test_authenticate_still_works_with_dedicated_session() -> None:
    """Le login passe par la même session et le même UA que les requêtes."""
    client, session = _client(
        _FakeResponse(200),
    )
    client._async_execute = AsyncMock(  # type: ignore[method-assign]
        return_value={
            "data": {
                "obtainKrakenToken": {
                    "token": "t",
                    "refreshToken": "r",
                    "refreshExpiresIn": 100,
                }
            }
        }
    )

    assert await client.authenticate()
    session.post.assert_not_called()


async def test_setup_authenticate_blocked_raises_not_ready_and_issue(
    hass: HomeAssistant,
) -> None:
    """Un 403 WAF au setup : ConfigEntryNotReady explicite + issue de réparation."""
    client = MagicMock()
    client.authenticate = AsyncMock(side_effect=OctopusBlockedError("403"))

    with pytest.raises(ConfigEntryNotReady, match="CloudFront"):
        await _async_authenticate(client, hass)

    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_API_BLOCKED) is not None


async def test_coordinator_blocked_creates_issue_then_success_clears_it(
    hass: HomeAssistant,
) -> None:
    """L'issue naît d'un 403 WAF et disparaît au premier refresh réussi."""
    coordinator = OctopusFrenchDataUpdateCoordinator.__new__(
        OctopusFrenchDataUpdateCoordinator
    )
    coordinator.hass = hass
    coordinator.data = None
    coordinator._fetch_all_data = AsyncMock(  # type: ignore[method-assign]
        side_effect=OctopusBlockedError("403")
    )

    with pytest.raises(UpdateFailed, match="CloudFront"):
        await coordinator._async_update_data()

    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, ISSUE_API_BLOCKED) is not None

    async_update_issues(hass, {"supply_points": {}, "electricity_by_prm": {}})
    assert registry.async_get_issue(DOMAIN, ISSUE_API_BLOCKED) is None


async def test_config_flow_blocked_surfaces_api_blocked() -> None:
    """Le config flow expose une erreur dédiée plutôt que cannot_connect."""
    flow = OctopusFrenchConfigFlow()
    flow.hass = MagicMock()
    client = MagicMock()
    client.authenticate = AsyncMock(side_effect=OctopusBlockedError("403"))

    with (
        patch(
            "custom_components.octopus_french.config_flow.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.octopus_french.config_flow.async_get_integration",
            AsyncMock(return_value=MagicMock(version="9.9.9")),
        ),
        patch(
            "custom_components.octopus_french.config_flow.OctopusFrenchApiClient",
            return_value=client,
        ) as client_cls,
    ):
        result = await flow.async_step_user({"email": "a@b.fr", "password": "pw"})

    assert result["errors"] == {"base": "api_blocked"}
    assert client_cls.call_args.kwargs["user_agent"] == "ha-octopus-french/9.9.9"


async def test_setup_uses_dedicated_session_closed_on_unload(
    recorder_mock, hass: HomeAssistant
) -> None:
    """Session dédiée créée au setup, UA versionné, détachée à l'unload."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"email": "u@example.fr", "password": "pw", "account_number": "A-1"},
        unique_id="A-1",
    )
    entry.add_to_hass(hass)
    session = MagicMock()

    with (
        patch(
            "custom_components.octopus_french.async_create_clientsession",
            return_value=session,
        ) as create_session,
        patch(
            "custom_components.octopus_french.coordinator_intelligent.OctopusIntelligentApiClient"
        ) as intelligent,
        patch(
            "custom_components.octopus_french.coordinator_fan_club.OctopusFanClubApiClient"
        ) as fan_club,
        patch("custom_components.octopus_french.OctopusFrenchApiClient") as client_cls,
    ):
        intelligent.return_value.get_devices = AsyncMock(return_value=[])
        fan_club.return_value.get_fan_club_status = AsyncMock(return_value=[])
        client = client_cls.return_value
        client.authenticate = AsyncMock(return_value=True)
        client.get_accounts = AsyncMock(return_value=[{"number": "A-1"}])
        client.get_account_data = AsyncMock(
            return_value={
                "account_id": "acc",
                "account_number": "A-1",
                "supply_points": {"electricity": [], "gas": []},
                "ledgers": {},
            }
        )
        client.get_all_payment_requests = AsyncMock(return_value={})
        client.async_should_skip_cycle = AsyncMock(return_value=False)

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert create_session.call_args.kwargs == {"auto_cleanup": False}
        kwargs = client_cls.call_args.kwargs
        assert kwargs["session"] is session
        assert kwargs["user_agent"].startswith("ha-octopus-french/")
        assert kwargs["user_agent"] != "ha-octopus-french/unknown"
        session.detach.assert_not_called()

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    session.detach.assert_called_once()


def test_config_flow_error_text_does_not_promise_a_repair_issue() -> None:
    """Le config flow ne crée pas d'issue : le texte ne doit pas y renvoyer."""
    import json
    from pathlib import Path

    base = Path(__file__).parents[1] / "custom_components/octopus_french"
    for name in ("strings.json", "translations/en.json", "translations/fr.json"):
        text = json.loads((base / name).read_text(encoding="utf-8"))["config"]["error"][
            "api_blocked"
        ]
        assert "repair" not in text.lower()
        assert "réparation" not in text.lower()
