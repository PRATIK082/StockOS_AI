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


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # Risk ledger models were previously registered in SQLAlchemy metadata but
    # were not represented in the Alembic history. Create them for migration-
    # managed installations, while tolerating tables already created by the
    # application's metadata.create_all bootstrap.
    if not _table_exists("risk_account_states"):
        op.create_table(
            "risk_account_states",
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("broker", sa.String(32), nullable=False),
            sa.Column("account_ref", sa.String(96), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
            sa.Column("reserved_risk", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("halted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("halt_reason", sa.Text(), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("user_id", "broker", "account_ref", name="uq_risk_account_scope"),
        )
        op.create_index("ix_risk_account_states_user_id", "risk_account_states", ["user_id"])

    if not _table_exists("risk_daily_states"):
        op.create_table(
            "risk_daily_states",
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("broker", sa.String(32), nullable=False),
            sa.Column("account_ref", sa.String(96), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("realized_pnl", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("fees_paid", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("unrealized_pnl", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("unrealized_as_of", sa.DateTime(timezone=True), nullable=True),
            sa.Column("max_daily_loss", sa.Numeric(20, 4), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("user_id", "broker", "account_ref", "trade_date", name="uq_risk_daily_scope"),
        )
        op.create_index("ix_risk_daily_states_user_id", "risk_daily_states", ["user_id"])
        op.create_index("ix_risk_daily_states_trade_date", "risk_daily_states", ["trade_date"])

    if not _table_exists("risk_ledger_entries"):
        op.create_table(
            "risk_ledger_entries",
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("broker", sa.String(32), nullable=False),
            sa.Column("account_ref", sa.String(96), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("event_type", sa.String(32), nullable=False),
            sa.Column("amount", sa.Numeric(20, 4), nullable=False, server_default="0"),
            sa.Column("idempotency_key", sa.String(128), nullable=False),
            sa.Column("reference_id", sa.String(128), nullable=True),
            sa.Column("payload_json", sa.Text(), nullable=True),
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("user_id", "broker", "account_ref", "trade_date", "idempotency_key",
                                name="uq_risk_ledger_idempotency"),
        )
        op.create_index("ix_risk_ledger_entries_user_id", "risk_ledger_entries", ["user_id"])
        op.create_index("ix_risk_ledger_entries_trade_date", "risk_ledger_entries", ["trade_date"])

    if not _table_exists("risk_reservations"):
        op.create_table(
            "risk_reservations",
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("broker", sa.String(32), nullable=False),
            sa.Column("account_ref", sa.String(96), nullable=False),
            sa.Column("trade_date", sa.Date(), nullable=False),
            sa.Column("intent_id", sa.String(128), nullable=False),
            sa.Column("amount", sa.Numeric(20, 4), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
            sa.Column("reason", sa.String(500), nullable=True),
            sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("user_id", "broker", "account_ref", "intent_id",
                                name="uq_risk_reservation_intent"),
        )
        op.create_index("ix_risk_reservations_user_id", "risk_reservations", ["user_id"])
        op.create_index("ix_risk_reservations_trade_date", "risk_reservations", ["trade_date"])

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
