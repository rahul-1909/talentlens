"""Per-organisation monthly AI judge budget.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(
            sa.Column("llm_monthly_budget_usd", sa.Double(), nullable=False, server_default="100")
        )
    # Month-to-date spend is summed per org on every batch: keep it an index lookup.
    op.create_index("ix_batches_org_created", "batches", ["org_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_batches_org_created", table_name="batches")
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_column("llm_monthly_budget_usd")
