"""dompet (wallets), buku mutasi dompet, dan transactions.wallet_id

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(16, 2)
NOW = sa.text("CURRENT_TIMESTAMP")


def upgrade() -> None:
    op.create_table(
        "wallets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("icon", sa.String(16), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("monthly_allocation", MONEY, nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_wallets_user_id", "wallets", ["user_id"])

    op.create_table(
        "wallet_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wallet_id", sa.Integer(), sa.ForeignKey("wallets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("transaction_id", sa.Integer(), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("counterpart_wallet_id", sa.Integer(), sa.ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("period", sa.String(7), nullable=True),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("wallet_id", "kind", "period", "counterpart_wallet_id", name="uq_wallet_entry_period"),
    )
    op.create_index("ix_wallet_entries_user_id", "wallet_entries", ["user_id"])
    op.create_index("ix_wallet_entries_wallet_id", "wallet_entries", ["wallet_id"])
    op.create_index("ix_wallet_entries_transaction_id", "wallet_entries", ["transaction_id"])
    op.create_index("ix_wallet_entries_occurred_at", "wallet_entries", ["occurred_at"])

    # batch_alter_table: di SQLite membuat ulang tabel, di PostgreSQL menjadi ALTER TABLE biasa
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("wallet_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_transactions_wallet_id", "wallets", ["wallet_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_transactions_wallet_id", ["wallet_id"])


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.drop_index("ix_transactions_wallet_id")
        batch.drop_constraint("fk_transactions_wallet_id", type_="foreignkey")
        batch.drop_column("wallet_id")
    op.drop_table("wallet_entries")
    op.drop_table("wallets")
