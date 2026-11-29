"""add agent_executions table

Revision ID: e4a1b2c3d4e5
Revises: d91f3a8e4c12
Create Date: 2026-11-30 00:57:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "e4a1b2c3d4e5"
down_revision: Union[str, None] = "d91f3a8e4c12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_executions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workflow_id", sa.String(36), nullable=False, index=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("agent_name", sa.String(100), nullable=False, index=True),
        sa.Column("trigger_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, index=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("input_summary", sa.Text(), nullable=True),
        sa.Column("output_summary", sa.Text(), nullable=True),
        sa.Column("error_category", sa.String(100), nullable=True),
        sa.Column("parent_execution_id", sa.String(36), nullable=True, index=True),
    )


def downgrade() -> None:
    op.drop_table("agent_executions")
