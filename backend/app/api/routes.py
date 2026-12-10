from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, Field
import hmac
import re
import redis
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.core.redis import get_redis_client
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import hash_api_key
from app.core.time import as_utc, utc_now
from app.services.api_key_service import (
    create_api_key,
    revoke_api_key,
    rotate_api_key,
)
from app.models.database import APIKey, RateLimitConfig
from app.models.database import RateLimitViolation
from app.services.rate_limiter import RateLimiter

router = APIRouter(prefix="/api", tags=["Rate Limiter API"])


class APIKeyCreateRequest(BaseModel):
    owner_id: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=200)
    tier: str = "free"
    expires_at: datetime | None = None


class TierUpdateRequest(BaseModel):
    requests_limit: int = Field(gt=0)
    window_seconds: int = Field(gt=0)


def require_admin(request: Request) -> None:
    settings = get_settings()
    supplied = request.headers.get("X-Admin-Token")
    if (
        not settings.admin_reset_token
        or not supplied
        or not hmac.compare_digest(supplied, settings.admin_reset_token)
    ):
        raise HTTPException(status_code=401, detail="Admin authentication is required.")


def require_current_api_key(request: Request) -> tuple[int, str]:
    api_key_id = getattr(request.state, "api_key_id", None)
    owner_id = getattr(request.state, "api_key_owner_id", None)
    if api_key_id is None or owner_id is None:
        raise HTTPException(status_code=401, detail="A valid API key is required.")
    return api_key_id, owner_id


@router.post("/keys")
async def create_key(payload: APIKeyCreateRequest, request: Request, db: Session = Depends(get_db)):
    require_admin(request)
    try:
        tier = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == payload.tier).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if tier is None:
        raise HTTPException(status_code=400, detail="Unknown rate-limit tier.")
    expires_at = as_utc(payload.expires_at) if payload.expires_at is not None else None
    if expires_at is not None and expires_at <= utc_now():
        raise HTTPException(status_code=400, detail="Expiration must be in the future.")
    try:
        record, raw_key = create_api_key(
            db,
            owner_id=payload.owner_id,
            label=payload.label,
            tier=payload.tier,
            expires_at=expires_at,
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")

    return {
        "id": record.id,
        "owner_id": record.user_id,
        "label": record.label,
        "tier": record.tier,
        "expires_at": record.expires_at,
        "raw_key": raw_key,
        "warning": "Store this key securely. It will not be shown again.",
    }


@router.get("/keys")
async def list_keys(request: Request, db: Session = Depends(get_db)):
    _, owner_id = require_current_api_key(request)
    try:
        records = db.query(APIKey).filter(APIKey.user_id == owner_id).order_by(APIKey.created_at.desc()).all()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return [
        {
            "id": record.id,
            "label": record.label,
            "tier": record.tier,
            "is_active": record.is_active,
            "created_at": record.created_at,
            "expires_at": record.expires_at,
            "revoked_at": record.revoked_at,
        }
        for record in records
    ]


@router.delete("/keys/{key_id}")
async def revoke_key(key_id: int, request: Request, db: Session = Depends(get_db)):
    _, owner_id = require_current_api_key(request)
    try:
        record = db.query(APIKey).filter(APIKey.id == key_id).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if record is None:
        raise HTTPException(status_code=404, detail="API key not found.")

    supplied_admin = request.headers.get("X-Admin-Token")
    is_admin = False
    settings = get_settings()
    if supplied_admin and settings.admin_reset_token:
        is_admin = hmac.compare_digest(supplied_admin, settings.admin_reset_token)
    if not is_admin and record.user_id != owner_id:
        raise HTTPException(status_code=403, detail="You do not own this API key.")

    try:
        revoke_api_key(db, record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return {"id": record.id, "is_active": False, "revoked": True}


@router.post("/keys/{key_id}/rotate")
async def rotate_key(key_id: int, request: Request, db: Session = Depends(get_db)):
    _, owner_id = require_current_api_key(request)
    try:
        record = db.query(APIKey).filter(APIKey.id == key_id).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if record is None:
        raise HTTPException(status_code=404, detail="API key not found.")
    if record.user_id != owner_id:
        raise HTTPException(status_code=403, detail="You do not own this API key.")
    try:
        replacement, raw_key = rotate_api_key(db, record)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return {
        "id": replacement.id,
        "revoked_key_id": key_id,
        "tier": replacement.tier,
        "expires_at": replacement.expires_at,
        "raw_key": raw_key,
        "warning": "Store this key securely. It will not be shown again.",
    }


@router.get("/subscription")
async def get_subscription(request: Request, db: Session = Depends(get_db)):
    _, owner_id = require_current_api_key(request)
    tier_name = getattr(request.state, "api_key_tier", "free")
    try:
        tier = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == tier_name).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if tier is None:
        raise HTTPException(status_code=503, detail="Tier configuration unavailable.")

    identifier = f"api_key:{hash_api_key(request.headers['X-API-Key'])[:32]}"
    usage = {"identifier": identifier, "tier": tier_name}
    try:
        redis_client = get_redis_client()
        usage.update(RateLimiter(redis_client).get_user_stats(identifier, window=tier.window_seconds))
    except (redis.RedisError, OSError, TimeoutError):
        usage["usage_available"] = False
    else:
        usage["usage_available"] = True

    usage["owner_id"] = owner_id
    usage["requests_limit"] = tier.requests_limit
    usage["window_seconds"] = tier.window_seconds
    return usage


@router.get("/tiers")
async def list_tiers(db: Session = Depends(get_db)):
    try:
        tiers = db.query(RateLimitConfig).order_by(RateLimitConfig.tier_name.asc()).all()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return [
        {
            "tier_name": tier.tier_name,
            "requests_limit": tier.requests_limit,
            "window_seconds": tier.window_seconds,
            "description": tier.description,
        }
        for tier in tiers
    ]


@router.get("/metrics")
async def get_metrics(request: Request, db: Session = Depends(get_db)):
    _, owner_id = require_current_api_key(request)
    tier_name = getattr(request.state, "api_key_tier", "free")
    try:
        tier = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == tier_name).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if tier is None:
        raise HTTPException(status_code=503, detail="Tier configuration unavailable.")

    identifier = f"api_key:{hash_api_key(request.headers['X-API-Key'])[:32]}"
    try:
        redis_client = get_redis_client()
        counts = redis_client.hgetall(f"metrics:{identifier}")
        usage = RateLimiter(redis_client).get_user_stats(
            identifier,
            window=tier.window_seconds,
        )
    except (redis.RedisError, OSError, TimeoutError):
        raise HTTPException(status_code=503, detail="Usage metrics unavailable.")

    allowed = int(counts.get("allowed", 0))
    rejected = int(counts.get("rejected", 0))
    return {
        "owner_id": owner_id,
        "identifier": identifier,
        "tier": tier_name,
        "allowed_requests": allowed,
        "rejected_requests": rejected,
        "total_requests": allowed + rejected,
        "requests_made": usage["requests_made"],
        "remaining": max(0, tier.requests_limit - usage["requests_made"]),
        "requests_limit": tier.requests_limit,
        "window_seconds": tier.window_seconds,
        "time_until_reset": usage["time_until_reset"],
    }


