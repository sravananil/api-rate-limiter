from datetime import datetime

from sqlalchemy.orm import Session

from app.core.security import generate_api_key, hash_api_key
from app.core.time import as_utc, utc_now
from app.models.database import APIKey


def create_api_key(
    db: Session,
    owner_id: str,
    label: str | None = None,
    tier: str = "free",
    expires_at: datetime | None = None,
) -> tuple[APIKey, str]:
    raw_key = generate_api_key()
    record = APIKey(
        key_hash=hash_api_key(raw_key),
        user_id=owner_id,
        label=label,
        tier=tier,
        is_active=True,
        expires_at=as_utc(expires_at) if expires_at is not None else None,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, raw_key


def validate_api_key(db: Session, raw_key: str) -> APIKey | None:
    record = (
        db.query(APIKey)
        .filter(APIKey.key_hash == hash_api_key(raw_key))
        .first()
    )
    if record is None:
        return None
    if not record.is_active or record.revoked_at is not None:
        return None
    if record.expires_at is not None and as_utc(record.expires_at) <= utc_now():
        return None
    return record


def revoke_api_key(db: Session, record: APIKey) -> APIKey:
    record.is_active = False
    record.revoked_at = utc_now()
    db.commit()
    db.refresh(record)
    return record


def rotate_api_key(
    db: Session,
    record: APIKey,
    expires_at: datetime | None = None,
) -> tuple[APIKey, str]:
    revoke_api_key(db, record)
    return create_api_key(
        db,
        owner_id=record.user_id,
        label=record.label,
        tier=record.tier,
        expires_at=expires_at,
    )
