"""Tests du suivi du budget Kraken (rateLimitInfo) et de Retry-After sur 429."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.octopus_french import octopus_french as mod
from custom_components.octopus_french.coordinator import (
    OctopusFrenchDataUpdateCoordinator,
)
from custom_components.octopus_french.octopus_french import (
    RATE_LIMIT_CHECK_EVERY_CYCLES,
    RATE_LIMIT_DEFAULT_PAUSE,
    RATE_LIMIT_MAX_PAUSE,
    RATE_LIMIT_MIN_PAUSE,
    OctopusConnectionError,
    OctopusFrenchApiClient,
    OctopusRateLimitError,
    RateLimitStatus,
    _parse_retry_after,
)


def _budget(
    remaining: int, limit: int = 1000, ttl: int = 900, blocked: bool = False
) -> dict[str, Any]:
    return {
        "data": {
            "rateLimitInfo": {
                "pointsAllowanceRateLimit": {
                    "limit": limit,
                    "remainingPoints": remaining,
                    "usedPoints": limit - remaining,
                    "ttl": ttl,
                    "isBlocked": blocked,
                }
            }
        }
    }


class _Resp:
    def __init__(self, status: int, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {}

    async def __aenter__(self) -> _Resp:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def text(self) -> str:
        return ""

    async def json(self) -> dict[str, Any]:
        return {"data": {"ok": True}}


def _client(*responses: _Resp) -> OctopusFrenchApiClient:
    session = MagicMock()
    session.post = MagicMock(side_effect=list(responses))
    return OctopusFrenchApiClient("user@example.fr", "pw", session)


@pytest.fixture
def client() -> OctopusFrenchApiClient:
    """Client dont l'exécution authentifiée est simulée."""
    api = OctopusFrenchApiClient("user@example.fr", "pw", MagicMock())
    api.execute_with_auth = AsyncMock()
    return api


# --- Retry-After


@pytest.mark.parametrize(
    ("value", "expected"),
    [("5", 5.0), (" 12 ", 12.0), ("0", 0.0), ("-3", 0.0), (None, None), ("", None)],
)
def test_parse_retry_after_seconds(value: str | None, expected: float | None) -> None:
    """Retry-After en secondes."""
    assert _parse_retry_after(value) == expected


def test_parse_retry_after_http_date_and_garbage() -> None:
    """Retry-After en date HTTP ; une valeur illisible est ignorée."""
    assert _parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0
    assert _parse_retry_after("n'importe quoi") is None


async def test_429_short_retry_after_is_honoured_then_succeeds() -> None:
    """Un Retry-After court est attendu tel quel puis la requête est rejouée."""
    api = _client(_Resp(429, {"Retry-After": "2"}), _Resp(200))

    with patch.object(mod.asyncio, "sleep", AsyncMock()) as sleep:
        result = await api._async_execute("{ x }")

    assert result == {"data": {"ok": True}}
    sleep.assert_awaited_once_with(2.0)
    assert api.pause_remaining == 0


async def test_429_long_retry_after_raises_and_pauses() -> None:
    """Un Retry-After long n'est pas attendu en ligne : erreur + pause du client."""
    api = _client(_Resp(429, {"Retry-After": "600"}))

    with (
        patch.object(mod.asyncio, "sleep", AsyncMock()) as sleep,
        pytest.raises(OctopusRateLimitError) as err,
    ):
        await api._async_execute("{ x }")

    assert err.value.retry_after == 600.0
    sleep.assert_not_awaited()
    assert 590 < api.pause_remaining <= 600


async def test_429_without_header_keeps_backoff_then_raises_rate_limit() -> None:
    """Sans Retry-After : back-off linéaire existant, puis erreur de rate limit."""
    api = _client(_Resp(429), _Resp(429), _Resp(429))

    with (
        patch.object(mod.asyncio, "sleep", AsyncMock()) as sleep,
        pytest.raises(OctopusRateLimitError) as err,
    ):
        await api._async_execute("{ x }")

    assert err.value.retry_after is None
    assert sleep.await_count == mod.MAX_RETRY_ATTEMPTS - 1
    assert isinstance(err.value, OctopusConnectionError)
    assert api.pause_remaining > 0


def test_pause_is_clamped() -> None:
    """La pause est bornée entre le minimum et le maximum."""
    api = OctopusFrenchApiClient("a", "b", MagicMock())

    api.pause_for(1)
    assert RATE_LIMIT_MIN_PAUSE - 1 <= api.pause_remaining <= RATE_LIMIT_MIN_PAUSE

    api = OctopusFrenchApiClient("a", "b", MagicMock())
    api.pause_for(10**7)
    assert api.pause_remaining <= RATE_LIMIT_MAX_PAUSE

    api = OctopusFrenchApiClient("a", "b", MagicMock())
    api.pause_for()
    assert api.pause_remaining <= RATE_LIMIT_DEFAULT_PAUSE


# --- rateLimitInfo


def test_status_is_low() -> None:
    """Moins de 10 % restant = budget bas ; champs absents = jamais bas."""
    assert RateLimitStatus(1000, 99, 901, 60, False).is_low
    assert not RateLimitStatus(1000, 100, 900, 60, False).is_low
    assert not RateLimitStatus(None, None, None, None, False).is_low


