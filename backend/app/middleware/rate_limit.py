from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from typing import Callable
import logging
import redis
import ipaddress
from sqlalchemy.exc import SQLAlchemyError

from app.core.redis import get_redis_client
from app.core.config import get_settings, ip_matches_trusted_proxy
from app.core.database import SessionLocal
from app.core.security import ApiKeyValidator, hash_api_key
from app.models.database import APIKey, RateLimitConfig, RateLimitViolation
from app.core.time import as_utc, utc_now
from app.services.rate_limiter import RateLimiter
from app.core.metrics import (
    record_rate_limit_event,
    set_dependency_availability,
)

logger = logging.getLogger(__name__)

class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Middleware that intercepts ALL requests and applies rate limiting.

    Runs BEFORE your actual API endpoint handlers.
    """

    def __init__(self, app, limit: int = 100, window: int = 3600):
        super().__init__(app)
        self.limit = limit      # Max requests per window
        self.window = window    # Time window in seconds
        self.settings = get_settings()
        self.api_key_validator = ApiKeyValidator(self.settings.valid_api_key_hashes)

    async def dispatch(self, request: Request, call_next: Callable):
        """
        This runs for EVERY incoming request.

        Flow:
        1. Extract user identifier (API key or IP)
        2. Check rate limit in Redis
        3. If allowed → continue to endpoint
        4. If blocked → return 429 error
        """

        # Skip rate limiting for health check and docs
        if request.url.path in [
            "/health",
            "/ready",
            "/metrics",
            "/docs",
            "/openapi.json",
            "/redoc",
        ]:
            return await call_next(request)

        # Validate API keys before Redis or endpoint processing.
        identifier_or_error = self._get_identifier(request)
        if isinstance(identifier_or_error, JSONResponse):
            if not getattr(request.state, "rate_limit_decision", None):
                request.state.rate_limit_decision = "invalid_api_key"
            return identifier_or_error
        identifier, limit, window, api_key_record = identifier_or_error
        if api_key_record is not None:
            request.state.api_key_authenticated = True
            request.state.api_key_tier = api_key_record.tier

        # Check rate limit
        try:
            redis_client = get_redis_client()
            limiter = RateLimiter(redis_client)

            allowed, info = limiter.check_rate_limit(
                identifier=identifier,
                limit=limit,
                window=window
            )
        except (redis.RedisError, OSError, TimeoutError) as exc:
            record_rate_limit_event("redis_failure")
            set_dependency_availability("redis", False)
            logger.warning(
                "redis_unavailable_while_applying_rate_limit",
                extra={"event_fields": {"exception_type": type(exc).__name__}},
            )
            if self.settings.redis_fail_mode == "closed":
                request.state.rate_limit_decision = "unavailable"
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": "Rate limit service unavailable",
                        "message": "Request rejected because rate limiting is unavailable.",
                    },
                    headers={"Retry-After": "1"},
                )

            response = await call_next(request)
            request.state.rate_limit_decision = "degraded"
            record_rate_limit_event("degraded_allowed")
            response.headers["X-RateLimit-Degraded"] = "true"
            return response
        set_dependency_availability("redis", True)

        if not allowed:
            request.state.rate_limit_decision = "rejected"
            record_rate_limit_event("rate_limited")
            self._record_violation(
                request=request,
                identifier=identifier,
                info=info,
                api_key_record=api_key_record,
                tier=(
                    api_key_record.tier
                    if api_key_record is not None
                    else "anonymous"
                ),
            )
            try:
                self._increment_usage_counter(
                    identifier,
                    "rejected",
                    window,
                )
            except (redis.RedisError, OSError, TimeoutError):
                record_rate_limit_event("redis_failure")
                set_dependency_availability("redis", False)
            # Request blocked - return 429 Too Many Requests
            return JSONResponse(
                status_code=429,
                content={
                    "error": "Rate limit exceeded",
                    "message": f"Too many requests. Limit: {limit} per {window} seconds.",
                    "limit": info["limit"],
                    "current": info["current"],
                    "remaining": info["remaining"],
                    "reset_at": info["reset_at"],
                    "retry_after": info["retry_after"]
                },
                headers={
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(info["reset_at"]),
                    "Retry-After": str(info["retry_after"])
                }
            )

        # Request allowed - continue to endpoint
        response = await call_next(request)
        request.state.rate_limit_decision = "allowed"

        # Add rate limit headers to response
        response.headers["X-RateLimit-Limit"] = str(info["limit"])
        response.headers["X-RateLimit-Remaining"] = str(info["remaining"])
        response.headers["X-RateLimit-Reset"] = str(info["reset_at"])
        try:
            self._increment_usage_counter(
                identifier,
                "allowed",
                window,
            )
        except (redis.RedisError, OSError, TimeoutError):
            record_rate_limit_event("redis_failure")
            set_dependency_availability("redis", False)

        return response

    @staticmethod
    def _increment_usage_counter(identifier: str, outcome: str, window: int) -> None:
        client = get_redis_client()
        key = f"metrics:{identifier}"
        pipeline = client.pipeline(transaction=True)
        pipeline.hincrby(key, outcome, 1)
        pipeline.expire(key, max(window, 60))
        pipeline.execute()

    def _get_identifier(self, request: Request):
        """
        Extract user identifier from request.

        Priority:
        1. API key (from X-API-Key header)
        2. User ID (if authenticated)
        3. IP address (fallback)
        """

        # Check for API key
        api_key = request.headers.get("X-API-Key")
        if api_key:
            if self.settings.valid_api_key_hashes:
                if not self.api_key_validator.validate(api_key):
                    return JSONResponse(
                        status_code=401,
                        content={
                            "error": "Invalid API key",
                            "message": "The supplied API key is invalid.",
                        },
                    )
            db = SessionLocal()
            try:
                set_dependency_availability("postgresql", True)
                record = (
                    db.query(APIKey)
                    .filter(APIKey.key_hash == hash_api_key(api_key))
                    .first()
                )
                if (
                    record is None
                    or not record.is_active
                    or record.revoked_at is not None
                    or (
                        record.expires_at is not None
                        and as_utc(record.expires_at) <= utc_now()
                    )
                ):
                    db.close()
                    return JSONResponse(
                        status_code=401,
                        content={
                            "error": "Invalid API key",
                            "message": "The supplied API key is invalid, revoked, or expired.",
                        },
                    )

                tier = (
                    db.query(RateLimitConfig)
                    .filter(RateLimitConfig.tier_name == record.tier)
                    .first()
                )
                limit = tier.requests_limit if tier is not None else self.limit
                window = tier.window_seconds if tier is not None else self.window
                identifier = f"api_key:{record.key_hash[:32]}"
                request.state.api_key_id = record.id
                request.state.api_key_owner_id = record.user_id
                request.state.api_key_tier = record.tier
                return identifier, limit, window, record
            except SQLAlchemyError as exc:
                set_dependency_availability("postgresql", False)
                record_rate_limit_event("database_failure")
                request.state.rate_limit_decision = "unavailable"
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": "Database unavailable",
                        "message": "API authentication is temporarily unavailable.",
                    },
                )
            finally:
                db.close()

        client_ip = self._get_client_ip(request)
        return f"ip:{client_ip}", self.limit, self.window, None

    def _get_client_ip(self, request: Request) -> str:
        client_ip = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded and ip_matches_trusted_proxy(
            client_ip,
            self.settings.trusted_proxies,
        ):
            candidates = [
                candidate.strip()
                for candidate in forwarded.split(",")
                if candidate.strip()
            ]
            for candidate in reversed(candidates):
                try:
                    ipaddress.ip_address(candidate)
                except ValueError:
                    continue
                if not ip_matches_trusted_proxy(candidate, self.settings.trusted_proxies):
                    client_ip = candidate
                    break
        return client_ip

    def _record_violation(
        self,
        request: Request,
        identifier: str,
        info: dict,
        api_key_record: APIKey | None,
        tier: str,
    ) -> None:
        db = SessionLocal()
        try:
            violation = RateLimitViolation(
                api_key_id=api_key_record.id if api_key_record is not None else None,
                identifier=identifier,
                endpoint=request.url.path,
                violation_time=utc_now(),
                request_count=info["current"],
                limit_exceeded=max(0, info["current"] - info["limit"]),
                tier=tier,
                ip_address=self._get_client_ip(request),
                user_agent=request.headers.get("user-agent"),
            )
            db.add(violation)
            db.commit()
        except SQLAlchemyError:
            set_dependency_availability("postgresql", False)
            record_rate_limit_event("database_failure")
            db.rollback()
            logger.warning(
                "database_unavailable_while_recording_rate_limit_violation",
                extra={"event_fields": {"exception_type": type(exc).__name__}},
            )
        finally:
            db.close()