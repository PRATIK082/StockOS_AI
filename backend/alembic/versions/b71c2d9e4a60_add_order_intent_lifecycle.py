"""add durable order intent lifecycle

Revision ID: b71c2d9e4a60
Revises: f7d8e9a0b1c2
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "b71c2d9e4a60"
down_revision: Union[str, None] = "f7d8e9a0b1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.create_table(
        "order_intents",
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("broker", sa.String(length=32), nullable=False),
        sa.Column("account_ref", sa.String(length=96), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("limit_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("broker_order_id", sa.String(length=128), nullable=True),
        sa.Column("risk_reservation_id", sa.String(length=128), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("reconciliation_required", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_order_intent_user_key"),
    )
    op.create_index("ix_order_intents_user_id", "order_intents", ["user_id"])
    op.create_index("ix_order_intents_user_status", "order_intents", ["user_id", "status"])
    op.create_index("ix_order_intents_broker_order", "order_intents", ["broker", "broker_order_id"])
    op.create_table(
        "order_lifecycle_events",
        sa.Column("intent_id", sa.String(length=32), nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["intent_id"], ["order_intents.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("intent_id", "event_key", name="uq_order_event_key"),
    )
    op.create_index("ix_order_lifecycle_events_intent_id", "order_lifecycle_events", ["intent_id"])

def downgrade() -> None:
    op.drop_index("ix_order_lifecycle_events_intent_id", table_name="order_lifecycle_events")
    op.drop_table("order_lifecycle_events")
    op.drop_index("ix_order_intents_broker_order", table_name="order_intents")
    op.drop_index("ix_order_intents_user_status", table_name="order_intents")
    op.drop_index("ix_order_intents_user_id", table_name="order_intents")
    op.drop_table("order_intents")
