import asyncio

import pytest
import redis
from fastapi import HTTPException
from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import reset_rate_limit
from app.core.config import clear_settings_cache, get_settings
from app.core.security import ApiKeyValidator, hash_api_key
from app.middleware.rate_limit import RateLimitMiddleware


@pytest.fixture(autouse=True)
def reset_config(monkeypatch):
    for name in (
        "REDIS_FAIL_MODE",
        "POSTGRES_PASSWORD_FILE",
        "REDIS_PASSWORD_FILE",
        "ADMIN_RESET_TOKEN_FILE",
        "TRUSTED_PROXIES",
        "VALID_API_KEY_HASHES",
        "ADMIN_RESET_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    clear_settings_cache()
    yield
    clear_settings_cache()


def make_request(path="/api/data", headers=None, client=("127.0.0.1", 12345)):
    raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": raw_headers,
            "query_string": b"",
            "client": client,
            "server": ("127.0.0.1", 8000),
            "scheme": "http",
        }
    )


async def pass_request(request):
    return JSONResponse(status_code=200, content={"ok": True})


@pytest.mark.parametrize("fail_mode,expected_status", [
    ("open", 200),
    ("closed", 503),
])
def test_redis_unavailable_fail_policy(monkeypatch, fail_mode, expected_status):
    monkeypatch.setenv("REDIS_FAIL_MODE", fail_mode)
    clear_settings_cache()

    def unavailable_sync():
        raise redis.ConnectionError("Redis unavailable")

    async def app(scope, receive, send):
        pass

    import app.middleware.rate_limit as middleware_module

    monkeypatch.setattr(
        middleware_module,
        "get_redis_client",
        unavailable_sync,
    )
    middleware = RateLimitMiddleware(app, limit=10, window=60)

    response = asyncio.run(
        middleware.dispatch(make_request(), pass_request)
    )

    assert response.status_code == expected_status
    if fail_mode == "open":
        assert response.headers["X-RateLimit-Degraded"] == "true"


def test_invalid_redis_fail_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("REDIS_FAIL_MODE", "sometimes")
    clear_settings_cache()

    with pytest.raises(ValueError, match="REDIS_FAIL_MODE"):
        get_settings()


@pytest.mark.parametrize(
    "name,value,expected_message",
    [
        ("APP_ENV", "prod", "APP_ENV"),
        ("VALID_API_KEY_HASHES", "not-a-sha256-hash", "VALID_API_KEY_HASHES"),
    ],
)
def test_invalid_security_configuration_is_rejected(
    monkeypatch,
    name,
    value,
    expected_message,
):
    monkeypatch.setenv(name, value)
    clear_settings_cache()

    with pytest.raises(ValueError, match=expected_message):
        get_settings()


def test_invalid_api_key_is_rejected_without_redis(monkeypatch):
    valid_key = "valid-test-key"
    monkeypatch.setenv("VALID_API_KEY_HASHES", hash_api_key(valid_key))
    clear_settings_cache()

    async def app(scope, receive, send):
        pass

    import app.middleware.rate_limit as middleware_module

    def should_not_connect():
        raise AssertionError("Redis must not be contacted for an invalid API key")

    monkeypatch.setattr(
        middleware_module,
        "get_redis_client",
        should_not_connect,
    )
    middleware = RateLimitMiddleware(app, limit=10, window=60)

    response = asyncio.run(
        middleware.dispatch(
            make_request(headers={"X-API-Key": "invalid-test-key"}),
            pass_request,
        )
    )

    assert response.status_code == 401
    assert response.body


def test_database_failure_is_not_labeled_as_invalid_api_key(monkeypatch):
    class UnavailableSession:
        def query(self, model):
            raise SQLAlchemyError("database unavailable")

        def close(self):
            pass

    import app.middleware.rate_limit as middleware_module

    monkeypatch.setattr(middleware_module, "SessionLocal", UnavailableSession)
    middleware = RateLimitMiddleware(lambda scope, receive, send: None)
    request = make_request(headers={"X-API-Key": "valid-test-key"})

    response = asyncio.run(middleware.dispatch(request, pass_request))

    assert response.status_code == 503
    assert request.state.rate_limit_decision == "unavailable"


