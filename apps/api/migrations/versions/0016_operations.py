"""recovery codes, backups, alerts, and release verification

Revision ID: 0016_operations
Revises: 0015_publishing
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_operations"
down_revision = "0015_publishing"
branch_labels = None
depends_on = None


def _add(table: str, column: sa.Column) -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return
    names = {item["name"] for item in inspector.get_columns(table)}
    if column.name not in names:
        op.add_column(table, column)


def upgrade():
    _add("repository_snapshots", sa.Column("staged_files", sa.Integer(), nullable=False, server_default="0"))
    _add("repository_snapshots", sa.Column("unstaged_files", sa.Integer(), nullable=False, server_default="0"))
    _add("release_records", sa.Column("verification_result", sa.Text()))
    _add("release_records", sa.Column("duration_seconds", sa.Integer()))
    _add("release_records", sa.Column("previous_version", sa.String(32)))
    op.create_table(
        "recovery_codes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code_hash"),
    )
    op.create_table(
        "backup_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(36)),
    )
    op.create_table(
        "alert_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("alert_key", sa.String(160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("alert_events")
    op.drop_table("backup_records")
    op.drop_table("recovery_codes")
