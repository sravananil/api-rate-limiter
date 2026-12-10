"""Phase 3 database-backed API keys and tier configuration

Revision ID: 20261207_0001
Revises:
"""

from alembic import op
from sqlalchemy import inspect
import sqlalchemy as sa

from app.models.database import Base


revision = "20261207_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)

    inspector = inspect(bind)
    existing_columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in ("api_keys", "rate_limit_violations")
    }

    if "label" not in existing_columns["api_keys"]:
        op.add_column("api_keys", sa.Column("label", sa.String(), nullable=True))
    if "expires_at" not in existing_columns["api_keys"]:
        op.add_column("api_keys", sa.Column("expires_at", sa.DateTime(), nullable=True))
    if "revoked_at" not in existing_columns["api_keys"]:
        op.add_column("api_keys", sa.Column("revoked_at", sa.DateTime(), nullable=True))
    if "api_key_id" not in existing_columns["rate_limit_violations"]:
        op.add_column(
            "rate_limit_violations",
            sa.Column(
                "api_key_id",
                sa.Integer(),
                sa.ForeignKey("api_keys.id"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    raise RuntimeError(
        "Destructive schema downgrade is disabled to protect persisted application data."
    )
