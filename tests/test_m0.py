"""M0: pruebas locales. El payload es sintético, NO una captura real de EA."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from botmonedas.api.app import create_app
from botmonedas.config import Settings
from botmonedas.core.circuit_breaker import BreakerState, CircuitBreaker, CircuitOpenError
from botmonedas.core.ratelimit import InMemoryBucketStore, RateLimited, RateLimiter
from botmonedas.market.errors import ParseError, classify_status
from botmonedas.market.parser import parse_search_response
from botmonedas.market.pricing import estimate_margin, meets_threshold
from botmonedas.store.db import init_db, make_session_factory


def test_margin_after_tax() -> None:
    estimate = estimate_margin(1000, 1200)
    assert estimate.net_resale_coins == 1140
    assert estimate.profit_coins == 140
    assert meets_threshold(estimate, 0.10)
    assert not meets_threshold(estimate, 0.15)


def test_parser_rejects_missing_field() -> None:
    payload = {"auctionInfo": [{"id": 1, "assetId": 2, "rating": 80, "position": "ST"}]}
    with pytest.raises(ParseError):
        parse_search_response(payload)


def test_parser_synthetic_only() -> None:
    payload = {
        "auctionInfo": [
            {"id": 1, "assetId": 2, "rating": 80, "position": "ST", "buyNowPrice": 1000}
        ]
    }
    assert parse_search_response(payload)[0].buy_now_price == 1000


def test_limiter_interval_and_shared_store() -> None:
    now = [10000.0]
    store = InMemoryBucketStore(clock=lambda: now[0])
    first = RateLimiter(store, clock=lambda: now[0])
    second = RateLimiter(store, clock=lambda: now[0])
    first.acquire_search()
    with pytest.raises(RateLimited):
        second.acquire_search()
    now[0] += 2
    second.acquire_search()
    assert first.usage()["searches_this_hour"] == 2


def test_breaker_trips_after_three() -> None:
    breaker = CircuitBreaker()
    for _ in range(3):
        breaker.record_failure("transport")
    assert breaker.state is BreakerState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.allow_request()


@pytest.mark.parametrize(
    "status,kind",
    [
        (458, "captcha"),
        (401, "session_expired"),
        (494, "market_blocked"),
        (429, "rate_limited"),
        (512, "server_error"),
        (521, "server_error"),
    ],
)
def test_status_classification(status: int, kind: str) -> None:
    assert classify_status(status).value == kind


def test_dashboard_auth_and_health(tmp_path: object) -> None:
    from pathlib import Path

    assert isinstance(tmp_path, Path)
    factory = make_session_factory(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(factory)
    settings = Settings(dashboard_token=SecretStr("test-secret"), _env_file=None)
    client = TestClient(create_app(settings, factory))
    assert client.get("/health").status_code == 200
    assert client.get("/api/status").status_code == 401
    response = client.get("/api/status", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200
    assert response.json()["dry_run"] is True


@pytest.mark.asyncio
async def test_market_transport_disabled_even_if_live() -> None:
    from botmonedas.config import ConfigurationError
    from botmonedas.market.client import CdpMarketClient

    settings = Settings(live=True, live_trading_acknowledged=True, _env_file=None)
    limiter = RateLimiter(InMemoryBucketStore())
    client = CdpMarketClient(settings, limiter, lambda: None)
    with pytest.raises(ConfigurationError, match="deshabilitado"):
        await client._request("/unverified")
