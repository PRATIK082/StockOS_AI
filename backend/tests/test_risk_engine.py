"""Tests for deterministic risk sizing and order validation."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.config import get_settings, reset_settings
from app.services.risk.risk_engine import RiskEngine


@pytest.fixture(autouse=True)
def _reset_settings():
    reset_settings()
    yield
    reset_settings()


class TestCalculateStopPrice:
    @pytest.mark.parametrize("pct", [Decimal("-3"), Decimal("3")])
    def test_buy_stop_is_below_entry_regardless_of_pct_sign(self, pct):
        stop = RiskEngine.calculate_stop_price(Decimal("1500"), "BUY", pct)
        assert stop == Decimal("1455")
        assert stop < Decimal("1500")

    @pytest.mark.parametrize("pct", [Decimal("-3"), Decimal("3")])
    def test_sell_stop_is_above_entry_regardless_of_pct_sign(self, pct):
        stop = RiskEngine.calculate_stop_price(Decimal("1500"), "SELL", pct)
        assert stop == Decimal("1545")
        assert stop > Decimal("1500")

    @pytest.mark.parametrize("pct", [Decimal("0"), Decimal("100"), Decimal("-100")])
    def test_invalid_stop_percentage_rejected(self, pct):
        with pytest.raises(ValueError):
            RiskEngine.calculate_stop_price(Decimal("1500"), "BUY", pct)

    def test_non_positive_entry_rejected(self):
        with pytest.raises(ValueError):
            RiskEngine.calculate_stop_price(Decimal("0"), "BUY", Decimal("3"))


class TestCalculatePositionSize:
    def test_basic_sizing_uses_risk_budget(self):
        result = RiskEngine.calculate_position_size(
            risk_per_trade_rupees=Decimal("2000"),
            entry_price=Decimal("1500"),
            stop_loss_price=Decimal("1400"),
        )
        assert result["quantity"] == Decimal("20")
        assert result["rupees_at_risk"] == Decimal("2000")
        assert result["reason"] is None

    def test_zero_risk_per_unit_rejected(self):
        result = RiskEngine.calculate_position_size(
            risk_per_trade_rupees=Decimal("2000"),
            entry_price=Decimal("1500"),
            stop_loss_price=Decimal("1500"),
        )
        assert result["quantity"] == Decimal("0")
        assert result["reason"] is not None

    def test_tighter_stop_allows_more_units(self):
        tight = RiskEngine.calculate_position_size(
            Decimal("2000"), Decimal("1500"), Decimal("1490")
        )
        wide = RiskEngine.calculate_position_size(
            Decimal("2000"), Decimal("1500"), Decimal("1400")
        )
        assert tight["quantity"] > wide["quantity"]

    def test_buy_stop_above_entry_is_rejected(self):
        result = RiskEngine.calculate_position_size(
            Decimal("2000"), Decimal("1500"), Decimal("1510"), side="BUY"
        )
        assert result["quantity"] == Decimal("0")
        assert "below entry" in result["reason"].lower()

    def test_sell_stop_below_entry_is_rejected(self):
        result = RiskEngine.calculate_position_size(
            Decimal("2000"), Decimal("1500"), Decimal("1490"), side="SELL"
        )
        assert result["quantity"] == Decimal("0")
        assert "above entry" in result["reason"].lower()

    def test_capital_cap_requires_supplied_account_capital(self):
        # No hard-coded ₹100,000 balance is assumed when account capital is absent.
        uncapped = RiskEngine.calculate_position_size(
            Decimal("50000"),
            Decimal("100"),
            Decimal("99"),
            max_capital_deployed_percent=Decimal("10"),
        )
        assert uncapped["quantity"] == Decimal("50000")

        capped = RiskEngine.calculate_position_size(
            Decimal("50000"),
            Decimal("100"),
            Decimal("99"),
            max_capital_deployed_percent=Decimal("10"),
            available_capital_rupees=Decimal("100000"),
        )
        assert capped["quantity"] == Decimal("100")
        assert "capped" in capped["reason"].lower()

    def test_quantity_rounds_down_to_valid_lot_step(self):
        result = RiskEngine.calculate_position_size(
            Decimal("2500"),
            Decimal("100"),
            Decimal("90"),
            quantity_step=Decimal("25"),
        )
        assert result["quantity"] == Decimal("250")
        assert result["rupees_at_risk"] == Decimal("2500")

    def test_contract_multiplier_is_included_in_risk(self):
        result = RiskEngine.calculate_position_size(
            Decimal("1000"),
            Decimal("200"),
            Decimal("190"),
            contract_multiplier=Decimal("10"),
            quantity_step=Decimal("1"),
        )
        assert result["quantity"] == Decimal("10")
        assert result["rupees_at_risk"] == Decimal("1000")

    @pytest.mark.parametrize(
        "risk,entry,stop,step",
        [
            (Decimal("0"), Decimal("100"), Decimal("90"), Decimal("1")),
            (Decimal("100"), Decimal("0"), Decimal("90"), Decimal("1")),
            (Decimal("100"), Decimal("100"), Decimal("90"), Decimal("0")),
        ],
    )
    def test_invalid_inputs_fail_closed(self, risk, entry, stop, step):
        result = RiskEngine.calculate_position_size(
            risk, entry, stop, quantity_step=step
        )
        assert result["quantity"] == Decimal("0")
        assert result["reason"]


class TestDailyLoss:
    def test_daily_loss_check_is_pure_and_detects_projected_loss(self):
        settings = get_settings()
        settings._daily_pnl = -4900.0
        settings.max_daily_loss_rupees = 5000.0

        allowed, reason = RiskEngine.check_daily_loss(Decimal("-200"))
        assert allowed is False
        assert "exceeded" in reason.lower()
        assert settings._daily_pnl == -4900.0

    def test_positive_pnl_can_reduce_projected_daily_loss(self):
        settings = get_settings()
        settings._daily_pnl = -4999.0
        allowed, reason = RiskEngine.check_daily_loss(Decimal("100"))
        assert allowed is True
        assert reason is None
        assert settings._daily_pnl == -4999.0


class TestMaxOpenPositions:
    def test_within_limit(self):
        get_settings().max_open_positions = 20
        assert RiskEngine.check_max_open_positions(5) == (True, None)

    def test_at_limit(self):
        get_settings().max_open_positions = 5
        allowed, reason = RiskEngine.check_max_open_positions(5)
        assert allowed is False
        assert "max" in reason.lower()


class TestCheckOrder:
    def test_valid_buy_order_without_stop_remains_compatible(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("10"), Decimal("1500")
        )
        assert allowed is True
        assert reason is None

    def test_valid_sell_order_without_stop_remains_compatible(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "SELL", Decimal("10"), Decimal("1500")
        )
        assert allowed is True

    def test_invalid_buy_stop_rejected(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("10"), Decimal("1500"),
            stop_loss_price=Decimal("1510"),
        )
        assert allowed is False
        assert "below entry" in reason.lower()

    def test_invalid_sell_stop_rejected(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "SELL", Decimal("10"), Decimal("1500"),
            stop_loss_price=Decimal("1490"),
        )
        assert allowed is False
        assert "above entry" in reason.lower()

    def test_risk_is_quantity_aware(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("10"), Decimal("1500"),
            stop_loss_price=Decimal("1400"),
            max_risk_rupees=Decimal("900"),
        )
        assert allowed is False
        assert "1000.00" in reason

    def test_daily_loss_uses_full_order_risk(self):
        settings = get_settings()
        settings._daily_pnl = -4900.0
        settings.max_daily_loss_rupees = 5000.0
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("10"), Decimal("1500"),
            stop_loss_price=Decimal("1400"),
        )
        assert allowed is False
        assert "daily loss" in reason.lower()

    def test_quantity_must_match_step(self):
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("13"), Decimal("1500"),
            stop_loss_price=Decimal("1400"), quantity_step=Decimal("25"),
        )
        assert allowed is False
        assert "multiple" in reason.lower()

    def test_supplied_open_position_count_is_enforced(self):
        get_settings().max_open_positions = 2
        allowed, reason = RiskEngine.check_order(
            "NSE:RELIANCE", "BUY", Decimal("1"), Decimal("1500"),
            current_open_positions=2,
        )
        assert allowed is False
        assert "max" in reason.lower()

    def test_invalid_prices_and_side_fail_closed(self):
        for side, price in [("BUY", Decimal("-1")), ("UNKNOWN", Decimal("100"))]:
            allowed, reason = RiskEngine.check_order(
                "NSE:RELIANCE", side, Decimal("1"), price
            )
            assert allowed is False
            assert reason
