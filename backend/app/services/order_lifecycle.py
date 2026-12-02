"""Durable, idempotent order-intent state machine.

This service does not call brokers. Persist CREATED intent and its risk reservation
in a DB transaction before the execution worker performs any external side effect.
An ambiguous submit outcome must transition to UNKNOWN and require reconciliation;
never automatically resubmit UNKNOWN intents.
"""
from __future__ import annotations
import hashlib, json
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models.order_lifecycle import OrderIntent, OrderLifecycleEvent

TRANSITIONS = {
 "CREATED":{"RISK_RESERVED","REJECTED"},
 "RISK_RESERVED":{"SUBMITTING","REJECTED"},
 "SUBMITTING":{"ACKNOWLEDGED","PARTIALLY_FILLED","FILLED","REJECTED","UNKNOWN"},
 "UNKNOWN":{"ACKNOWLEDGED","PARTIALLY_FILLED","FILLED","CANCELLED","REJECTED"},
 "ACKNOWLEDGED":{"PARTIALLY_FILLED","FILLED","CANCEL_PENDING","CANCELLED","REJECTED","EXPIRED"},
 "PARTIALLY_FILLED":{"PARTIALLY_FILLED","FILLED","CANCEL_PENDING","CANCELLED","REJECTED","EXPIRED"},
 "CANCEL_PENDING":{"PARTIALLY_FILLED","FILLED","CANCELLED","UNKNOWN"},
 "FILLED":set(),"CANCELLED":set(),"REJECTED":set(),"EXPIRED":set(),
}
TERMINAL={"FILLED","CANCELLED","REJECTED","EXPIRED"}

def canonical_hash(payload:dict)->str:
    raw=json.dumps(payload,sort_keys=True,separators=(",",":"),default=str)
    return hashlib.sha256(raw.encode()).hexdigest()

class OrderLifecycleService:
 def __init__(self,session:AsyncSession): self.session=session
 async def create_intent(self,*,user_id,broker,account_ref,idempotency_key,symbol,side,quantity,order_type,limit_price=None):
    if not idempotency_key or len(idempotency_key)>128: raise ValueError("Valid idempotency_key is required")
    qty=Decimal(str(quantity))
    if not qty.is_finite() or qty<=0: raise ValueError("quantity must be finite and positive")
    side=str(side).upper()
    if side not in {"BUY","SELL"}: raise ValueError("side must be BUY or SELL")
    req={"broker":str(broker).lower(),"account_ref":str(account_ref),"symbol":str(symbol).upper(),"side":side,"quantity":str(qty),"order_type":str(order_type).upper(),"limit_price":str(limit_price) if limit_price is not None else None}
    digest=canonical_hash(req)
    existing=await self.session.scalar(select(OrderIntent).where(OrderIntent.user_id==user_id,OrderIntent.idempotency_key==idempotency_key).with_for_update())
    if existing:
      if existing.request_hash!=digest: raise ValueError("idempotency key already used for a different order payload")
      return existing,True
    row=OrderIntent(user_id=user_id,broker=req["broker"],account_ref=req["account_ref"],idempotency_key=idempotency_key,request_hash=digest,symbol=req["symbol"],side=side,quantity=qty,order_type=req["order_type"],limit_price=Decimal(str(limit_price)) if limit_price is not None else None,status="CREATED")
    self.session.add(row); await self.session.flush()
    await self._event(row,"created","CREATED",None,{"request_hash":digest})
    return row,False
 async def _event(self,row,event_key,event_type,to_status,payload=None):
    self.session.add(OrderLifecycleEvent(intent_id=row.id,event_key=event_key,event_type=event_type,from_status=row.status,to_status=to_status,payload_json=json.dumps(payload,sort_keys=True,default=str) if payload else None))
    await self.session.flush()
 async def transition(self,*,intent_id,user_id,to_status,event_key,payload=None,broker_order_id=None,error=None):
    target=str(to_status).upper()
    row=await self.session.scalar(select(OrderIntent).where(OrderIntent.id==intent_id,OrderIntent.user_id==user_id).with_for_update())
    if row is None: raise LookupError("order intent not found")
    prior=await self.session.scalar(select(OrderLifecycleEvent).where(OrderLifecycleEvent.intent_id==row.id,OrderLifecycleEvent.event_key==event_key))
    if prior: return row,True
    if target not in TRANSITIONS.get(row.status,set()): raise ValueError(f"invalid order transition {row.status} -> {target}")
    previous=row.status; row.status=target
    if broker_order_id: row.broker_order_id=str(broker_order_id)
    if error: row.last_error=str(error)[:2000]
    row.reconciliation_required=(target=="UNKNOWN")
    if target=="SUBMITTING": row.submitted_at=datetime.now(timezone.utc)
    await self._event(row,event_key,"STATUS_CHANGED",target,{"from":previous,"payload":payload,"error":error})
    return row,False
