"""Focused tests for durable order intent persistence and state transitions."""
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models.user import User
from app.services.order_lifecycle import OrderLifecycleService


@pytest.fixture
async def order_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            session.add(User(id="order-user", email="orders@example.test",
                             username="orders-test", hashed_password="not-real"))
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_intent_idempotency_and_payload_mismatch(order_session):
    svc = OrderLifecycleService(order_session)
    async with order_session.begin():
        first, duplicate = await svc.create_intent(
            user_id="order-user", broker="paper", account_ref="paper-1",
            idempotency_key="client-123", symbol="NSE:INFY", side="BUY",
            quantity=Decimal("2"), order_type="MARKET")
        again, is_duplicate = await svc.create_intent(
            user_id="order-user", broker="paper", account_ref="paper-1",
            idempotency_key="client-123", symbol="NSE:INFY", side="BUY",
            quantity=Decimal("2"), order_type="MARKET")
        assert first.id == again.id
        assert not duplicate and is_duplicate
        with pytest.raises(ValueError):
            await svc.create_intent(
                user_id="order-user", broker="paper", account_ref="paper-1",
                idempotency_key="client-123", symbol="NSE:TCS", side="BUY",
                quantity=Decimal("2"), order_type="MARKET")


@pytest.mark.asyncio
async def test_unknown_submit_cannot_be_retried_blindly(order_session):
    svc = OrderLifecycleService(order_session)
    async with order_session.begin():
        intent, _ = await svc.create_intent(
            user_id="order-user", broker="paper", account_ref="paper-1",
            idempotency_key="client-456", symbol="NSE:INFY", side="BUY",
            quantity=Decimal("1"), order_type="MARKET")
        for status, key in [("RISK_RESERVED", "risk"), ("SUBMITTING", "submit")]:
            await svc.transition(intent_id=intent.id, user_id="order-user",
                                 to_status=status, event_key=key)
        unknown, _ = await svc.transition(
            intent_id=intent.id, user_id="order-user", to_status="UNKNOWN",
            event_key="timeout")
        assert unknown.reconciliation_required
        with pytest.raises(ValueError):
            await svc.transition(intent_id=intent.id, user_id="order-user",
                                 to_status="SUBMITTING", event_key="blind-retry")


@pytest.mark.asyncio
async def test_partial_fill_and_terminal_state(order_session):
    svc = OrderLifecycleService(order_session)
    async with order_session.begin():
        intent, _ = await svc.create_intent(
            user_id="order-user", broker="paper", account_ref="paper-1",
            idempotency_key="client-789", symbol="NSE:INFY", side="SELL",
            quantity=Decimal("5"), order_type="LIMIT", limit_price="1500")
        for status, key in [
            ("RISK_RESERVED", "r"), ("SUBMITTING", "s"), ("ACKNOWLEDGED", "a"),
            ("PARTIALLY_FILLED", "p"), ("FILLED", "f"),
        ]:
            await svc.transition(intent_id=intent.id, user_id="order-user",
                                 to_status=status, event_key=key)
        with pytest.raises(ValueError):
            await svc.transition(intent_id=intent.id, user_id="order-user",
                                 to_status="CANCELLED", event_key="late-cancel")
