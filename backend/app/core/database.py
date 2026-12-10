from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from contextlib import contextmanager
from collections.abc import Generator
from app.core.config import get_settings

# Database URL
DATABASE_URL = get_settings().database_url

# Create engine
engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=300,
)

# Session factory
SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)

def get_db() -> Generator[Session, None, None]:
    """
    Dependency for FastAPI endpoints.

    Usage:
        @app.get("/api/violations")
        def get_violations(db: Session = Depends(get_db)):
            violations = db.query(RateLimitViolation).all()
            return violations
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@contextmanager
def db_session() -> Generator[Session, None, None]:
    """
    Context manager for database sessions.

    Usage:
        with db_session() as db:
            violation = RateLimitViolation(identifier="user_123")
            db.add(violation)
            db.commit()
    """
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def seed_tiers():
    """
    Add default rate limit tiers to database.
    """
    from app.models.database import RateLimitConfig

    with db_session() as db:
        tiers = [
            ("free", 10, 60, "Free tier: 10 requests per minute"),
            ("pro", 100, 60, "Pro tier: 100 requests per minute"),
            ("enterprise", 1000, 60, "Enterprise tier: 1000 requests per minute"),
        ]
        for tier_name, requests_limit, window_seconds, description in tiers:
            existing = (
                db.query(RateLimitConfig)
                .filter(RateLimitConfig.tier_name == tier_name)
                .first()
            )
            if existing is None:
                db.add(RateLimitConfig(
                    tier_name=tier_name,
                    requests_limit=requests_limit,
                    window_seconds=window_seconds,
                    description=description,
                ))
            elif existing.description is None:
                existing.description = description
        db.commit()
        print("Seeded default rate limit tiers")
