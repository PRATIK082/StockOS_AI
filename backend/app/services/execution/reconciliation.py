"""Durable broker reconciliation and execution crash recovery.

The service is observation-only: it never resubmits, cancels, modifies or clears
a broker order. It ingests broker snapshots, deduplicates executions by trade ID,
compares independently derived positions, writes an immutable report and halts
the account whenever the evidence is incomplete or inconsistent.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brokers.interface import BrokerBase, BrokerOrderResult, BrokerTrade
from app.db.models.execution_reconciliation import (
    BrokerExecutionTrade,
    BrokerReconciliationReport,
)
from app.db.models.order_lifecycle import OrderIntent
from app.db.models.risk import RiskReservation
from app.services.order_lifecycle import OrderLifecycleService, TRANSITIONS
from app.services.risk.risk_ledger import RiskLedgerService


def map_broker_status(value: str) -> str:
    return {
        "pending": "ACKNOWLEDGED",
        "accepted": "ACKNOWLEDGED",
        "partially_filled": "PARTIALLY_FILLED",
        "filled": "FILLED",
        "cancelled": "CANCELLED",
        "rejected": "REJECTED",
        "expired": "EXPIRED",
    }.get(str(value).strip().lower(), "UNKNOWN")


def _decimal(value: Any, field: str) -> Decimal:
    try:
        number = Decimal(str(value if value is not None else "0"))
    except Exception as exc:
        raise ValueError(f"Broker returned invalid {field}") from exc
    if not number.is_finite():
        raise ValueError(f"Broker returned non-finite {field}")
    return number


async def _all_orders(broker: BrokerBase) -> list[BrokerOrderResult]:
    rows: list[BrokerOrderResult] = []
    cursor = None
    seen: set[str] = set()
    while True:
        page = await broker.orders(cursor)
        rows.extend(page.orders)
        if not page.has_more:
            return rows
        if not page.next_cursor or page.next_cursor in seen:
            raise RuntimeError("Broker order pagination is incomplete or repeated a cursor")
        seen.add(page.next_cursor)
        cursor = page.next_cursor


async def _all_trades(broker: BrokerBase) -> list[BrokerTrade]:
    rows: list[BrokerTrade] = []
    cursor = None
    seen: set[str] = set()
    while True:
        page = await broker.trades(cursor)
        rows.extend(page.trades)
        if not page.has_more:
            return rows
        if not page.next_cursor or page.next_cursor in seen:
            raise RuntimeError("Broker trade pagination is incomplete or repeated a cursor")
        seen.add(page.next_cursor)
        cursor = page.next_cursor


class BrokerReconciliationService:
    """Reconciles one user/broker/account scope in a single DB transaction."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.lifecycle = OrderLifecycleService(session)
        self.risk = RiskLedgerService(session)

    async def reconcile(
        self, *, broker: BrokerBase, user_id: str, broker_name: str, account_ref: str
    ) -> dict[str, Any]:
        broker_name = str(broker_name).strip().lower()
        # Pull all external snapshots before acquiring database row locks.
        try:
            orders = await _all_orders(broker)
            trades = await _all_trades(broker)
            positions = await broker.positions()
        except Exception as exc:
            async with self.session.begin():
                await self.risk.set_halt(
                    user_id=user_id, broker=broker_name, account_ref=account_ref,
                    reason=f"Broker snapshot failed; reconciliation incomplete: {type(exc).__name__}",
                )
                report = BrokerReconciliationReport(
                    user_id=user_id, broker=broker_name, account_ref=account_ref,
                    status="HALTED", reconciled=False, differences_json=json.dumps([{
                        "type": "BROKER_SNAPSHOT_FAILURE",
                        "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                    }]), completed_at=datetime.now(timezone.utc),
                )
                self.session.add(report)
                await self.session.flush()
                return {
                    "reconciliation_id": report.id, "status": "HALTED",
                    "reconciled": False, "account_halted": True,
                    "differences": [{"type": "BROKER_SNAPSHOT_FAILURE",
                                     "error": f"{type(exc).__name__}: {str(exc)[:500]}"}],
                    "blind_retries": 0,
                }

        differences: list[dict[str, Any]] = []
        matched_orders = new_trades = unresolved_orders = 0
        observed_intent_ids: set[str] = set()
        order_intents_by_id: dict[str, OrderIntent] = {}
        now = datetime.now(timezone.utc)

        async with self.session.begin():
            intents = (await self.session.scalars(
                select(OrderIntent).where(
                    OrderIntent.user_id == user_id,
                    OrderIntent.broker == broker_name,
                    OrderIntent.account_ref == account_ref,
                ).with_for_update()
            )).all()
            by_client = {row.client_order_id: row for row in intents if row.client_order_id}
            by_broker = {row.broker_order_id: row for row in intents if row.broker_order_id}

            # Orders reconcile by client-generated ID first. Broker order IDs are
            # only a fallback for adapters that cannot echo client tags.
            for snapshot in orders:
                broker_order_id = str(snapshot.order_id or "")
                client_id = str(snapshot.local_order_id or "")
                intent = by_client.get(client_id) if client_id else None
                intent = intent or by_broker.get(broker_order_id)
                if intent is None:
                    differences.append({
                        "type": "UNMATCHED_BROKER_ORDER",
                        "broker_order_id": broker_order_id,
                        "client_order_id": client_id or None,
                    })
                    unresolved_orders += 1
                    continue

                observed_intent_ids.add(intent.id)
                order_intents_by_id[broker_order_id] = intent
                if client_id and client_id != intent.client_order_id:
                    differences.append({"type": "CLIENT_CORRELATION_MISMATCH", "intent_id": intent.id})
                    unresolved_orders += 1
                    continue
                provisional_id = broker_order_id.startswith("paper-unknown-")
                if intent.broker_order_id and not intent.broker_order_id.startswith("paper-unknown-") and intent.broker_order_id != broker_order_id:
                    differences.append({
                        "type": "BROKER_ORDER_ID_CHANGED", "intent_id": intent.id,
                        "stored": intent.broker_order_id, "observed": broker_order_id,
                    })
                    unresolved_orders += 1
                    continue

                filled = _decimal(snapshot.filled_quantity, "filled_quantity")
                previous_filled = _decimal(intent.filled_quantity, "stored filled_quantity")
                ordered = _decimal(intent.quantity, "ordered quantity")
                if filled < previous_filled:
                    differences.append({
                        "type": "FILL_QUANTITY_REGRESSION", "intent_id": intent.id,
                        "stored": str(previous_filled), "broker": str(filled),
                    })
                    unresolved_orders += 1
                    continue
                if filled > ordered:
                    differences.append({
                        "type": "OVERFILL", "intent_id": intent.id,
                        "ordered": str(ordered), "filled": str(filled),
                    })
                    unresolved_orders += 1
                    continue

                target = map_broker_status(snapshot.status)
                if target == "UNKNOWN":
                    differences.append({
                        "type": "UNKNOWN_BROKER_ORDER_STATUS", "intent_id": intent.id,
                        "broker_order_id": broker_order_id, "raw_status": str(snapshot.status),
                    })
                    unresolved_orders += 1
                if intent.status == "CANCEL_PENDING" and target == "ACKNOWLEDGED":
                    differences.append({
                        "type": "CANCEL_NOT_CONFIRMED", "intent_id": intent.id,
                        "broker_order_id": broker_order_id,
                    })
                    unresolved_orders += 1
                    continue
                if target != intent.status:
                    if target not in TRANSITIONS.get(intent.status, set()):
                        differences.append({
                            "type": "INVALID_BROKER_STATE_TRANSITION", "intent_id": intent.id,
                            "from": intent.status, "to": target,
                        })
                        unresolved_orders += 1
                        continue
                    await self.lifecycle.transition(
                        intent_id=intent.id, user_id=user_id, to_status=target,
                        event_key=f"reconcile-order:{broker_order_id}:{target}:{filled}",
                        broker_order_id=None if provisional_id else broker_order_id,
                        payload={
                            "filled_quantity": str(filled),
                            "average_fill_price": str(snapshot.avg_price or snapshot.filled_price or 0),
                        },
                        error=snapshot.error_message,
                    )
                if not provisional_id:
                    intent.broker_order_id = broker_order_id
                intent.filled_quantity = filled
                average = snapshot.avg_price or snapshot.filled_price
                intent.average_fill_price = (
                    _decimal(average, "average_fill_price") if average is not None else None
                )
                intent.reconciliation_required = target == "UNKNOWN"
                matched_orders += 1

                # Full fills keep the entire reservation as live position risk.
                if target == "FILLED":
                    await self.risk.commit_reservation(
                        user_id=user_id, broker=broker_name,
                        account_ref=account_ref, intent_id=intent.id,
                    )
                # A terminal order releases only the unfilled portion. The filled
                # fraction remains committed as position exposure.
                elif target in {"CANCELLED", "EXPIRED", "REJECTED"}:
                    reservation = await self.session.scalar(select(RiskReservation).where(
                        RiskReservation.user_id == user_id,
                        RiskReservation.broker == broker_name,
                        RiskReservation.account_ref == account_ref,
                        RiskReservation.intent_id == intent.id,
                    ).with_for_update())
                    if reservation is not None:
                        original_risk = (
                            intent.initial_risk_amount
                            if intent.initial_risk_amount is not None
                            else reservation.amount
                        )
                        retained = (
                            Decimal("0") if filled == 0
                            else _decimal(original_risk, "initial reservation") * filled / ordered
                        )
                        await self.risk.resize_reservation(
                            user_id=user_id, broker=broker_name,
                            account_ref=account_ref, intent_id=intent.id,
                            new_amount=retained, committed=True,
                            reason="broker confirmed terminal state; unfilled risk released",
                        )

            # A process may have died after the durable SUBMITTING transition and
            # before persisting the broker response. Absence in a complete broker
            # snapshot is not proof the order was never accepted.
            for intent in intents:
                if intent.status in {
                    "SUBMITTING", "UNKNOWN", "CANCEL_PENDING",
                    "ACKNOWLEDGED", "PARTIALLY_FILLED",
                } and intent.id not in observed_intent_ids:
                    if intent.status == "SUBMITTING":
                        await self.lifecycle.transition(
                            intent_id=intent.id, user_id=user_id, to_status="UNKNOWN",
                            event_key=f"recovery-not-found:{intent.client_order_id}",
                            payload={"reason": "not found in complete broker order snapshot"},
                            error="Ambiguous submit after process interruption; do not retry automatically",
                        )
                    differences.append({
                        "type": "UNRESOLVED_INTENT", "intent_id": intent.id,
                        "client_order_id": intent.client_order_id, "status": intent.status,
                    })
                    unresolved_orders += 1

            # Broker trades are the canonical incremental fill ledger. Unique
            # scoped trade IDs make repeated reconciliation idempotent.
            for trade in trades:
                broker_order_id = str(trade.order_id)
                client_id = str(trade.local_order_id or "")
                intent = by_client.get(client_id) if client_id else None
                intent = intent or order_intents_by_id.get(broker_order_id) or by_broker.get(broker_order_id)
                if intent is None:
                    differences.append({
                        "type": "UNMATCHED_BROKER_TRADE", "trade_id": str(trade.trade_id),
                        "broker_order_id": broker_order_id,
                    })
                    continue
                if client_id and client_id != intent.client_order_id:
                    differences.append({"type": "TRADE_CLIENT_CORRELATION_MISMATCH",
                                        "trade_id": str(trade.trade_id), "intent_id": intent.id})
                    continue
                if intent.broker_order_id and not intent.broker_order_id.startswith("paper-unknown-") and intent.broker_order_id != broker_order_id:
                    differences.append({
                        "type": "TRADE_BROKER_ORDER_ID_MISMATCH",
                        "trade_id": str(trade.trade_id), "intent_id": intent.id,
                        "expected": intent.broker_order_id, "observed": broker_order_id,
                    })
                    continue
                quantity = _decimal(trade.quantity, "trade quantity")
                price = _decimal(trade.price, "trade price")
                side = str(trade.side).upper()
                if quantity <= 0 or price <= 0 or side not in {"BUY", "SELL"}:
                    differences.append({
                        "type": "INVALID_BROKER_TRADE",
                        "trade_id": str(trade.trade_id), "intent_id": intent.id,
                        "quantity": str(quantity), "price": str(price), "side": side,
                    })
                    continue
                prior = await self.session.scalar(select(BrokerExecutionTrade).where(
                    BrokerExecutionTrade.user_id == user_id,
                    BrokerExecutionTrade.broker == broker_name,
                    BrokerExecutionTrade.account_ref == account_ref,
                    BrokerExecutionTrade.trade_id == str(trade.trade_id),
                ))
                if prior is None:
                    self.session.add(BrokerExecutionTrade(
                        user_id=user_id, broker=broker_name, account_ref=account_ref,
                        trade_id=str(trade.trade_id), broker_order_id=broker_order_id,
                        client_order_id=client_id or intent.client_order_id, intent_id=intent.id,
                        symbol=str(trade.symbol).upper(), product=str(trade.product).upper(),
                        side=side, quantity=quantity, price=price,
                        fees=_decimal(trade.fees, "trade fees"),
                        realized_pnl=_decimal(trade.realized_pnl, "trade realized P&L"),
                        executed_at=trade.executed_at,
                    ))
                    new_trades += 1
                elif (
                    prior.broker_order_id != broker_order_id
                    or prior.intent_id != intent.id
                    or prior.symbol != str(trade.symbol).upper()
                    or prior.product != str(trade.product).upper()
                    or prior.side != side
                    or _decimal(prior.quantity, "stored trade quantity") != quantity
                    or _decimal(prior.price, "stored trade price") != price
                ):
                    differences.append({
                        "type": "TRADE_ID_COLLISION",
                        "trade_id": str(trade.trade_id), "intent_id": intent.id,
                    })

            await self.session.flush()

            # Per-intent trade quantities must agree with the broker order's
            # cumulative fill field. This catches missing or duplicate fills.
            all_scoped_trades = (await self.session.scalars(select(BrokerExecutionTrade).where(
                BrokerExecutionTrade.user_id == user_id,
                BrokerExecutionTrade.broker == broker_name,
                BrokerExecutionTrade.account_ref == account_ref,
            ))).all()
            fills_by_intent: dict[str, Decimal] = {}
            expected_positions: dict[tuple[str, str], Decimal] = {}
            for fill in all_scoped_trades:
                quantity = _decimal(fill.quantity, "stored trade quantity")
                fills_by_intent[fill.intent_id] = fills_by_intent.get(fill.intent_id, Decimal("0")) + quantity
                key = (fill.symbol, fill.product)
                signed = quantity if fill.side == "BUY" else -quantity
                expected_positions[key] = expected_positions.get(key, Decimal("0")) + signed

            for intent in intents:
                snapshot_filled = _decimal(intent.filled_quantity, "intent filled quantity")
                trade_filled = fills_by_intent.get(intent.id, Decimal("0"))
                if snapshot_filled != trade_filled:
                    # A brand-new SUBMITTING intent without broker evidence is
                    # already captured above; no artificial 0-vs-0 discrepancy.
                    if snapshot_filled != 0 or trade_filled != 0:
                        differences.append({
                            "type": "ORDER_TRADE_FILL_MISMATCH", "intent_id": intent.id,
                            "order_filled_quantity": str(snapshot_filled),
                            "trade_quantity": str(trade_filled),
                        })

            observed_positions: dict[tuple[str, str], Decimal] = {}
            for position in positions:
                key = (str(position.symbol).upper(), str(position.product).upper())
                observed_positions[key] = observed_positions.get(key, Decimal("0")) + _decimal(
                    position.quantity, "position quantity"
                )
            for key in sorted(set(expected_positions) | set(observed_positions)):
                expected = expected_positions.get(key, Decimal("0"))
                actual = observed_positions.get(key, Decimal("0"))
                if expected != actual:
                    differences.append({
                        "type": "POSITION_MISMATCH", "symbol": key[0], "product": key[1],
                        "expected_quantity": str(expected), "broker_quantity": str(actual),
                    })

            reconciled = not differences and unresolved_orders == 0
            if not reconciled:
                await self.risk.set_halt(
                    user_id=user_id, broker=broker_name, account_ref=account_ref,
                    reason="Unexplained broker/order/trade/position reconciliation difference",
                )

            report = BrokerReconciliationReport(
                user_id=user_id, broker=broker_name, account_ref=account_ref,
                status="RECONCILED" if reconciled else "HALTED",
                reconciled=reconciled, orders_seen=len(orders), trades_seen=len(trades),
                positions_seen=len(positions), matched_orders=matched_orders,
                new_trades=new_trades, unresolved_orders=unresolved_orders,
                differences_json=json.dumps(differences, sort_keys=True, default=str),
                completed_at=now,
            )
            self.session.add(report)
            await self.session.flush()

            return {
                "reconciliation_id": report.id,
                "status": report.status,
                "reconciled": reconciled,
                "orders_seen": len(orders),
                "trades_seen": len(trades),
                "positions_seen": len(positions),
                "matched_orders": matched_orders,
                "new_trades": new_trades,
                "unresolved_orders": unresolved_orders,
                "differences": differences,
                "blind_retries": 0,
                "account_halted": not reconciled,
            }

    async def recover_pending(
        self, *, broker: BrokerBase, user_id: str, broker_name: str, account_ref: str
    ) -> dict[str, Any]:
        """Read-only recovery path for SUBMITTING/UNKNOWN/CANCEL_PENDING."""
        return await self.reconcile(
            broker=broker, user_id=user_id, broker_name=broker_name, account_ref=account_ref
        )
