"""Persist interview sessions and ordered transcripts."""

import sqlalchemy as sa
from alembic import op

revision = "b615a76c9e20"
down_revision = "2372944a3ed1"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("interview_sessions"):
        return  # Local startup may already have run create_all.
    op.create_table(
        "interview_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("student_id", sa.String(255), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("setup", sa.JSON(), nullable=False),
        sa.Column("current", sa.JSON()),
        sa.Column("turns", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON()),
    )


def downgrade():
    op.drop_table("interview_sessions")
