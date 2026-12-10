import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis

from app.core.config import get_settings
from app.services.rate_limiter import RateLimiter


@pytest.fixture
def redis_client():
    settings = get_settings()
    client = redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=int(os.getenv("REDIS_TEST_DB", str(settings.redis_db))),
        password=settings.redis_password,
        decode_responses=True,
    )
    try:
        client.ping()
    except redis.ConnectionError:
        pytest.skip("Redis is not available on 127.0.0.1:6379")

    client.flushdb()
    yield client
    client.flushdb()
    client.close()


def test_sequential_requests_enforce_limit(redis_client):
    limiter = RateLimiter(redis_client)

    allowed_results = []
    for _ in range(12):
        allowed, _ = limiter.check_rate_limit("sequential-user", limit=10, window=60)
        allowed_results.append(allowed)

    assert allowed_results == [True] * 10 + [False] * 2


def test_concurrent_requests_never_exceed_limit(redis_client):
    limiter = RateLimiter(redis_client)

    def make_request(_):
        return limiter.check_rate_limit("concurrent-user", limit=10, window=60)[0]

    with ThreadPoolExecutor(max_workers=100) as executor:
        results = list(executor.map(make_request, range(100)))

    assert results.count(True) == 10
    assert results.count(False) == 90


def test_window_expiration_resets_counter(redis_client):
    limiter = RateLimiter(redis_client)

    allowed, info = limiter.check_rate_limit("expiring-user", limit=1, window=1)
    assert allowed is True
    assert info["current"] == 1

    allowed, _ = limiter.check_rate_limit("expiring-user", limit=1, window=1)
    assert allowed is False

    time.sleep(1.1)

    allowed, info = limiter.check_rate_limit("expiring-user", limit=1, window=1)
    assert allowed is True
    assert info["current"] == 1


def test_multiple_identifiers_have_independent_limits(redis_client):
    limiter = RateLimiter(redis_client)

    for _ in range(2):
        allowed, _ = limiter.check_rate_limit("user-a", limit=2, window=60)
        assert allowed is True

    allowed, _ = limiter.check_rate_limit("user-a", limit=2, window=60)
    assert allowed is False

    allowed, info = limiter.check_rate_limit("user-b", limit=2, window=60)
    assert allowed is True
    assert info["current"] == 1
