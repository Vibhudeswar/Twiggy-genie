"""Add full delivery address fields and order confirmation address binding.

Revision ID: a1b2c3d4e5f6
Revises: 09016ee27e0c
Create Date: 2026-12-22 01:48:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "09016ee27e0c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("addresses") as batch_op:
        batch_op.add_column(sa.Column("full_name", sa.String(length=120), server_default="", nullable=False))
        batch_op.add_column(sa.Column("phone", sa.String(length=24), server_default="", nullable=False))
        batch_op.add_column(sa.Column("house_number", sa.String(length=64), server_default="", nullable=False))
        batch_op.add_column(sa.Column("building", sa.String(length=120), server_default="", nullable=False))
        batch_op.add_column(sa.Column("area", sa.String(length=120), server_default="", nullable=False))
        batch_op.add_column(sa.Column("state", sa.String(length=64), server_default="", nullable=False))
        batch_op.add_column(sa.Column("pin_code", sa.String(length=16), server_default="", nullable=False))
        batch_op.add_column(sa.Column("delivery_instructions", sa.String(length=255), server_default="", nullable=False))

    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.add_column(sa.Column("address_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_order_confirmations_address_id",
            "addresses",
            ["address_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.drop_constraint("fk_order_confirmations_address_id", type_="foreignkey")
        batch_op.drop_column("address_id")

    with op.batch_alter_table("addresses") as batch_op:
        batch_op.drop_column("delivery_instructions")
        batch_op.drop_column("pin_code")
        batch_op.drop_column("state")
        batch_op.drop_column("area")
        batch_op.drop_column("building")
        batch_op.drop_column("house_number")
        batch_op.drop_column("phone")
        batch_op.drop_column("full_name")
