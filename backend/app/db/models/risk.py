"""Durable account-level and trading-day risk ledger models.

Risk ledger rows are scoped by user + broker + non-secret account alias.
Reservations are account-scoped so open exposure carries across trading dates;
daily P&L records are date-scoped using the India exchange calendar date.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import CoreModel


class RiskAccountState(CoreModel):
    """Current account risk state; reserved exposure survives day boundaries."""

    __tablename__ = "risk_account_states"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "broker", "account_ref", name="uq_risk_account_scope"
        ),
    )

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    # Alias/reference only; never store API keys, tokens, passwords or raw secrets.
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    reserved_risk: Mapped[Decimal] = mapped_column(
        Numeric(20, 4), nullable=False, default=0
    )
    halted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    halt_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class RiskDailyState(CoreModel):
    """India-trading-date realised/unrealised P&L and loss-limit state."""

    __tablename__ = "risk_daily_states"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "broker",
            "account_ref",
            "trade_date",
            name="uq_risk_daily_scope",
        ),
    )

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False, default=0)
    fees_paid: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False, default=0)
    unrealized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False, default=0)
    unrealized_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_daily_loss: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class RiskLedgerEntry(CoreModel):
    """Append-only, idempotent risk/P&L event record."""

    __tablename__ = "risk_ledger_entries"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "broker",
            "account_ref",
            "trade_date",
            "idempotency_key",
            name="uq_risk_ledger_idempotency",
        ),
    )

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    reference_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class RiskReservation(CoreModel):
    """Account-wide exposure reservation for a proposed order/position."""

    __tablename__ = "risk_reservations"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "broker",
            "account_ref",
            "intent_id",
            name="uq_risk_reservation_intent",
        ),
    )

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    intent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ACTIVE"
    )  # ACTIVE | COMMITTED | RELEASED | REJECTED
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
