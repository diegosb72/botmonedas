"""Sin red ni sleeps: Redis falso ejecuta los scripts Lua reales."""

import fakeredis
import pytest

from botmonedas.browser.session_state import SessionState, SessionStateStore, classify
from botmonedas.core.breaker import PersistentBreaker
from botmonedas.core.ratelimit import BudgetExhausted, SlidingWindowLimiter


def test_atomic_budget_gap_persistence_and_transaction_limit() -> None:
    redis = fakeredis.FakeRedis()
    first = SlidingWindowLimiter(redis, hourly=3, daily=5, transactions_daily=1)
    assert 0 <= first.acquire(transaction=True) <= 0.5
    with pytest.raises(BudgetExhausted) as error:
        SlidingWindowLimiter(redis, hourly=3, daily=5, transactions_daily=1).acquire()
    assert 0 < error.value.retry_after_seconds <= 2
    redis.delete("botmonedas:budget:last")
    with pytest.raises(BudgetExhausted) as error:
        first.acquire(transaction=True)
    assert error.value.retry_after_seconds > 86000
    first.acquire()
    redis.delete("botmonedas:budget:last")
    first.acquire()
    redis.delete("botmonedas:budget:last")
    with pytest.raises(BudgetExhausted):
        first.acquire()
    # Simular expiración deslizante de la hora, no de 24h.
    key = "botmonedas:budget:hour"
    for member in redis.zrange(key, 0, -1):
        redis.zadd(key, {member: 0})
    first.acquire()


def test_breaker_persists_and_requires_reset() -> None:
    redis = fakeredis.FakeRedis()
    one = PersistentBreaker(redis)
    for _ in range(3):
        one.fail("error")
    other = PersistentBreaker(redis)
    assert other.is_open()
    other.success()
    assert other.is_open()
    other.reset()
    assert not one.is_open()


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (200, SessionState.UNKNOWN),
        (401, SessionState.EXPIRED),
        (458, SessionState.CAPTCHA),
        (494, SessionState.LOCKED),
        (429, SessionState.UNKNOWN),
        (500, SessionState.UNKNOWN),
    ],
)
def test_classifier(code: int, expected: SessionState) -> None:
    assert classify(code, "https://example.invalid/") == expected


def test_state_requires_explicit_reset() -> None:
    redis = fakeredis.FakeRedis()
    state = SessionStateStore(redis)
    state.transition(SessionState.CAPTCHA)
    with pytest.raises(ValueError):
        state.transition(SessionState.AUTHENTICATED)
    state.reset()
    assert state.get() is SessionState.UNKNOWN


def test_parallel_burst_only_one_permission() -> None:
    from concurrent.futures import ThreadPoolExecutor

    redis = fakeredis.FakeRedis()
    limiter = SlidingWindowLimiter(redis)

    def attempt() -> bool:
        try:
            limiter.acquire()
            return True
        except BudgetExhausted:
            return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(lambda _: attempt(), range(20))) == 1


@pytest.mark.asyncio
async def test_missing_probe_is_unknown_and_does_not_call() -> None:
    from unittest.mock import AsyncMock

    from botmonedas.browser.keepalive import probe_session

    client = fakeredis.FakeRedis()
    probe = AsyncMock()
    state = SessionStateStore(client)
    breaker = PersistentBreaker(client)
    assert await probe_session("", probe, state, breaker) == "unknown"
    probe.assert_not_awaited()
    assert not breaker.is_open()


@pytest.mark.asyncio
async def test_captcha_opens_breaker_and_persists_state() -> None:
    from unittest.mock import AsyncMock

    from botmonedas.browser.keepalive import probe_session

    client = fakeredis.FakeRedis()
    state = SessionStateStore(client)
    breaker = PersistentBreaker(client)
    assert (
        await probe_session("/fixture", AsyncMock(return_value=(458, "")), state, breaker)
        == "captcha"
    )
    assert state.get() == SessionState.CAPTCHA
    assert breaker.is_open()