async def test_get_rate_limit_parses_and_never_raises(
    client: OctopusFrenchApiClient,
) -> None:
    """Lecture du budget ; une erreur ou un champ vide donne None sans lever."""
    client.execute_with_auth.return_value = _budget(remaining=400)
    status = await client.async_get_rate_limit()
    assert status == RateLimitStatus(1000, 400, 600, 900, False)
    assert client.rate_limit == status

    client.execute_with_auth.return_value = {"data": {"rateLimitInfo": None}}
    assert await client.async_get_rate_limit() is None

    client.execute_with_auth.side_effect = OctopusConnectionError("boom")
    assert await client.async_get_rate_limit() is None


async def test_budget_read_at_most_every_n_cycles(
    client: OctopusFrenchApiClient,
) -> None:
    """Le budget est lu au 1er cycle puis seulement tous les N cycles."""
    client.execute_with_auth.return_value = _budget(remaining=900)

    results = [
        await client.async_should_skip_cycle()
        for _ in range(RATE_LIMIT_CHECK_EVERY_CYCLES * 2)
    ]

    assert not any(results)
    assert client.execute_with_auth.await_count == 2


async def test_low_budget_pauses_until_ttl_and_skips_cycles(
    client: OctopusFrenchApiClient,
) -> None:
    """Budget bas : le cycle est sauté, les suivants aussi, sans nouvel appel."""
    client.execute_with_auth.return_value = _budget(remaining=10, ttl=900)

    assert await client.async_should_skip_cycle() is True
    assert 890 < client.pause_remaining <= 900

    for _ in range(5):
        assert await client.async_should_skip_cycle() is True
    assert client.execute_with_auth.await_count == 1


async def test_blocked_budget_skips_even_with_points_left(
    client: OctopusFrenchApiClient,
) -> None:
    """isBlocked suffit à suspendre l'interrogation."""
    client.execute_with_auth.return_value = _budget(remaining=900, blocked=True)

    assert await client.async_should_skip_cycle() is True


async def test_polling_resumes_after_pause_and_budget_is_reread(
    client: OctopusFrenchApiClient,
) -> None:
    """Une fois la pause écoulée, le budget est relu avant de reprendre."""
    client.execute_with_auth.return_value = _budget(remaining=10, ttl=120)
    assert await client.async_should_skip_cycle() is True

    client.execute_with_auth.return_value = _budget(remaining=900)
    with patch.object(mod.time, "monotonic", return_value=mod.time.monotonic() + 200):
        assert await client.async_should_skip_cycle() is False

    assert client.execute_with_auth.await_count == 2


async def test_unreadable_budget_never_blocks_polling(
    client: OctopusFrenchApiClient,
) -> None:
    """Si rateLimitInfo est indisponible, on interroge normalement."""
    client.execute_with_auth.side_effect = OctopusConnectionError("nope")

    assert await client.async_should_skip_cycle() is False


# --- coordinator


async def test_coordinator_keeps_previous_data_when_cycle_is_skipped() -> None:
    """Cycle sauté : données précédentes conservées, aucun appel API."""
    coordinator = OctopusFrenchDataUpdateCoordinator.__new__(
        OctopusFrenchDataUpdateCoordinator
    )
    previous = {"account_id": "x"}
    coordinator.data = previous
    coordinator.api_client = MagicMock()
    coordinator.api_client.async_should_skip_cycle = AsyncMock(return_value=True)
    coordinator._fetch_all_data = AsyncMock()  # type: ignore[method-assign]

    assert await coordinator._async_update_data() is previous
    coordinator._fetch_all_data.assert_not_awaited()


async def test_coordinator_never_skips_first_refresh() -> None:
    """Sans données, le premier refresh n'est jamais sauté ni ne lit le budget."""
    coordinator = OctopusFrenchDataUpdateCoordinator.__new__(
        OctopusFrenchDataUpdateCoordinator
    )
    coordinator.data = None
    coordinator.hass = MagicMock()
    coordinator.api_client = MagicMock()
    coordinator.api_client.async_should_skip_cycle = AsyncMock(return_value=True)
    coordinator._fetch_all_data = AsyncMock(  # type: ignore[method-assign]
        side_effect=OctopusConnectionError("stop here")
    )

    with pytest.raises(Exception, match="stop here"):
        await coordinator._async_update_data()

    coordinator.api_client.async_should_skip_cycle.assert_not_awaited()
    coordinator._fetch_all_data.assert_awaited_once()


async def test_rate_limited_budget_read_skips_the_cycle(
    client: OctopusFrenchApiClient,
) -> None:
    """Si la lecture du budget est elle-même limitée, le cycle est sauté."""

    async def _limited(*args: Any, **kwargs: Any) -> Any:
        client.pause_for()
        raise OctopusRateLimitError("KT-CT-1199")

    client.execute_with_auth.side_effect = _limited

    assert await client.async_should_skip_cycle() is True
    assert await client.async_should_skip_cycle() is True
