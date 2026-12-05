"""Transactional coordinator for durable order intents, risk reservations and broker I/O.

The coordinator deliberately refuses live brokers. Broker submission is an external
side effect and therefore occurs only after the intent and risk reservation commit.
A timeout after dispatch becomes UNKNOWN and retains its reservation until reconciled.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.brokers.factory import get_broker
from app.brokers.interface import BrokerSide, OrderType, ProductType
from app.core.config import get_settings
from app.services.order_lifecycle import OrderLifecycleService
from app.services.risk.risk_ledger import RiskLedgerService


def _status(value: str) -> str:
    return {
        "pending": "ACKNOWLEDGED",
        "accepted": "ACKNOWLEDGED",
        "partially_filled": "PARTIALLY_FILLED",
        "filled": "FILLED",
        "cancelled": "CANCELLED",
        "rejected": "REJECTED",
        "expired": "EXPIRED",
    }.get(str(value).lower(), "UNKNOWN")


class DurableOrderCoordinator:
    """Coordinates DB transactions around broker side effects.

    The account_ref is a non-secret broker account alias. risk_amount must be
    calculated by the caller's deterministic stop/quantity risk model.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.lifecycle = OrderLifecycleService(session)
        self.risk = RiskLedgerService(session)

    async def submit(
        self, *, user_id: str, broker_name: str, account_ref: str,
        idempotency_key: str, symbol: str, side: str, quantity: Decimal,
        order_type: str, limit_price: Decimal | None, risk_amount: Decimal,
        max_daily_loss: Decimal,
    ) -> dict[str, Any]:
        settings = get_settings()
        if settings.execution_mode != "PAPER" or broker_name.lower() != "paper":
            raise RuntimeError("Durable coordinator currently permits PAPER mode only; live execution is disabled")
        if risk_amount <= 0:
            raise ValueError("risk_amount must be positive and derived by deterministic risk controls")

        async with self.session.begin():
            intent, duplicate = await self.lifecycle.create_intent(
                user_id=user_id, broker=broker_name, account_ref=account_ref,
                idempotency_key=idempotency_key, symbol=symbol, side=side,
                quantity=quantity, order_type=order_type, limit_price=limit_price,
            )
            if duplicate:
                return {"intent_id": intent.id, "status": intent.status, "duplicate": True,
                        "reconciliation_required": intent.reconciliation_required}
            reservation = await self.risk.reserve(
                user_id=user_id, broker=broker_name, account_ref=account_ref,
                intent_id=intent.id, amount=risk_amount, max_daily_loss=max_daily_loss,
            )
            if not reservation["allowed"]:
                await self.lifecycle.transition(
                    intent_id=intent.id, user_id=user_id, to_status="REJECTED",
                    event_key="risk-rejected", error=reservation.get("reason"),
                )
                return {"intent_id": intent.id, "status": "REJECTED", "reason": reservation.get("reason")}
            await self.lifecycle.transition(
                intent_id=intent.id, user_id=user_id, to_status="RISK_RESERVED",
                event_key="risk-reserved",
            )
            intent.risk_reservation_id = intent.id
            intent.initial_risk_amount = Decimal(str(risk_amount))

        # No database transaction is held over broker network I/O.
        async with self.session.begin():
            await self.lifecycle.transition(
                intent_id=intent.id, user_id=user_id, to_status="SUBMITTING",
                event_key="submit-dispatched",
            )

        broker = get_broker(name="paper", user_id=user_id, session=self.session, account_ref=account_ref)
        try:
            result = await broker.place_order(
                symbol=symbol, side=BrokerSide(side.upper()), product=ProductType.CNC,
                order_type=OrderType(order_type.upper()), quantity=Decimal(str(quantity)),
                price=Decimal(str(limit_price)) if limit_price is not None else None,
                client_order_id=intent.client_order_id,
            )
        except Exception as exc:
            async with self.session.begin():
                await self.lifecycle.transition(
                    intent_id=intent.id, user_id=user_id, to_status="UNKNOWN",
                    event_key="broker-exception", error=str(exc),
                )
            return {"intent_id": intent.id, "status": "UNKNOWN", "reconciliation_required": True}

        mapped = _status(result.status)
        if result.local_order_id != intent.client_order_id:
            mapped = "UNKNOWN"
        async with self.session.begin():
            await self.lifecycle.transition(
                intent_id=intent.id, user_id=user_id, to_status=mapped,
                event_key=f"broker-result:{result.order_id}:{mapped}",
                broker_order_id=(None if result.order_id.startswith("paper-unknown-") else result.order_id),
                payload={"filled_quantity": str(result.filled_quantity or 0),
                         "filled_price": str(result.filled_price or 0)},
                error=result.error_message or ("Broker did not echo client correlation ID" if result.local_order_id != intent.client_order_id else None),
            )
            intent.filled_quantity = Decimal(str(result.filled_quantity or 0))
            average = result.avg_price or result.filled_price
            intent.average_fill_price = Decimal(str(average)) if average is not None else None
            if mapped == "REJECTED":
                await self.risk.release_reservation(
                    user_id=user_id, broker=broker_name, account_ref=account_ref,
                    intent_id=intent.id, reason="broker rejected order",
                )
            elif mapped in {"FILLED", "PARTIALLY_FILLED", "ACKNOWLEDGED"}:
                await self.risk.commit_reservation(
                    user_id=user_id, broker=broker_name, account_ref=account_ref,
                    intent_id=intent.id,
                )
        return {"intent_id": intent.id, "broker_order_id": (None if result.order_id.startswith("paper-unknown-") else result.order_id),
                "status": mapped, "filled_quantity": str(result.filled_quantity or 0),
                "filled_price": str(result.filled_price or 0), "reconciliation_required": mapped == "UNKNOWN"}

    async def reconcile(self, *, user_id: str, broker_name: str, account_ref: str) -> dict[str, Any]:
        """Run read-only broker/order/trade/position reconciliation."""
        from app.services.execution.reconciliation import BrokerReconciliationService

        if broker_name.lower() != "paper":
            raise RuntimeError("Only paper broker reconciliation is enabled in this phase")
        broker = get_broker(name="paper", user_id=user_id, session=self.session, account_ref=account_ref)
        return await BrokerReconciliationService(self.session).reconcile(
            broker=broker, user_id=user_id, broker_name=broker_name, account_ref=account_ref,
        )

    async def recover_pending(self, *, user_id: str, broker_name: str, account_ref: str) -> dict[str, Any]:
        """Recover SUBMITTING/UNKNOWN/CANCEL_PENDING using broker snapshots only."""
        from app.services.execution.reconciliation import BrokerReconciliationService

        if broker_name.lower() != "paper":
            raise RuntimeError("Only paper broker recovery is enabled in this phase")
        broker = get_broker(name="paper", user_id=user_id, session=self.session, account_ref=account_ref)
        return await BrokerReconciliationService(self.session).recover_pending(
            broker=broker, user_id=user_id, broker_name=broker_name, account_ref=account_ref,
        )
