"""Coordinator safety tests: no live routing, and ambiguous submissions remain unresolved."""
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from app.services.execution.durable_orders import DurableOrderCoordinator


@pytest.mark.asyncio
async def test_live_mode_is_rejected_before_broker_factory_or_io():
    class Session:
        def begin(self):
            raise AssertionError("must reject before opening transaction")
    coordinator = DurableOrderCoordinator(Session())
    with patch("app.services.execution.durable_orders.get_settings") as settings, \
         patch("app.services.execution.durable_orders.get_broker") as factory:
        settings.return_value.execution_mode = "LIVE_ENABLED"
        with pytest.raises(RuntimeError, match="PAPER mode only"):
            await coordinator.submit(
                user_id="u", broker_name="zerodha", account_ref="acct",
                idempotency_key="key", symbol="NSE:INFY", side="BUY",
                quantity=Decimal("1"), order_type="MARKET", limit_price=None,
                risk_amount=Decimal("100"), max_daily_loss=Decimal("1000"),
            )
        factory.assert_not_called()


def test_unknown_status_is_not_treated_as_filled():
    from app.services.execution.durable_orders import _status
    assert _status("some-new-broker-state") == "UNKNOWN"
    assert _status("partially_filled") == "PARTIALLY_FILLED"
