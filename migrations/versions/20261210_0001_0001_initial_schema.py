"""initial schema: users, categories, transactions, assets, goals

Revision ID: 0001
Revises:
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TX_TYPE = ("income", "expense")
SPEND_GROUP = ("needs", "wants", "savings")
MONEY = sa.Numeric(16, 2)
NOW = sa.text("CURRENT_TIMESTAMP")


def _is_pg() -> bool:
    return op.get_context().dialect.name == "postgresql"


def _enum(name: str, values: tuple[str, ...], create: bool):
    # tx_type dipakai di 2 tabel: di Postgres tipe enum hanya dibuat oleh tabel pertama (create=True).
    if _is_pg():
        return postgresql.ENUM(*values, name=name, create_type=create)
    return sa.Enum(*values, name=name)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("google_sub", sa.String(128), nullable=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("picture", sa.String(1024), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("dependents", sa.Integer(), nullable=False),
        sa.Column("emergency_months", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("google_sub", name="uq_users_google_sub"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("type", _enum("tx_type", TX_TYPE, create=True), nullable=False),
        sa.Column("group", _enum("spend_group", SPEND_GROUP, create=True), nullable=True),
        sa.Column("icon", sa.String(16), nullable=False),
        sa.Column("monthly_budget", MONEY, nullable=True),
        sa.UniqueConstraint("user_id", "name", "type", name="uq_category_user_name_type"),
    )
    op.create_index("ix_categories_user_id", "categories", ["user_id"])

    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("type", _enum("tx_type", TX_TYPE, create=False), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source", sa.String(120), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("payment_method", sa.String(40), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_transactions_user_id", "transactions", ["user_id"])
    op.create_index("ix_transactions_occurred_at", "transactions", ["occurred_at"])

    op.create_table(
        "assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("value", MONEY, nullable=False),
        sa.Column("is_liquid", sa.Boolean(), nullable=False),
        sa.Column("is_emergency_fund", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_assets_user_id", "assets", ["user_id"])

    op.create_table(
        "goals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("target_amount", MONEY, nullable=False),
        sa.Column("saved_amount", MONEY, nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("monthly_contribution", MONEY, nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_goals_user_id", "goals", ["user_id"])


def downgrade() -> None:
    for table in ("goals", "assets", "transactions", "categories", "users"):
        op.drop_table(table)
    if _is_pg():
        op.execute("DROP TYPE IF EXISTS spend_group")
        op.execute("DROP TYPE IF EXISTS tx_type")