def test_api_key_creation_database_failure_returns_service_unavailable(monkeypatch):
    from app.api.routes import APIKeyCreateRequest, create_key

    monkeypatch.setenv("ADMIN_RESET_TOKEN", "test-admin-token")
    clear_settings_cache()

    class UnavailableSession:
        def query(self, model):
            raise SQLAlchemyError("database unavailable")

        def rollback(self):
            self.rolled_back = True

    db = UnavailableSession()
    request = make_request(
        path="/api/keys",
        headers={"X-Admin-Token": "test-admin-token"},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            create_key(
                APIKeyCreateRequest(owner_id="owner-a"),
                request,
                db,
            )
        )

    assert exc.value.status_code == 503
    assert db.rolled_back


def test_valid_api_key_is_hashed_for_identifier(monkeypatch):
    raw_key = "valid-test-key"
    validator = ApiKeyValidator([hash_api_key(raw_key)])

    assert validator.validate(raw_key)
    identifier = validator.identifier(raw_key)
    assert raw_key not in identifier
    assert identifier.startswith("api_key:")
    assert hash_api_key(raw_key) not in identifier or len(identifier) < 64


def test_spoofed_forwarded_header_is_ignored(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1")
    clear_settings_cache()

    async def app(scope, receive, send):
        pass

    middleware = RateLimitMiddleware(app, limit=10, window=60)
    request = make_request(
        client=("10.0.0.5", 12345),
        headers={"X-Forwarded-For": "198.51.100.10"},
    )

    result = middleware._get_identifier(request)
    assert result[0] == "ip:10.0.0.5"
    assert middleware._get_client_ip(request) == "10.0.0.5"


def test_forwarded_header_from_trusted_proxy_is_accepted(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1")
    clear_settings_cache()

    async def app(scope, receive, send):
        pass

    middleware = RateLimitMiddleware(app, limit=10, window=60)
    request = make_request(
        client=("127.0.0.1", 12345),
        headers={"X-Forwarded-For": "198.51.100.10, 127.0.0.1"},
    )

    result = middleware._get_identifier(request)
    assert result[0] == "ip:198.51.100.10"
    assert middleware._get_client_ip(request) == "198.51.100.10"


def test_reset_request_requires_admin_token(monkeypatch):
    monkeypatch.setenv("ADMIN_RESET_TOKEN", "test-admin-token")
    clear_settings_cache()

    request = make_request(
        path="/api/reset/ip:127.0.0.1",
        headers={},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(reset_rate_limit("ip:127.0.0.1", request))

    assert exc.value.status_code == 401


def test_reset_request_rejects_invalid_admin_token(monkeypatch):
    monkeypatch.setenv("ADMIN_RESET_TOKEN", "test-admin-token")
    clear_settings_cache()

    request = make_request(
        path="/api/reset/ip:127.0.0.1",
        headers={"X-Admin-Token": "wrong-token"},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(reset_rate_limit("ip:127.0.0.1", request))

    assert exc.value.status_code == 401


def test_reset_request_rejects_invalid_identifier(monkeypatch):
    monkeypatch.setenv("ADMIN_RESET_TOKEN", "test-admin-token")
    clear_settings_cache()

    request = make_request(
        path="/api/reset/../../bad",
        headers={"X-Admin-Token": "test-admin-token"},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(reset_rate_limit("../../bad", request))

    assert exc.value.status_code == 400


def test_production_settings_read_secrets_from_files(tmp_path, monkeypatch):
    secrets = {
        "POSTGRES_PASSWORD": "database-file-secret",
        "REDIS_PASSWORD": "redis-file-secret",
        "ADMIN_RESET_TOKEN": "admin-file-secret-that-is-long-enough",
    }
    for name, value in secrets.items():
        secret_path = tmp_path / f"{name.lower()}.txt"
        secret_path.write_text(value, encoding="utf-8")
        monkeypatch.setenv(f"{name}_FILE", str(secret_path))

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("POSTGRES_USER", "app")
    monkeypatch.setenv("POSTGRES_DB", "test_db")
    monkeypatch.setenv("POSTGRES_HOST", "postgres")
    monkeypatch.setenv("REDIS_HOST", "redis")
    clear_settings_cache()

    settings = get_settings()

    from sqlalchemy.engine import make_url

    assert make_url(settings.database_url).password is not None
    assert settings.redis_password == secrets["REDIS_PASSWORD"]
    assert settings.admin_reset_token == secrets["ADMIN_RESET_TOKEN"]
