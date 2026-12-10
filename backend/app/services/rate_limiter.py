from typing import Tuple, Dict
import redis
from app.core.time import utc_now

class RateLimiter:
    """
    Rate limiting using Fixed Window algorithm.

    How it works:
    - Each user gets a counter in Redis
    - Counter tracks requests in current time window
    - If counter >= limit, block request
    - Counter auto-resets when window expires
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self._check_and_increment = redis_client.register_script(
            """
            local current = redis.call("GET", KEYS[1])

            if current and tonumber(current) >= tonumber(ARGV[1]) then
                return {0, tonumber(current)}
            end

            local count = redis.call("INCR", KEYS[1])
            redis.call("EXPIRE", KEYS[1], ARGV[2])

            return {1, count}
            """
        )

    def check_rate_limit(
        self,
        identifier: str,      # user_id or IP address
        limit: int = 100,     # max requests allowed
        window: int = 3600    # time window in seconds (1 hour)
    ) -> Tuple[bool, Dict]:
        """
        Check if request should be allowed or blocked.

        Args:
            identifier: Unique identifier (user_id, IP, API key)
            limit: Maximum requests allowed in window
            window: Time window in seconds

        Returns:
            (is_allowed, info_dict)

        Example:
            allowed, info = limiter.check_rate_limit("user_123", 100, 3600)
            if allowed:
                # Process request
            else:
                # Return 429 error
        """

        # Create Redis key
        # Format: rate_limit:{identifier}:{window_start_timestamp}
        current_window = self._get_current_window(window)
        key = f"rate_limit:{identifier}:{current_window}"

        ttl = max(1, self._get_window_reset_time(window) - int(utc_now().timestamp()))

        allowed_flag, current_count = self._check_and_increment(
            keys=[key],
            args=[limit, ttl]
        )

        if not allowed_flag:
            return False, {
                "allowed": False,
                "limit": limit,
                "current": current_count,
                "remaining": 0,
                "reset_at": self._get_window_reset_time(window),
                "retry_after": self._get_retry_after(window)
            }

        return True, {
            "allowed": True,
            "limit": limit,
            "current": current_count,
            "remaining": limit - current_count,
            "reset_at": self._get_window_reset_time(window),
            "retry_after": 0
        }

    def _get_current_window(self, window_seconds: int) -> int:
        """
        Get current time window start timestamp.

        Example with window=3600 (1 hour):
        - 14:00:00 to 14:59:59 → window = 14:00:00 timestamp
        - 15:00:00 to 15:59:59 → window = 15:00:00 timestamp

        This ensures all requests in same hour use same key.
        """
        now = int(utc_now().timestamp())
        return (now // window_seconds) * window_seconds

    def _get_window_reset_time(self, window_seconds: int) -> int:
        """Get timestamp when current window expires"""
        current_window = self._get_current_window(window_seconds)
        return current_window + window_seconds

    def _get_retry_after(self, window_seconds: int) -> int:
        """Get seconds until window resets"""
        reset_time = self._get_window_reset_time(window_seconds)
        now = int(utc_now().timestamp())
        return max(0, reset_time - now)

    def get_user_stats(self, identifier: str, window: int = 3600) -> Dict:
        """
        Get current usage stats for a user.
        Used by dashboard to show analytics.
        """
        current_window = self._get_current_window(window)
        key = f"rate_limit:{identifier}:{current_window}"

        current_count = self.redis.get(key)
        current_count = int(current_count) if current_count else 0

        return {
            "identifier": identifier,
            "requests_made": current_count,
            "window_start": current_window,
            "window_end": current_window + window,
            "time_until_reset": self._get_retry_after(window)
        }

    def reset_user_limit(self, identifier: str, window: int = 3600):
        """
        Manually reset a user's rate limit.
        Useful for testing or admin overrides.
        """
        current_window = self._get_current_window(window)
        key = f"rate_limit:{identifier}:{current_window}"
        self.redis.delete(key)
        return {"message": f"Reset rate limit for {identifier}"}