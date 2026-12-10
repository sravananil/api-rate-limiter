import redis
import logging
from typing import Optional
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Redis client singleton
redis_client: Optional[redis.Redis] = None

def get_redis_client() -> redis.Redis:
    """
    Get Redis client instance.
    Creates connection if not exists.
    """
    global redis_client

    if redis_client is None:
        settings = get_settings()
        redis_client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )

        # Test connection
        try:
            redis_client.ping()
            logger.info("redis_connected")
        except redis.ConnectionError as e:
            logger.warning(
                "redis_connection_failed",
                extra={"event_fields": {"exception_type": type(e).__name__}},
            )
            raise

    return redis_client

def close_redis_client():
    """Close Redis connection"""
    global redis_client
    if redis_client:
        redis_client.close()
        redis_client = None
