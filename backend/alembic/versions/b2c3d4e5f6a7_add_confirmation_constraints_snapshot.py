"""Add confirmation constraint and item snapshot columns for strict checkout revalidation.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-22 16:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.add_column(sa.Column("max_budget", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("budget_strict", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column("max_eta", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("allow_over_default_budget", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column("items_snapshot", json_type, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.drop_column("items_snapshot")
        batch_op.drop_column("allow_over_default_budget")
        batch_op.drop_column("max_eta")
        batch_op.drop_column("budget_strict")
        batch_op.drop_column("max_budget")
