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

        # No database transaction is held over broker network I/O.
        async with self.session.begin():
            await self.lifecycle.transition(
                intent_id=intent.id, user_id=user_id, to_status="SUBMITTING",
                event_key="submit-dispatched",
            )

        broker = get_broker(name="paper", user_id=user_id)
        try:
            result = await broker.place_order(
                symbol=symbol, side=BrokerSide(side.upper()), product=ProductType.CNC,
                order_type=OrderType(order_type.upper()), quantity=Decimal(str(quantity)),
                price=Decimal(str(limit_price)) if limit_price is not None else None,
            )
        except Exception as exc:
            async with self.session.begin():
                await self.lifecycle.transition(
                    intent_id=intent.id, user_id=user_id, to_status="UNKNOWN",
                    event_key="broker-exception", error=str(exc),
                )
            return {"intent_id": intent.id, "status": "UNKNOWN", "reconciliation_required": True}

        mapped = _status(result.status)
        async with self.session.begin():
            await self.lifecycle.transition(
                intent_id=intent.id, user_id=user_id, to_status=mapped,
                event_key=f"broker-result:{result.order_id}:{mapped}",
                broker_order_id=result.order_id,
                payload={"filled_quantity": str(result.filled_quantity or 0),
                         "filled_price": str(result.filled_price or 0)},
                error=result.error_message,
            )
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
        return {"intent_id": intent.id, "broker_order_id": result.order_id,
                "status": mapped, "filled_quantity": str(result.filled_quantity or 0),
                "filled_price": str(result.filled_price or 0), "reconciliation_required": False}

    async def reconcile(self, *, user_id: str, broker_name: str, account_ref: str) -> dict[str, Any]:
        """Match known broker IDs to broker order snapshots; never retry submissions."""
        if broker_name.lower() != "paper":
            raise RuntimeError("Only paper broker reconciliation is enabled in this phase")
        broker = get_broker(name="paper", user_id=user_id)
        broker_orders = await broker.orders()
        by_id = {str(order.order_id): order for order in broker_orders.orders}
        async with self.session.begin():
            from sqlalchemy import select
            from app.db.models.order_lifecycle import OrderIntent
            intents = (await self.session.scalars(select(OrderIntent).where(
                OrderIntent.user_id == user_id, OrderIntent.broker == broker_name.lower(),
                OrderIntent.account_ref == account_ref,
                OrderIntent.status.in_({"SUBMITTING", "UNKNOWN", "ACKNOWLEDGED", "PARTIALLY_FILLED"}),
            ).with_for_update())).all()
            matched = 0
            unresolved = 0
            for intent in intents:
                snapshot = by_id.get(str(intent.broker_order_id)) if intent.broker_order_id else None
                if snapshot is None:
                    unresolved += 1
                    continue
                target = _status(snapshot.status)
                if target == intent.status:
                    continue
                try:
                    await self.lifecycle.transition(
                        intent_id=intent.id, user_id=user_id, to_status=target,
                        event_key=f"reconcile:{snapshot.order_id}:{target}",
                        broker_order_id=snapshot.order_id,
                        payload={"filled_quantity": str(snapshot.filled_quantity or 0),
                                 "filled_price": str(snapshot.filled_price or 0)},
                    )
                    matched += 1
                except ValueError:
                    unresolved += 1
        return {"matched": matched, "unresolved": unresolved,
                "orders_seen": len(by_id), "blind_retries": 0}
