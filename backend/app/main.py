from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from contextlib import asynccontextmanager
import logging

from app.core.redis import get_redis_client, close_redis_client
from app.core.logging_config import configure_logging
from app.core.metrics import (
    render_prometheus_metrics,
    set_dependency_availability,
)
from app.middleware.observability import ObservabilityMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.core.database import engine
from app.api import routes
from app.core.config import get_settings
import redis
from sqlalchemy.exc import SQLAlchemyError

configure_logging()
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("application_starting")
    try:
        get_redis_client()
        set_dependency_availability("redis", True)
    except (redis.RedisError, OSError, TimeoutError) as exc:
        set_dependency_availability("redis", False)
        logger.warning(
            "redis_startup_check_failed",
            extra={"event_fields": {"exception_type": type(exc).__name__}},
        )
    yield  # App runs here
    logger.info("application_shutting_down")
    close_redis_client()

# Create FastAPI app
app = FastAPI(
    title="API Rate Limiter",
    description="Production-ready rate limiting service",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ADD RATE LIMITING MIDDLEWARE
app.add_middleware(
    RateLimitMiddleware,
    limit=10,      # 10 requests (low for testing)
    window=60      # per 60 seconds (1 minute)
)
app.add_middleware(ObservabilityMiddleware)

app.include_router(routes.router)

# Root endpoint
@app.get("/")
async def root():
    return {
        "message": "API Rate Limiter is running!",
        "status": "healthy",
        "version": "1.0.0",
        "endpoints": {
            "docs": "/docs",
            "health": "/health",
            "test_redis": "/test-redis",
            "api_data": "/api/data"
        }
    }

# Health check
@app.get("/health")
async def health_check():
    redis_status = "healthy"
    database_status = "healthy"
    try:
        get_redis_client().ping()
        set_dependency_availability("redis", True)
    except (redis.RedisError, OSError, TimeoutError):
        redis_status = "unavailable"
        set_dependency_availability("redis", False)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
            set_dependency_availability("postgresql", True)
    except SQLAlchemyError:
        database_status = "unavailable"
        set_dependency_availability("postgresql", False)
    status = "healthy"
    if redis_status != "healthy" or database_status != "healthy":
        status = "degraded"
    return {
        "status": status,
        "redis": redis_status,
        "database": database_status,
        "backend": "healthy",
    }


@app.get("/ready")
async def readiness_check():
    health = await health_check()
    if health["status"] != "healthy":
        return JSONResponse(status_code=503, content=health)
    return health


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics():
    body, content_type = render_prometheus_metrics()
    return Response(content=body, media_type=content_type)

# Test Redis connection
@app.get("/test-redis")
async def test_redis():
    """Test if Redis is working"""
    try:
        redis_client = get_redis_client()

        # Set a test key
        redis_client.set("test_key", "Hello from Redis!")

        # Get the test key
        value = redis_client.get("test_key")

        # Increment a counter
        redis_client.incr("test_counter")
        counter = redis_client.get("test_counter")

        return {
            "status": "success",
            "message": "Redis is working perfectly!",
            "test_value": value,
            "counter": counter
        }
    except (redis.RedisError, OSError, TimeoutError):
        return {
            "status": "error",
            "message": "Redis is unavailable"
        }

# Example API endpoint (will be rate-limited later)
@app.get("/api/data")
async def get_data():
    """This endpoint will be rate-limited"""
    return {
        "message": "This endpoint will be rate-limited",
        "data": [1, 2, 3, 4, 5]
    }
# Test rate limiter logic
@app.get("/test-rate-limiter")
async def test_rate_limiter():
    """Test rate limiting logic without middleware"""
    from app.services.rate_limiter import RateLimiter

    try:
        redis_client = get_redis_client()
        limiter = RateLimiter(redis_client)

        # Test with limit of 5 requests per minute
        test_user = "test_user_123"
        allowed, info = limiter.check_rate_limit(
            identifier=test_user,
            limit=5,
            window=60
        )
    except (redis.RedisError, OSError, TimeoutError):
        return JSONResponse(
            status_code=503,
            content={"status": "error", "message": "Redis is unavailable"},
        )

    if allowed:
        return {
            "status": "allowed",
            "message": f"Request {info['current']}/{info['limit']} allowed",
            "info": info
        }
    else:
        return {
            "status": "blocked",
            "message": f"Rate limit exceeded! Try again in {info['retry_after']} seconds",
            "info": info
        }

# Get user stats
@app.get("/stats/{identifier}")
async def get_stats(identifier: str):
    """Get rate limit stats for a user"""
    from app.services.rate_limiter import RateLimiter

    try:
        redis_client = get_redis_client()
        limiter = RateLimiter(redis_client)
        return limiter.get_user_stats(identifier, window=60)
    except (redis.RedisError, OSError, TimeoutError):
        return JSONResponse(
            status_code=503,
            content={"status": "error", "message": "Redis is unavailable"},
        )