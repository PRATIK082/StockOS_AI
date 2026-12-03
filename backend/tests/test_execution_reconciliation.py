"""Activity 5 tests: durable paper state, fill accounting and fail-closed recovery."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from unittest.mock import AsyncMock

from app.brokers.interface import (
    BrokerOrderResult, BrokerOrders, BrokerPosition, BrokerTrade, BrokerTrades,
    BrokerQuote, BrokerSide, ProductType, OrderType,
)
from app.db.base import Base
from app.db.models.user import User
from app.db.models.risk import RiskAccountState, RiskReservation
from app.db.models.order_lifecycle import OrderIntent
from app.services.execution.reconciliation import BrokerReconciliationService
from app.services.order_lifecycle import OrderLifecycleService
from app.services.risk.risk_ledger import RiskLedgerService


@pytest.fixture
async def execution_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(User(
            id="execution-user", email="execution@example.test",
            username="execution-test", hashed_password="not-a-real-password",
        ))
        await session.commit()
        yield session
    await engine.dispose()


class SnapshotBroker:
    def __init__(self, orders=None, trades=None, positions=None):
        self.order_rows = list(orders or [])
        self.trade_rows = list(trades or [])
        self.position_rows = list(positions or [])
        self.place_calls = 0

    async def orders(self, cursor=None):
        return BrokerOrders(orders=self.order_rows, has_more=False, next_cursor=None)

    async def trades(self, cursor=None):
        return BrokerTrades(trades=self.trade_rows, has_more=False, next_cursor=None)

    async def positions(self):
        return self.position_rows

    async def place_order(self, *args, **kwargs):
        self.place_calls += 1
        raise AssertionError("reconciliation must never submit/retry an order")


async def _create_cancel_pending_intent(session):
    lifecycle = OrderLifecycleService(session)
    ledger = RiskLedgerService(session)
    async with session.begin():
        intent, duplicate = await lifecycle.create_intent(
            user_id="execution-user", broker="paper", account_ref="paper-1",
            idempotency_key="client-request-1", symbol="NSE:INFY", side="BUY",
            quantity=Decimal("5"), order_type="MARKET", limit_price=None,
        )
        assert not duplicate
        reservation = await ledger.reserve(
            user_id="execution-user", broker="paper", account_ref="paper-1",
            intent_id=intent.id, amount=Decimal("500"),
            max_daily_loss=Decimal("5000"),
        )
        assert reservation["allowed"]
        intent.risk_reservation_id = intent.id
        intent.initial_risk_amount = Decimal("500")
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="RISK_RESERVED",
            event_key="test-risk-reserved",
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="SUBMITTING",
            event_key="test-submit",
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="ACKNOWLEDGED",
            event_key="test-ack",
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="PARTIALLY_FILLED",
            event_key="test-partial",
            payload={"filled_quantity": "2"},
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="CANCEL_PENDING",
            event_key="test-cancel-request",
        )
        await ledger.commit_reservation(
            user_id="execution-user", broker="paper", account_ref="paper-1",
            intent_id=intent.id,
        )
    return intent.id


@pytest.mark.asyncio
async def test_terminal_partial_fill_releases_only_unfilled_risk(execution_session):
    intent_id = await _create_cancel_pending_intent(execution_session)
    intent = await execution_session.get(OrderIntent, intent_id)
    client_order_id = intent.client_order_id
    await execution_session.rollback()  # reconciliation owns and commits its transaction
    broker_order = BrokerOrderResult(
        order_id="paper-broker-1", local_order_id=client_order_id,
        status="cancelled", symbol="NSE:INFY", exchange="NSE",
        side="BUY", product="CNC", order_type="MARKET",
        quantity=Decimal("5"), filled_quantity=Decimal("2"),
        filled_price=Decimal("100"), avg_price=Decimal("100"),
    )
    broker_trade = BrokerTrade(
        trade_id="trade-1", order_id="paper-broker-1",
        local_order_id=client_order_id,
        symbol="NSE:INFY", product="CNC", side="BUY",
        quantity=Decimal("2"), price=Decimal("100"),
        executed_at=datetime.now(timezone.utc),
    )
    position = BrokerPosition(
        symbol="NSE:INFY", exchange="NSE", product="CNC",
        quantity=Decimal("2"), average_price=Decimal("100"),
        market_value=Decimal("200"), unrealised_pnl=Decimal("0"),
        realised_pnl=Decimal("0"),
    )
    broker = SnapshotBroker([broker_order], [broker_trade], [position])

    result = await BrokerReconciliationService(execution_session).reconcile(
        broker=broker, user_id="execution-user", broker_name="paper", account_ref="paper-1",
    )

    assert result["reconciled"] is True
    assert result["new_trades"] == 1
    stored = await execution_session.get(OrderIntent, intent_id)
    assert stored.status == "CANCELLED"
    assert stored.filled_quantity == Decimal("2.000000")

    reservation = await execution_session.scalar(select(RiskReservation).where(
        RiskReservation.intent_id == intent_id
    ))
    assert reservation.amount == Decimal("200.0000")
    assert reservation.status == "COMMITTED"
    account = await execution_session.scalar(select(RiskAccountState).where(
        RiskAccountState.user_id == "execution-user",
        RiskAccountState.broker == "paper",
        RiskAccountState.account_ref == "paper-1",
    ))
    assert account.reserved_risk == Decimal("200.0000")
    assert account.halted is False

    # Re-reading the same complete broker snapshot is idempotent.
    await execution_session.rollback()
    again = await BrokerReconciliationService(execution_session).reconcile(
        broker=broker, user_id="execution-user", broker_name="paper", account_ref="paper-1",
    )
    assert again["new_trades"] == 0
    assert again["reconciled"] is True


@pytest.mark.asyncio
async def test_position_difference_halts_account(execution_session):
    intent_id = await _create_cancel_pending_intent(execution_session)
    intent = await execution_session.get(OrderIntent, intent_id)
    client_order_id = intent.client_order_id
    await execution_session.rollback()
    order = BrokerOrderResult(
        order_id="paper-broker-2", local_order_id=client_order_id,
        status="cancelled", symbol="NSE:INFY", exchange="NSE",
        side="BUY", product="CNC", order_type="MARKET",
        quantity=Decimal("5"), filled_quantity=Decimal("2"),
        avg_price=Decimal("100"), filled_price=Decimal("100"),
    )
    trade = BrokerTrade(
        trade_id="trade-2", order_id="paper-broker-2",
        local_order_id=client_order_id,
        symbol="NSE:INFY", product="CNC", side="BUY",
        quantity=Decimal("2"), price=Decimal("100"),
        executed_at=datetime.now(timezone.utc),
    )
    broker = SnapshotBroker([order], [trade], positions=[])

    result = await BrokerReconciliationService(execution_session).reconcile(
        broker=broker, user_id="execution-user", broker_name="paper", account_ref="paper-1",
    )
    assert result["status"] == "HALTED"
    assert result["account_halted"] is True
    assert any(item["type"] == "POSITION_MISMATCH" for item in result["differences"])

    account = await execution_session.scalar(select(RiskAccountState).where(
        RiskAccountState.user_id == "execution-user",
        RiskAccountState.broker == "paper",
        RiskAccountState.account_ref == "paper-1",
    ))
    assert account.halted is True
    assert "reconciliation" in account.halt_reason.lower()


@pytest.mark.asyncio
async def test_submitting_intent_missing_from_snapshot_becomes_unknown_without_retry(execution_session):
    lifecycle = OrderLifecycleService(execution_session)
    ledger = RiskLedgerService(execution_session)
    async with execution_session.begin():
        intent, _ = await lifecycle.create_intent(
            user_id="execution-user", broker="paper", account_ref="paper-2",
            idempotency_key="crash-before-response", symbol="NSE:TCS", side="BUY",
            quantity=Decimal("1"), order_type="MARKET", limit_price=None,
        )
        await ledger.reserve(
            user_id="execution-user", broker="paper", account_ref="paper-2",
            intent_id=intent.id, amount=Decimal("100"),
            max_daily_loss=Decimal("5000"),
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="RISK_RESERVED",
            event_key="crash-risk",
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="SUBMITTING",
            event_key="crash-dispatched",
        )

    broker = SnapshotBroker()
    result = await BrokerReconciliationService(execution_session).recover_pending(
        broker=broker, user_id="execution-user", broker_name="paper", account_ref="paper-2",
    )
    stored = await execution_session.get(OrderIntent, intent.id)
    assert stored.status == "UNKNOWN"
    assert stored.reconciliation_required is True
    assert result["account_halted"] is True
    assert broker.place_calls == 0

    reservation = await execution_session.scalar(select(RiskReservation).where(
        RiskReservation.intent_id == intent.id
    ))
    assert reservation.status == "ACTIVE"
    assert reservation.amount == Decimal("100.0000")


@pytest.mark.asyncio
async def test_unknown_broker_order_status_is_reported_and_halts(execution_session):
    lifecycle = OrderLifecycleService(execution_session)
    ledger = RiskLedgerService(execution_session)
    async with execution_session.begin():
        intent, _ = await lifecycle.create_intent(
            user_id="execution-user", broker="paper", account_ref="paper-3",
            idempotency_key="ambiguous-paper-claim", symbol="NSE:TCS", side="BUY",
            quantity=Decimal("1"), order_type="MARKET", limit_price=None,
        )
        await ledger.reserve(
            user_id="execution-user", broker="paper", account_ref="paper-3",
            intent_id=intent.id, amount=Decimal("100"),
            max_daily_loss=Decimal("5000"),
        )
        intent.initial_risk_amount = Decimal("100")
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="RISK_RESERVED",
            event_key="unknown-claim-risk",
        )
        await lifecycle.transition(
            intent_id=intent.id, user_id="execution-user", to_status="SUBMITTING",
            event_key="unknown-claim-dispatched",
        )
    unknown = BrokerOrderResult(
        order_id=f"paper-unknown-{intent.client_order_id}",
        local_order_id=intent.client_order_id, status="unknown",
        symbol="NSE:TCS", exchange="NSE", side="BUY", product="CNC",
        order_type="MARKET", quantity=Decimal("1"),
        filled_quantity=Decimal("0"),
        error_message="Interrupted client-order claim",
    )
    broker = SnapshotBroker([unknown], [], [])
    result = await BrokerReconciliationService(execution_session).recover_pending(
        broker=broker, user_id="execution-user", broker_name="paper", account_ref="paper-3",
    )
    stored = await execution_session.get(OrderIntent, intent.id)
    assert stored.status == "UNKNOWN"
    assert stored.broker_order_id is None
    assert result["status"] == "HALTED"
    assert any(item["type"] == "UNKNOWN_BROKER_ORDER_STATUS" for item in result["differences"])


@pytest.mark.asyncio
async def test_paper_order_book_survives_new_adapter_instance_and_deduplicates_client_id(
    tmp_path, monkeypatch
):
    import app.brokers.paper.broker as paper_module

    monkeypatch.setattr(paper_module, "PAPER_BROKER_DB_PATH", tmp_path / "paper.sqlite")
    paper_module._init_db()

    async def allowed(*args, **kwargs):
        return {"allowed": True, "reason": None}

    from app.brokers.paper.broker import PaperBroker
    first = PaperBroker(user_id="user-a", account_ref="paper-a")
    first._validate_order = allowed
    first.quote = AsyncMock(return_value=BrokerQuote(
        symbol="NSE:INFY", exchange="NSE", last_price=Decimal("100"),
        bid=Decimal("99"), ask=Decimal("101"), volume=1000,
        open=Decimal("100"), high=Decimal("101"), low=Decimal("99"),
        close=Decimal("100"), timestamp=datetime.now(timezone.utc),
    ))
    request = dict(
        symbol="NSE:INFY", side=BrokerSide.BUY, product=ProductType.CNC,
        order_type=OrderType.MARKET, quantity=Decimal("2"),
        client_order_id="durable-client-1",
    )
    result = await first.place_order(**request)
    assert result.local_order_id == "durable-client-1"

    # A fresh instance rehydrates the durable order, trade and position books.
    restarted = PaperBroker(user_id="user-a", account_ref="paper-a")
    orders = await restarted.orders()
    trades = await restarted.trades()
    positions = await restarted.positions()
    assert len(orders.orders) == 1
    assert len(trades.trades) == 1
    assert positions[0].quantity == Decimal("2")

    duplicate = await restarted.place_order(**request)
    assert duplicate.order_id == result.order_id
    assert len((await restarted.trades()).trades) == 1
    with pytest.raises(ValueError, match="different order payload"):
        await restarted.place_order(**{**request, "quantity": Decimal("3")})

    # Account scope is isolated even inside the same paper DB file.
    other_account = PaperBroker(user_id="user-b", account_ref="paper-b")
    assert await other_account.positions() == []


def test_broker_adapters_satisfy_extended_abstract_contract():
    import inspect
    from app.brokers.paper.broker import PaperBroker
    from app.brokers.zerodha.broker import ZerodhaBroker
    from app.brokers.angelone.broker import AngelOneBroker

    assert not inspect.isabstract(PaperBroker)
    assert not inspect.isabstract(ZerodhaBroker)
    assert not inspect.isabstract(AngelOneBroker)


@pytest.mark.asyncio
async def test_orphaned_paper_claim_recovers_as_unknown_without_second_fill(tmp_path, monkeypatch):
    import app.brokers.paper.broker as paper_module
    from app.brokers.paper.broker import PaperBroker

    monkeypatch.setattr(paper_module, "PAPER_BROKER_DB_PATH", tmp_path / "claims.sqlite")
    paper_module._init_db()
    first = PaperBroker(user_id="claim-user", account_ref="paper-claim")
    payload = first._order_request_payload(
        symbol="NSE:TCS", side=BrokerSide.BUY, product=ProductType.CNC,
        order_type=OrderType.MARKET, quantity=Decimal("1"),
        price=None, stop_loss=None, target=None,
    )
    # Simulate a crash immediately after the durable client ID was claimed.
    assert first._claim_client_order("orphan-client-id", payload) is None

    restarted = PaperBroker(user_id="claim-user", account_ref="paper-claim")
    snapshot = await restarted.orders()
    assert len(snapshot.orders) == 1
    assert snapshot.orders[0].status == "unknown"
    assert snapshot.orders[0].local_order_id == "orphan-client-id"

    replay = await restarted.place_order(
        symbol="NSE:TCS", side=BrokerSide.BUY, product=ProductType.CNC,
        order_type=OrderType.MARKET, quantity=Decimal("1"),
        client_order_id="orphan-client-id",
    )
    assert replay.status == "unknown"
    assert await restarted.trades() == BrokerTrades(trades=[], has_more=False, next_cursor=None)
    assert await restarted.positions() == []