@router.get("/violations")
async def get_violations(
    request: Request,
    limit: int = 50,
    db: Session = Depends(get_db),
):
    _, owner_id = require_current_api_key(request)
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="Limit must be between 1 and 200.")
    try:
        records = (
            db.query(RateLimitViolation)
            .join(APIKey)
            .filter(APIKey.user_id == owner_id)
            .order_by(RateLimitViolation.violation_time.desc())
            .limit(limit)
            .all()
        )
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable.")

    return [
        {
            "id": record.id,
            "timestamp": record.violation_time,
            "endpoint": record.endpoint,
            "tier": record.tier,
            "request_count": record.request_count,
            "limit_exceeded": record.limit_exceeded,
            "ip_address": record.ip_address,
            "user_agent": record.user_agent,
        }
        for record in records
    ]


@router.put("/admin/tiers/{tier_name}")
async def update_tier(tier_name: str, payload: TierUpdateRequest, request: Request, db: Session = Depends(get_db)):
    require_admin(request)
    try:
        tier = db.query(RateLimitConfig).filter(RateLimitConfig.tier_name == tier_name).first()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    if tier is None:
        raise HTTPException(status_code=404, detail="Tier not found.")
    try:
        tier.requests_limit = payload.requests_limit
        tier.window_seconds = payload.window_seconds
        db.commit()
        db.refresh(tier)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return {
        "tier_name": tier.tier_name,
        "requests_limit": tier.requests_limit,
        "window_seconds": tier.window_seconds,
    }

@router.get("/stats/{identifier}")
async def get_user_stats(identifier: str):
    """
    Get rate limit stats for a user.

    Example: GET /api/stats/ip:192.168.1.1
    """
    try:
        redis_client = get_redis_client()
        limiter = RateLimiter(redis_client)
        return limiter.get_user_stats(identifier, window=60)
    except (redis.RedisError, OSError, TimeoutError):
        raise HTTPException(
            status_code=503,
            detail="Rate limit service unavailable.",
        )

@router.post("/test-rate-limit")
async def test_rate_limit():
    """
    Dummy endpoint to test rate limiting.
    Make 11 requests to see blocking in action.
    """
    return {
        "message": "Request successful!",
        "tip": "Make 10+ requests in 1 minute to see rate limiting"
    }

@router.delete("/reset/{identifier}")
async def reset_rate_limit(identifier: str, request: Request):
    """
    Reset rate limit for a user (admin endpoint).
    Useful for testing.
    """
    settings = get_settings()
    supplied_token = request.headers.get("X-Admin-Token")
    if not settings.admin_reset_token or not supplied_token:
        raise HTTPException(
            status_code=401,
            detail="Admin authentication is required.",
        )
    if not hmac.compare_digest(supplied_token, settings.admin_reset_token):
        raise HTTPException(
            status_code=401,
            detail="Invalid admin authentication.",
        )

    if len(identifier) > 200 or not re.fullmatch(r"[A-Za-z0-9:_\-.]+", identifier):
        raise HTTPException(
            status_code=400,
            detail="Invalid rate-limit identifier.",
        )

    try:
        redis_client = get_redis_client()
        limiter = RateLimiter(redis_client)
        return limiter.reset_user_limit(identifier, window=60)
    except (redis.RedisError, OSError, TimeoutError):
        raise HTTPException(
            status_code=503,
            detail="Rate limit service unavailable.",
        )
