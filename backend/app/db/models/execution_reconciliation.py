"""Durable broker execution and reconciliation evidence."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import CoreModel


class BrokerExecutionTrade(CoreModel):
    """Broker fill imported once; used to derive StockOS expected positions."""
    __tablename__ = "broker_execution_trades"
    __table_args__ = (
        UniqueConstraint("user_id", "broker", "account_ref", "trade_id",
                         name="uq_execution_trade_scope_id"),
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    trade_id: Mapped[str] = mapped_column(String(128), nullable=False)
    broker_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    client_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intent_id: Mapped[str] = mapped_column(String(32), ForeignKey("order_intents.id"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    product: Mapped[str] = mapped_column(String(16), nullable=False, default="CNC")
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False, default=0)
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False, default=0)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BrokerReconciliationReport(CoreModel):
    """Immutable summary of one broker/account reconciliation pass."""
    __tablename__ = "broker_reconciliation_reports"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    account_ref: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # RECONCILED | HALTED
    reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    orders_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trades_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    positions_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_orders: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unresolved_orders: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    differences_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
