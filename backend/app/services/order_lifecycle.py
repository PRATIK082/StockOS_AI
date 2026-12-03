"""Durable, idempotent order-intent state machine.

No broker I/O occurs here. Persist intent + risk reservation before an execution
worker performs an external side effect. UNKNOWN must be reconciled, never retried
blindly. Call all mutations inside a caller-owned AsyncSession transaction.
"""
from __future__ import annotations

import hashlib
import json
from uuid import uuid4
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.order_lifecycle import OrderIntent, OrderLifecycleEvent

TRANSITIONS = {
    "CREATED": {"RISK_RESERVED", "REJECTED"},
    "RISK_RESERVED": {"SUBMITTING", "REJECTED"},
    "SUBMITTING": {"ACKNOWLEDGED", "PARTIALLY_FILLED", "FILLED", "REJECTED", "CANCELLED", "EXPIRED", "UNKNOWN"},
    "UNKNOWN": {"ACKNOWLEDGED", "PARTIALLY_FILLED", "FILLED", "CANCELLED", "REJECTED", "EXPIRED"},
    "ACKNOWLEDGED": {"PARTIALLY_FILLED", "FILLED", "CANCEL_PENDING", "CANCELLED", "REJECTED", "EXPIRED", "UNKNOWN"},
    "PARTIALLY_FILLED": {"PARTIALLY_FILLED", "FILLED", "CANCEL_PENDING", "CANCELLED", "REJECTED", "EXPIRED", "UNKNOWN"},
    "CANCEL_PENDING": {"PARTIALLY_FILLED", "FILLED", "CANCELLED", "REJECTED", "EXPIRED", "UNKNOWN"},
    "FILLED": set(), "CANCELLED": set(), "REJECTED": set(), "EXPIRED": set(),
}


def canonical_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class OrderLifecycleService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_intent(
        self, *, user_id: str, broker: str, account_ref: str, idempotency_key: str,
        symbol: str, side: str, quantity, order_type: str, limit_price=None,
    ):
        if not idempotency_key or len(idempotency_key) > 128:
            raise ValueError("Valid idempotency_key is required")
        if not broker or not account_ref or not symbol:
            raise ValueError("broker, account_ref and symbol are required")
        try:
            qty = Decimal(str(quantity))
            price = Decimal(str(limit_price)) if limit_price is not None else None
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("quantity and limit_price must be valid decimals") from exc
        if not qty.is_finite() or qty <= 0:
            raise ValueError("quantity must be finite and positive")
        if price is not None and (not price.is_finite() or price <= 0):
            raise ValueError("limit_price must be finite and positive")
        side = str(side).upper()
        order_type = str(order_type).upper()
        if side not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        if order_type not in {"MARKET", "LIMIT", "SL", "SL-M"}:
            raise ValueError("unsupported order_type")
        if order_type in {"LIMIT", "SL"} and price is None:
            raise ValueError("limit_price is required for LIMIT and SL orders")

        request = {
            "broker": str(broker).strip().lower(), "account_ref": str(account_ref).strip(),
            "symbol": str(symbol).strip().upper(), "side": side, "quantity": str(qty),
            "order_type": order_type, "limit_price": str(price) if price is not None else None,
        }
        digest = canonical_hash(request)
        existing = await self.session.scalar(
            select(OrderIntent).where(
                OrderIntent.user_id == user_id,
                OrderIntent.idempotency_key == idempotency_key,
            ).with_for_update()
        )
        if existing:
            if existing.request_hash != digest:
                raise ValueError("idempotency key already used for a different order payload")
            return existing, True

        row = OrderIntent(
            user_id=user_id, broker=request["broker"], account_ref=request["account_ref"],
            idempotency_key=idempotency_key, request_hash=digest, symbol=request["symbol"],
            side=side, quantity=qty, order_type=order_type, limit_price=price,
            status="CREATED", client_order_id=uuid4().hex,
        )
        self.session.add(row)
        await self.session.flush()
        await self._append_event(
            row, "created", "CREATED", None, "CREATED",
            {"request_hash": digest},
        )
        return row, False

    async def _append_event(self, row, event_key, event_type, from_status, to_status, payload=None):
        if not event_key or len(event_key) > 128:
            raise ValueError("event_key is required (max 128 chars)")
        event = OrderLifecycleEvent(
            intent_id=row.id, event_key=event_key, event_type=event_type,
            from_status=from_status, to_status=to_status,
            payload_json=json.dumps(payload, sort_keys=True, default=str) if payload is not None else None,
        )
        self.session.add(event)
        await self.session.flush()

    async def transition(
        self, *, intent_id: str, user_id: str, to_status: str, event_key: str,
        payload=None, broker_order_id=None, error=None,
    ):
        target = str(to_status).upper()
        row = await self.session.scalar(
            select(OrderIntent).where(
                OrderIntent.id == intent_id, OrderIntent.user_id == user_id,
            ).with_for_update()
        )
        if row is None:
            raise LookupError("order intent not found")
        if not event_key or len(event_key) > 128:
            raise ValueError("event_key is required (max 128 chars)")
        prior = await self.session.scalar(
            select(OrderLifecycleEvent).where(
                OrderLifecycleEvent.intent_id == row.id,
                OrderLifecycleEvent.event_key == event_key,
            )
        )
        if prior:
            return row, True
        if target not in TRANSITIONS.get(row.status, set()):
            raise ValueError(f"invalid order transition {row.status} -> {target}")

        previous = row.status
        row.status = target
        if broker_order_id:
            row.broker_order_id = str(broker_order_id)
        if error:
            row.last_error = str(error)[:2000]
        row.reconciliation_required = target == "UNKNOWN"
        if target == "SUBMITTING":
            row.submitted_at = datetime.now(timezone.utc)
        await self._append_event(
            row, event_key, "STATUS_CHANGED", previous, target,
            {"payload": payload, "error": error},
        )
        return row, False
