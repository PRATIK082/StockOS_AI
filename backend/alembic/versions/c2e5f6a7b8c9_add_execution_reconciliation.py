"""add client correlation, broker fills and reconciliation reports

Revision ID: c2e5f6a7b8c9
Revises: b71c2d9e4a60
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c2e5f6a7b8c9"
down_revision: Union[str, None] = "b71c2d9e4a60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("order_intents", sa.Column("client_order_id", sa.String(64), nullable=True))
    op.add_column("order_intents", sa.Column("filled_quantity", sa.Numeric(20, 6), nullable=False, server_default="0"))
    op.add_column("order_intents", sa.Column("average_fill_price", sa.Numeric(20, 6), nullable=True))
    op.add_column("order_intents", sa.Column("initial_risk_amount", sa.Numeric(20, 6), nullable=True))
    op.execute("""UPDATE order_intents SET initial_risk_amount = (
        SELECT amount FROM risk_reservations WHERE risk_reservations.intent_id = order_intents.id LIMIT 1
    ) WHERE initial_risk_amount IS NULL""")
    op.execute("UPDATE order_intents SET client_order_id = id WHERE client_order_id IS NULL")
    op.create_index("uq_order_intents_client_order_id", "order_intents", ["client_order_id"], unique=True)

    op.create_table(
        "broker_execution_trades",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("broker", sa.String(32), nullable=False),
        sa.Column("account_ref", sa.String(96), nullable=False),
        sa.Column("trade_id", sa.String(128), nullable=False),
        sa.Column("broker_order_id", sa.String(128), nullable=False),
        sa.Column("client_order_id", sa.String(64), nullable=True),
        sa.Column("intent_id", sa.String(32), sa.ForeignKey("order_intents.id"), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("product", sa.String(16), nullable=False, server_default="CNC"),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("price", sa.Numeric(20, 6), nullable=False),
        sa.Column("fees", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("realized_pnl", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "broker", "account_ref", "trade_id", name="uq_execution_trade_scope_id"),
    )
    op.create_index("ix_broker_execution_trades_user_id", "broker_execution_trades", ["user_id"])
    op.create_index("ix_broker_execution_trades_intent_id", "broker_execution_trades", ["intent_id"])

    op.create_table(
        "broker_reconciliation_reports",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("broker", sa.String(32), nullable=False),
        sa.Column("account_ref", sa.String(96), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reconciled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("orders_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("trades_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("positions_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched_orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_trades", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unresolved_orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("differences_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_broker_reconciliation_reports_user_id", "broker_reconciliation_reports", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_broker_reconciliation_reports_user_id", table_name="broker_reconciliation_reports")
    op.drop_table("broker_reconciliation_reports")
    op.drop_index("ix_broker_execution_trades_intent_id", table_name="broker_execution_trades")
    op.drop_index("ix_broker_execution_trades_user_id", table_name="broker_execution_trades")
    op.drop_table("broker_execution_trades")
    op.drop_index("uq_order_intents_client_order_id", table_name="order_intents")
    op.drop_column("order_intents", "initial_risk_amount")
    op.drop_column("order_intents", "average_fill_price")
    op.drop_column("order_intents", "filled_quantity")
    op.drop_column("order_intents", "client_order_id")
