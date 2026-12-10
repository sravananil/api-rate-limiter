"""Use timezone-aware UTC timestamps for persisted application data.

Revision ID: 20261208_0002
Revises: 20261207_0001
"""

from alembic import op
from sqlalchemy import DateTime, inspect
import sqlalchemy as sa


revision = "20261208_0002"
down_revision = "20261207_0001"
branch_labels = None
depends_on = None


TIMESTAMP_COLUMNS = {
    "rate_limit_configs": ("created_at",),
    "api_keys": ("created_at", "expires_at", "revoked_at", "last_used"),
    "rate_limit_violations": ("violation_time",),
}


def _convert_timestamps(timezone: bool) -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name, column_names in TIMESTAMP_COLUMNS.items():
        if table_name not in existing_tables:
            continue

        columns = {
            column["name"]: column["type"]
            for column in inspector.get_columns(table_name)
        }
        for column_name in column_names:
            column_type = columns.get(column_name)
            if not isinstance(column_type, DateTime) or column_type.timezone == timezone:
                continue

            target_type = sa.DateTime(timezone=timezone)
            op.alter_column(
                table_name,
                column_name,
                existing_type=column_type,
                type_=target_type,
                postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
            )


def upgrade() -> None:
    _convert_timestamps(timezone=True)


def downgrade() -> None:
    _convert_timestamps(timezone=False)
