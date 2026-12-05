"""Transactional account risk ledger.

Mutating methods require a caller-owned transaction:
    async with session.begin():
        await ledger.reserve(...)
PostgreSQL row locks serialize account reservations. SQLite serializes writers;
strict multi-process production use should run on PostgreSQL with concurrency tests.
"""
from __future__ import annotations
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models.risk import RiskAccountState, RiskDailyState, RiskLedgerEntry, RiskReservation

IST = ZoneInfo("Asia/Kolkata")
ZERO = Decimal("0")
SCALE = Decimal("0.0001")

def india_trade_date(now: datetime | None = None) -> date:
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return instant.astimezone(IST).date()

def _money(value: Any, name: str, *, positive: bool = False) -> Decimal:
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a valid decimal") from exc
    if not amount.is_finite() or (positive and amount <= ZERO):
        raise ValueError(f"{name} must be finite" + (" and positive" if positive else ""))
    return amount.quantize(SCALE)

class RiskLedgerService:
    """Durable account risk, P&L, reservations and halt state."""
    def __init__(self, session: AsyncSession):
        self.session = session

    def _insert_ignore(self, model: Any, values: dict[str, Any], keys: list[str]):
        dialect = self.session.get_bind().dialect.name
        if dialect == "sqlite":
            return sqlite_insert(model).values(**values).on_conflict_do_nothing(index_elements=keys)
        if dialect == "postgresql":
            return pg_insert(model).values(**values).on_conflict_do_nothing(index_elements=keys)
        raise RuntimeError(f"Unsupported risk ledger database dialect: {dialect}")

    @staticmethod
    def _scope(user_id: str, broker: str, account_ref: str):
        user, broker_name, account = str(user_id or "").strip(), str(broker or "").strip().lower(), str(account_ref or "").strip()
        if not user or not broker_name or not account or len(account) > 96:
            raise ValueError("Valid user_id, broker and account_ref (max 96 chars) are required")
        return user, broker_name, account

    async def _ensure(self, user_id: str, broker: str, account_ref: str, day: date, limit: Decimal):
        user, br, acct = self._scope(user_id, broker, account_ref)
        await self.session.execute(self._insert_ignore(RiskAccountState, dict(
            user_id=user, broker=br, account_ref=acct, currency="INR",
            reserved_risk=ZERO, halted=False, version=0), ["user_id","broker","account_ref"]))
        await self.session.execute(self._insert_ignore(RiskDailyState, dict(
            user_id=user, broker=br, account_ref=acct, trade_date=day,
            realized_pnl=ZERO, fees_paid=ZERO, unrealized_pnl=ZERO,
            max_daily_loss=limit, version=0), ["user_id","broker","account_ref","trade_date"]))
        account = await self.session.scalar(select(RiskAccountState).where(
            RiskAccountState.user_id==user, RiskAccountState.broker==br,
            RiskAccountState.account_ref==acct).with_for_update())
        daily = await self.session.scalar(select(RiskDailyState).where(
            RiskDailyState.user_id==user, RiskDailyState.broker==br,
            RiskDailyState.account_ref==acct, RiskDailyState.trade_date==day).with_for_update())
        if account is None or daily is None:
            raise RuntimeError("Unable to initialize account risk state")
        daily.max_daily_loss = limit
        return user, br, acct, account, daily

    async def _event(self, user, br, acct, day, kind, amount, key, reference=None):
        if not key or len(key)>128:
            raise ValueError("idempotency_key is required (max 128 chars)")
        result = await self.session.execute(self._insert_ignore(RiskLedgerEntry, dict(
            user_id=user, broker=br, account_ref=acct, trade_date=day,
            event_type=kind, amount=amount, idempotency_key=key,
            reference_id=reference), ["user_id","broker","account_ref","trade_date","idempotency_key"]))
        return bool(result.rowcount)

    async def record_realized_pnl(self, *, user_id, broker, account_ref, amount, idempotency_key, trade_date=None, reference_id=None):
        day = trade_date or india_trade_date()
        value = _money(amount, "amount")
        user, br, acct, _, daily = await self._ensure(user_id, broker, account_ref, day, Decimal("5000"))
        if await self._event(user,br,acct,day,"REALIZED_PNL",value,idempotency_key,reference_id):
            daily.realized_pnl = _money(daily.realized_pnl+value,"realized_pnl")
            daily.version += 1
            return True
        return False

    async def record_fee(self, *, user_id, broker, account_ref, amount, idempotency_key, trade_date=None, reference_id=None):
        day = trade_date or india_trade_date()
        value = _money(amount,"amount",positive=True)
        user, br, acct, _, daily = await self._ensure(user_id,broker,account_ref,day,Decimal("5000"))
        if await self._event(user,br,acct,day,"FEE",value,idempotency_key,reference_id):
            daily.fees_paid = _money(daily.fees_paid+value,"fees_paid")
            daily.version += 1
            return True
        return False

    async def update_unrealized_pnl(self, *, user_id, broker, account_ref, amount, observed_at, snapshot_id, max_daily_loss, trade_date=None):
        if observed_at.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        day = trade_date or india_trade_date(observed_at)
        stamp = observed_at.astimezone(timezone.utc)
        value, limit = _money(amount,"amount"), _money(max_daily_loss,"max_daily_loss",positive=True)
        user,br,acct,_,daily = await self._ensure(user_id,broker,account_ref,day,limit)
        if not self._scope(user,br,acct) or not snapshot_id:
            raise ValueError("snapshot_id is required")
        if not await self._event(user,br,acct,day,"UNREALIZED_SNAPSHOT",value,"mark:"+snapshot_id,snapshot_id):
            return False
        old = daily.unrealized_as_of
        old_utc = old.replace(tzinfo=timezone.utc) if old and old.tzinfo is None else old
        if old_utc is None or stamp > old_utc:
            daily.unrealized_pnl, daily.unrealized_as_of = value, stamp
            daily.version += 1
            return True
        return False

    async def reserve(self, *, user_id, broker, account_ref, intent_id, amount, max_daily_loss, trade_date=None):
        if not intent_id or len(intent_id)>128:
            raise ValueError("intent_id is required (max 128 chars)")
        day = trade_date or india_trade_date()
        risk, limit = _money(amount,"amount",positive=True), _money(max_daily_loss,"max_daily_loss",positive=True)
        user,br,acct,account,daily = await self._ensure(user_id,broker,account_ref,day,limit)
        existing = await self.session.scalar(select(RiskReservation).where(
            RiskReservation.user_id==user, RiskReservation.broker==br,
            RiskReservation.account_ref==acct, RiskReservation.intent_id==intent_id).with_for_update())
        if existing:
            if existing.amount != risk:
                raise ValueError("intent_id already exists with a different risk amount")
            return dict(allowed=existing.status in ("ACTIVE","COMMITTED"), status=existing.status,
                        idempotent=True, reserved_risk=account.reserved_risk, reason=existing.reason)
        net = daily.realized_pnl-daily.fees_paid+daily.unrealized_pnl
        projected = net-account.reserved_risk-risk
        reason = None
        if account.halted:
            reason = account.halt_reason or "Account risk is halted"
        elif projected < -daily.max_daily_loss:
            reason = f"Daily loss budget exceeded: projected {projected:.2f}, limit {-daily.max_daily_loss:.2f}"
        status = "REJECTED" if reason else "ACTIVE"
        self.session.add(RiskReservation(user_id=user,broker=br,account_ref=acct,trade_date=day,
            intent_id=intent_id,amount=risk,status=status,reason=reason))
        if status == "ACTIVE":
            account.reserved_risk = _money(account.reserved_risk+risk,"reserved_risk")
            account.version += 1
        await self.session.flush()
        return dict(allowed=status=="ACTIVE",status=status,idempotent=False,
                    reserved_risk=account.reserved_risk,reason=reason)

    async def _reservation(self,user_id,broker,account_ref,intent_id):
        user,br,acct = self._scope(user_id,broker,account_ref)
        account = await self.session.scalar(select(RiskAccountState).where(
            RiskAccountState.user_id==user,RiskAccountState.broker==br,
            RiskAccountState.account_ref==acct).with_for_update())
        reservation = await self.session.scalar(select(RiskReservation).where(
            RiskReservation.user_id==user,RiskReservation.broker==br,
            RiskReservation.account_ref==acct,RiskReservation.intent_id==intent_id).with_for_update())
        return account,reservation

    async def commit_reservation(self, *, user_id, broker, account_ref, intent_id):
        account,res = await self._reservation(user_id,broker,account_ref,intent_id)
        if account is None or res is None: return False
        if res.status=="COMMITTED": return True
        if res.status!="ACTIVE": return False
        res.status="COMMITTED"; account.version+=1
        await self.session.flush()
        return True

    async def release_reservation(self, *, user_id, broker, account_ref, intent_id, reason="released"):
        account,res = await self._reservation(user_id,broker,account_ref,intent_id)
        if account is None or res is None: return False
        if res.status=="RELEASED": return True
        if res.status not in ("ACTIVE","COMMITTED"): return False
        account.reserved_risk=max(ZERO,_money(account.reserved_risk-res.amount,"reserved_risk"))
        account.version+=1; res.status="RELEASED"; res.reason=str(reason)[:500]
        res.released_at=datetime.now(timezone.utc)
        await self.session.flush()
        return True

    async def resize_reservation(
        self, *, user_id, broker, account_ref, intent_id, new_amount,
        committed: bool = True, reason: str = "execution reconciliation",
    ):
        """Reduce reserved risk to the still-open filled exposure.

        During a partial fill the full risk remains reserved: filled exposure
        plus the working remainder still consume the original risk budget. Once
        cancel/expiry is confirmed, this method releases only the unfilled
        portion and retains the filled portion as committed position exposure.
        """
        amount = _money(new_amount, "new_amount")
        if amount < ZERO:
            raise ValueError("new_amount cannot be negative")
        account, reservation = await self._reservation(
            user_id, broker, account_ref, intent_id
        )
        if account is None or reservation is None:
            return False
        if reservation.status not in ("ACTIVE", "COMMITTED"):
            return reservation.status == "RELEASED" and amount == ZERO
        if amount > reservation.amount:
            raise ValueError("reservation resize cannot increase risk")
        released = _money(reservation.amount - amount, "released")
        account.reserved_risk = max(
            ZERO, _money(account.reserved_risk - released, "reserved_risk")
        )
        account.version += 1
        if amount == ZERO:
            reservation.status = "RELEASED"
            reservation.reason = str(reason)[:500]
            reservation.released_at = datetime.now(timezone.utc)
        else:
            reservation.amount = amount
            reservation.status = "COMMITTED" if committed else "ACTIVE"
            reservation.reason = str(reason)[:500]
        await self.session.flush()
        return True

    async def set_halt(self, *, user_id, broker, account_ref, reason):
        day = india_trade_date()
        user, br, acct = self._scope(user_id, broker, account_ref)
        account = await self.session.scalar(select(RiskAccountState).where(
            RiskAccountState.user_id == user,
            RiskAccountState.broker == br,
            RiskAccountState.account_ref == acct,
        ).with_for_update())
        if account is None:
            account = RiskAccountState(
                user_id=user, broker=br, account_ref=acct,
                currency="INR", reserved_risk=ZERO,
                halted=True, halt_reason=None, version=0,
            )
            self.session.add(account)
            await self.session.flush()
        account.halted = True
        account.halt_reason = str(reason or "Risk halt")[:2000]
        account.version += 1
        await self._event(user, br, acct, day, "HALT", ZERO, f"halt:{account.version}")

    async def clear_halt_after_reconciliation(self, *, user_id, broker, account_ref, reconciled, reconciliation_id):
        if not reconciled or not reconciliation_id:
            raise ValueError("Successful reconciliation proof is required")
        user,br,acct=self._scope(user_id,broker,account_ref)
        account=await self.session.scalar(select(RiskAccountState).where(
            RiskAccountState.user_id==user,RiskAccountState.broker==br,
            RiskAccountState.account_ref==acct).with_for_update())
        if account is None: return False
        account.halted=False; account.halt_reason=None; account.version+=1
        await self.session.flush()
        return True

    async def snapshot(self, *, user_id, broker, account_ref, trade_date=None, max_daily_loss=Decimal("5000")):
        day=trade_date or india_trade_date()
        _,_,_,account,daily=await self._ensure(user_id,broker,account_ref,day,_money(max_daily_loss,"max_daily_loss",positive=True))
        net=_money(daily.realized_pnl-daily.fees_paid+daily.unrealized_pnl,"net_pnl")
        remaining=max(ZERO,_money(daily.max_daily_loss+net-account.reserved_risk,"remaining"))
        return dict(user_id=user_id,broker=broker,account_ref=account_ref,trade_date=day.isoformat(),
            currency=account.currency,realized_pnl=daily.realized_pnl,fees_paid=daily.fees_paid,
            unrealized_pnl=daily.unrealized_pnl,net_pnl_before_open_risk=net,
            reserved_risk=account.reserved_risk,remaining_daily_risk_budget=remaining,
            daily_loss_limit=daily.max_daily_loss,halted=account.halted,
            halt_reason=account.halt_reason,version=account.version,daily_version=daily.version)
