from datetime import timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi import Request
from sqlalchemy.engine import make_url

from app.core.database import SessionLocal
from app.core.config import get_settings
from app.core.security import hash_api_key
from app.core.time import utc_now
from app.models.database import APIKey, RateLimitConfig, RateLimitViolation
from app.services.api_key_service import (
    create_api_key,
    revoke_api_key,
    rotate_api_key,
    validate_api_key,
)


@pytest.fixture
def db():
    database_name = make_url(get_settings().database_url).database
    if not database_name or not database_name.endswith("_test"):
        pytest.fail(
            "Database-backed tests require a database name ending in '_test'; "
            "refusing to delete application data."
        )

    session = SessionLocal()
    session.query(RateLimitViolation).delete()
    session.query(APIKey).delete()
    for name, limit, window in (
        ("free", 10, 60),
        ("pro", 100, 60),
        ("enterprise", 1000, 60),
    ):
        tier = (
            session.query(RateLimitConfig)
            .filter(RateLimitConfig.tier_name == name)
            .first()
        )
        if tier is None:
            session.add(RateLimitConfig(
                tier_name=name,
                requests_limit=limit,
                window_seconds=window,
            ))
        else:
            tier.requests_limit = limit
            tier.window_seconds = window
    session.commit()
    yield session
    session.query(RateLimitViolation).delete()
    session.query(APIKey).delete()
    session.commit()
    session.close()


def test_create_key_stores_hash_not_raw_key(db):
    record, raw_key = create_api_key(db, "owner-a", "test key", "free")

    assert record.key_hash == hash_api_key(raw_key)
    assert raw_key not in record.key_hash
    assert db.query(APIKey).filter(APIKey.id == record.id).one() is not None


def test_validate_expired_revoked_and_active_keys(db):
    active, active_raw = create_api_key(db, "owner-a", "active", "free")
    assert validate_api_key(db, active_raw) is not None


def test_naive_expiration_is_interpreted_as_utc(db):
    expiration = (utc_now() + timedelta(days=1)).replace(tzinfo=None)
    record, raw_key = create_api_key(
        db,
        "owner-a",
        "naive expiration",
        "free",
        expires_at=expiration,
    )

    assert record.expires_at is not None
    assert record.expires_at.tzinfo is not None
    assert record.expires_at.utcoffset() == timezone.utc.utcoffset(record.expires_at)
    assert validate_api_key(db, raw_key) is record

    expired, expired_raw = create_api_key(
        db,
        "owner-a",
        "expired",
        "free",
        expires_at=utc_now() - timedelta(seconds=1),
    )
    assert expired.id != 0
    assert validate_api_key(db, expired_raw) is None

    revoked, revoked_raw = create_api_key(db, "owner-a", "revoked", "free")
    revoke_api_key(db, revoked)
    assert validate_api_key(db, revoked_raw) is None


def test_rotation_revokes_old_key_and_creates_new_owner_key(db):
    old, old_raw = create_api_key(db, "owner-a", "rotated", "pro")
    replacement, new_raw = rotate_api_key(db, old)

    assert validate_api_key(db, old_raw) is None
    assert validate_api_key(db, new_raw) is replacement
    assert replacement.user_id == "owner-a"
    assert replacement.tier == "pro"
    assert replacement.id != old.id


def test_tier_change_is_reflected_in_database(db):
    record, raw_key = create_api_key(db, "owner-a", "tier", "free")
    tier = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == "free").one()
    tier.requests_limit = 25
    tier.window_seconds = 30
    db.commit()

    updated = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == "free").one()
    assert updated.requests_limit == 25
    assert updated.window_seconds == 30
    assert validate_api_key(db, raw_key) is not None
    assert record.tier == "free"


def test_database_connection_failure_is_detected():
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError

    engine = create_engine(
        "postgresql://invalid:invalid@127.0.0.1:59999/invalid",
        connect_args={"connect_timeout": 1},
    )
    with pytest.raises(OperationalError):
        engine.connect()


def test_key_cannot_be_revoked_by_another_owner(db):
    from app.api.routes import revoke_key

    record, _ = create_api_key(db, "owner-a", "owned key", "free")
    request = Request({
        "type": "http",
        "method": "DELETE",
        "path": f"/api/keys/{record.id}",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    })
    request.state.api_key_id = 999
    request.state.api_key_owner_id = "owner-b"

    with pytest.raises(HTTPException) as exc:
        import asyncio
        asyncio.run(revoke_key(record.id, request, db))

    assert exc.value.status_code == 403


def test_admin_key_creation_requires_admin_token(db):
    from app.api.routes import APIKeyCreateRequest, create_key

    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/api/keys",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    })

    with pytest.raises(HTTPException) as exc:
        import asyncio
        asyncio.run(create_key(
            APIKeyCreateRequest(owner_id="owner-a", tier="free"),
            request,
            db,
        ))

    assert exc.value.status_code == 401


def test_database_key_controls_tier_limit(db):
    record, raw_key = create_api_key(db, "owner-a", "pro key", "pro")
    from app.middleware.rate_limit import RateLimitMiddleware

    async def app(scope, receive, send):
        pass

    raw_headers = [
        (b"x-api-key", raw_key.encode("ascii")),
    ]
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/data",
        "headers": raw_headers,
        "query_string": b"",
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    })

    middleware = RateLimitMiddleware(app, limit=10, window=60)
    identifier, limit, window, resolved = middleware._get_identifier(request)

    assert resolved is not None
    assert resolved.id == record.id
    assert identifier.startswith("api_key:")
    assert limit == 100
    assert window == 60
