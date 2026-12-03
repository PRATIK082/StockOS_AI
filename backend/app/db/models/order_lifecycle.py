"""Durable order intent and append-only lifecycle event models."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import CoreModel


class OrderIntent(CoreModel):
    """One client intent, persisted before any broker side effect."""
    __tablename__ = "order_intents"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_order_intent_user_key"),
        Index("ix_order_intents_user_status", "user_id", "status"),
        Index("ix_order_intents_broker_order", "broker", "broker_order_id"),
        Index("uq_order_intents_client_order_id", "client_order_id", unique=True),
    )

    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), nullable=False, index=True)
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED")
    broker_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Stable client-generated correlation passed to broker adapters.
    client_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    filled_quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False, default=0)
    average_fill_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    initial_risk_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    risk_reservation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciliation_required: Mapped[bool] = mapped_column(default=False, nullable=False)


class OrderLifecycleEvent(CoreModel):
    """Append-only order transition history."""
    __tablename__ = "order_lifecycle_events"
    __table_args__ = (UniqueConstraint("intent_id", "event_key", name="uq_order_event_key"),)

    intent_id: Mapped[str] = mapped_column(String(32), ForeignKey("order_intents.id"), nullable=False, index=True)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
