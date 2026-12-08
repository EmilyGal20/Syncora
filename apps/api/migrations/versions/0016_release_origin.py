"""release origin

Revision ID: 0016_release_origin
Revises: 0015_publishing
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_release_origin"
down_revision = "0015_publishing"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "release_records" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("release_records")}
    if "origin" not in columns:
        op.add_column("release_records", sa.Column("origin", sa.String(16), nullable=False, server_default="github"))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "release_records" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("release_records")}
    if "origin" in columns:
        op.drop_column("release_records", "origin")
