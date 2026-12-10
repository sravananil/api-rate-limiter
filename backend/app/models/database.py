from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey
from sqlalchemy.orm import declarative_base, relationship
from app.core.time import utc_now

Base = declarative_base()

class RateLimitConfig(Base):
    """
    Stores rate limit configurations for different tiers.

    Example:
    - Free tier: 10 requests/minute
    - Pro tier: 100 requests/minute
    - Enterprise: 1000 requests/minute
    """
    __tablename__ = "rate_limit_configs"

    id = Column(Integer, primary_key=True, index=True)
    tier_name = Column(String, unique=True, index=True)  # "free", "pro", "enterprise"
    requests_limit = Column(Integer)                      # Max requests allowed
    window_seconds = Column(Integer)                      # Time window (e.g., 60 = 1 minute)
    description = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    def __repr__(self):
        return f"<RateLimitConfig {self.tier_name}: {self.requests_limit}/{self.window_seconds}s>"


class RateLimitViolation(Base):
    """
    Logs every time someone exceeds their rate limit.

    Use cases:
    - Analytics: "How many violations per day?"
    - Security: "Which IPs are attacking us?"
    - Billing: "Should we upgrade this user to Pro?"
    """
    __tablename__ = "rate_limit_violations"

    id = Column(Integer, primary_key=True, index=True)
    api_key_id = Column(Integer, ForeignKey("api_keys.id"), nullable=True, index=True)
    identifier = Column(String, index=True)           # "ip:192.168.1.1" or "user_123"
    endpoint = Column(String)                          # "/api/data"
    violation_time = Column(DateTime(timezone=True), default=utc_now, index=True)
    request_count = Column(Integer)                    # How many they tried (e.g., 15 when limit is 10)
    limit_exceeded = Column(Integer)                   # How much over (e.g., 5)
    tier = Column(String, default="free")              # Which tier they were on
    ip_address = Column(String, nullable=True)         # Their IP
    user_agent = Column(String, nullable=True)         # Browser/client info
    api_key = relationship("APIKey", back_populates="violations")

    def __repr__(self):
        return f"<Violation {self.identifier} at {self.violation_time}>"


class APIKey(Base):
    """
    Stores API keys for authentication.
    Each key is associated with a tier (free/pro/enterprise).
    """
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    key_hash = Column(String, unique=True, index=True)  # SHA256 hash of actual key
    user_id = Column(String, index=True)                # "user_123"
    label = Column(String, nullable=True)
    tier = Column(String, default="free")               # "free", "pro", "enterprise"
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    last_used = Column(DateTime(timezone=True), nullable=True)
    requests_today = Column(Integer, default=0)         # Counter for analytics
    violations = relationship("RateLimitViolation", back_populates="api_key")

    def __repr__(self):
        return f"<APIKey {self.user_id} ({self.tier})>"