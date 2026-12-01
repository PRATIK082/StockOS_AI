"""Persistence and lifecycle tests for the durable account risk ledger."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models.user import User
from app.db.models.risk import RiskAccountState, RiskReservation
from app.services.risk.risk_ledger import RiskLedgerService, india_trade_date


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            session.add(User(email="ledger@example.test", username="ledger-test", hashed_password="not-a-real-password"))
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_reservation_is_idempotent_and_release_is_repeat_safe(db_session):
    ledger = RiskLedgerService(db_session)
    day = date(2026, 12, 1)
    async with db_session.begin():
        first = await ledger.reserve(user_id="user-id", broker="paper", account_ref="paper-1",
            intent_id="intent-1", amount=Decimal("1000"), max_daily_loss=Decimal("5000"), trade_date=day)
        second = await ledger.reserve(user_id="user-id", broker="paper", account_ref="paper-1",
            intent_id="intent-1", amount=Decimal("1000"), max_daily_loss=Decimal("5000"), trade_date=day)
        assert first["allowed"] and not first["idempotent"]
        assert second["allowed"] and second["idempotent"]
        assert first["reserved_risk"] == second["reserved_risk"] == Decimal("1000.0000")
        assert await ledger.release_reservation(user_id="user-id", broker="paper", account_ref="paper-1", intent_id="intent-1")
        assert await ledger.release_reservation(user_id="user-id", broker="paper", account_ref="paper-1", intent_id="intent-1")
    async with db_session.begin():
        state = await db_session.get(RiskAccountState, ( ))
        snapshot = await ledger.snapshot(user_id="user-id", broker="paper", account_ref="paper-1", trade_date=day)
        assert snapshot["reserved_risk"] == Decimal("0.0000")


@pytest.mark.asyncio
async def test_daily_loss_limit_blocks_new_reservation(db_session):
    ledger = RiskLedgerService(db_session)
    day = date(2026, 12, 1)
    async with db_session.begin():
        await ledger.record_realized_pnl(user_id="user-id", broker="paper", account_ref="paper-1",
            amount=Decimal("-4800"), idempotency_key="fill-1", trade_date=day)
        await ledger.record_fee(user_id="user-id", broker="paper", account_ref="paper-1",
            amount=Decimal("100"), idempotency_key="fee-1", trade_date=day)
        result = await ledger.reserve(user_id="user-id", broker="paper", account_ref="paper-1",
            intent_id="intent-too-large", amount=Decimal("200"), max_daily_loss=Decimal("5000"), trade_date=day)
        assert result["allowed"] is False
        assert result["status"] == "REJECTED"


@pytest.mark.asyncio
async def test_realized_pnl_and_fees_are_idempotent(db_session):
    ledger = RiskLedgerService(db_session)
    day = date(2026, 12, 1)
    async with db_session.begin():
        assert await ledger.record_realized_pnl(user_id="user-id", broker="paper", account_ref="paper-1",
            amount=Decimal("1500"), idempotency_key="trade-fill-1", trade_date=day)
        assert not await ledger.record_realized_pnl(user_id="user-id", broker="paper", account_ref="paper-1",
            amount=Decimal("1500"), idempotency_key="trade-fill-1", trade_date=day)
        assert await ledger.record_fee(user_id="user-id", broker="paper", account_ref="paper-1",
            amount=Decimal("25"), idempotency_key="fee-fill-1", trade_date=day)
        snap = await ledger.snapshot(user_id="user-id", broker="paper", account_ref="paper-1", trade_date=day)
        assert snap["realized_pnl"] == Decimal("1500.0000")
        assert snap["fees_paid"] == Decimal("25.0000")
        assert snap["net_pnl_before_open_risk"] == Decimal("1475.0000")


@pytest.mark.asyncio
async def test_halt_blocks_reservation_and_requires_reconciliation_to_clear(db_session):
    ledger = RiskLedgerService(db_session)
    async with db_session.begin():
        await ledger.set_halt(user_id="user-id", broker="paper", account_ref="paper-1", reason="manual safety stop")
        blocked = await ledger.reserve(user_id="user-id", broker="paper", account_ref="paper-1",
            intent_id="halted-intent", amount=Decimal("10"), max_daily_loss=Decimal("5000"))
        assert not blocked["allowed"]
        with pytest.raises(ValueError):
            await ledger.clear_halt_after_reconciliation(user_id="user-id", broker="paper",
                account_ref="paper-1", reconciled=False, reconciliation_id="")
        assert await ledger.clear_halt_after_reconciliation(user_id="user-id", broker="paper",
            account_ref="paper-1", reconciled=True, reconciliation_id="recon-123")


def test_india_trade_date_uses_ist_and_rejects_naive_datetime():
    instant = datetime(2026, 11, 30, 19, 0, tzinfo=timezone.utc)
    assert india_trade_date(instant) == date(2026, 12, 1)
    with pytest.raises(ValueError):
        india_trade_date(datetime(2026, 12, 1, 10, 0))
