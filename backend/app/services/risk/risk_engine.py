"""Deterministic order validation and risk-based position sizing.

The risk engine contains pure calculations only. Durable account-level risk
accounting and exposure reservations belong to the portfolio/risk ledger, not
to this module or the mutable settings singleton.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Any, Optional, Tuple

from app.core.config import get_settings

ZERO = Decimal("0")
ONE_HUNDRED = Decimal("100")


def _decimal(value: Any, field: str) -> Decimal:
    """Convert a numeric input to Decimal without accepting NaN or infinity."""
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid decimal number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def _empty_sizing(reason: str) -> dict[str, Any]:
    return {
        "quantity": ZERO,
        "rupees_at_risk": ZERO,
        "risk_per_unit": ZERO,
        "notional": ZERO,
        "reason": reason,
    }


class RiskEngine:
    """Pure, deterministic checks for new order intents.

    This class does not submit orders, reserve account exposure, or mutate
    daily P&L. Callers must supply account context when an account-level check
    is needed. A successful result is a calculation, not an execution approval.
    """

    @staticmethod
    def calculate_stop_price(
        entry_price: Decimal,
        side: str,
        stop_loss_pct: Decimal,
    ) -> Decimal:
        """Return a protective stop using a positive distance percentage.

        Positive and negative configuration values are both accepted as a
        distance; sign never changes the protective direction:
        BUY -> below entry, SELL -> above entry.
        """
        entry = _decimal(entry_price, "entry_price")
        pct = abs(_decimal(stop_loss_pct, "stop_loss_pct"))
        normalized_side = str(side).upper()

        if entry <= ZERO:
            raise ValueError("entry_price must be greater than zero")
        if normalized_side not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        if pct <= ZERO or pct >= ONE_HUNDRED:
            raise ValueError("stop_loss_pct must be greater than 0 and less than 100")

        fraction = pct / ONE_HUNDRED
        if normalized_side == "BUY":
            stop = entry * (ONE_HUNDRED - pct) / ONE_HUNDRED
        else:
            stop = entry * (ONE_HUNDRED + pct) / ONE_HUNDRED

        if stop <= ZERO:
            raise ValueError("calculated stop price must be greater than zero")
        return stop

    @staticmethod
    def calculate_position_size(
        risk_per_trade_rupees: Decimal,
        entry_price: Decimal,
        stop_loss_price: Decimal,
        max_capital_deployed_percent: Optional[Decimal] = None,
        *,
        available_capital_rupees: Optional[Decimal] = None,
        contract_multiplier: Decimal = Decimal("1"),
        quantity_step: Decimal = Decimal("1"),
        side: str = "BUY",
    ) -> dict[str, Any]:
        """Calculate a whole valid quantity under a rupee risk budget.

        Position risk is:
            quantity * abs(entry - stop) * contract_multiplier

        If available_capital_rupees is supplied, the optional capital
        percentage cap is also applied. There is deliberately no assumed or
        hard-coded account balance. quantity_step can represent an exchange
        lot size; the returned quantity is rounded down to a valid multiple.
        """
        try:
            risk_budget = _decimal(risk_per_trade_rupees, "risk_per_trade_rupees")
            entry = _decimal(entry_price, "entry_price")
            stop = _decimal(stop_loss_price, "stop_loss_price")
            multiplier = _decimal(contract_multiplier, "contract_multiplier")
            step = _decimal(quantity_step, "quantity_step")
            normalized_side = str(side).upper()
        except ValueError as exc:
            return _empty_sizing(str(exc))

        if normalized_side not in {"BUY", "SELL"}:
            return _empty_sizing("side must be BUY or SELL")
        if risk_budget <= ZERO:
            return _empty_sizing("risk_per_trade_rupees must be greater than zero")
        if entry <= ZERO or stop <= ZERO:
            return _empty_sizing("entry_price and stop_loss_price must be greater than zero")
        if multiplier <= ZERO:
            return _empty_sizing("contract_multiplier must be greater than zero")
        if step <= ZERO:
            return _empty_sizing("quantity_step must be greater than zero")
        if normalized_side == "BUY" and stop >= entry:
            return _empty_sizing("BUY protective stop must be below entry price")
        if normalized_side == "SELL" and stop <= entry:
            return _empty_sizing("SELL protective stop must be above entry price")

        risk_per_unit = abs(entry - stop) * multiplier
        if risk_per_unit <= ZERO:
            return _empty_sizing("Entry price equals stop loss price — risk cannot be determined")

        raw_quantity = risk_budget / risk_per_unit
        reason: Optional[str] = None

        # Capital caps are only meaningful with an actual account-capital
        # snapshot. Never silently assume a simulated account balance.
        if available_capital_rupees is not None:
            try:
                available_capital = _decimal(
                    available_capital_rupees, "available_capital_rupees"
                )
                capital_pct = (
                    _decimal(max_capital_deployed_percent, "max_capital_deployed_percent")
                    if max_capital_deployed_percent is not None
                    else _decimal(
                        get_settings().max_capital_deployed_percent,
                        "max_capital_deployed_percent",
                    )
                )
            except ValueError as exc:
                return _empty_sizing(str(exc))

            if available_capital <= ZERO:
                return _empty_sizing("available_capital_rupees must be greater than zero")
            if capital_pct <= ZERO or capital_pct > ONE_HUNDRED:
                return _empty_sizing(
                    "max_capital_deployed_percent must be greater than zero and at most 100"
                )

            max_notional = available_capital * capital_pct / ONE_HUNDRED
            raw_quantity_by_capital = max_notional / (entry * multiplier)
            if raw_quantity_by_capital < raw_quantity:
                raw_quantity = raw_quantity_by_capital
                reason = (
                    "Quantity capped by available capital "
                    f"({capital_pct}% of supplied capital)"
                )

        # Round down to the nearest valid quantity step (for example, a
        # complete exchange lot). Never round upward into excess risk.
        quantity = (raw_quantity / step).to_integral_value(rounding=ROUND_DOWN) * step
        if quantity <= ZERO:
            return _empty_sizing(
                reason or "Risk budget is insufficient for one valid quantity step"
            )

        rupees_at_risk = quantity * risk_per_unit
        notional = quantity * entry * multiplier
        return {
            "quantity": quantity,
            "rupees_at_risk": rupees_at_risk,
            "risk_per_unit": risk_per_unit,
            "notional": notional,
            "reason": reason,
        }

    @staticmethod
    def check_daily_loss(
        proposed_pnl_rupees: Decimal,
        *,
        current_daily_pnl_rupees: Optional[Decimal] = None,
        max_daily_loss_rupees: Optional[Decimal] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Purely evaluate projected daily P&L; this method never mutates state."""
        settings = get_settings()
        try:
            proposed = _decimal(proposed_pnl_rupees, "proposed_pnl_rupees")
            current = _decimal(
                current_daily_pnl_rupees
                if current_daily_pnl_rupees is not None
                else getattr(settings, "_daily_pnl", ZERO),
                "current_daily_pnl_rupees",
            )
            limit = _decimal(
                max_daily_loss_rupees
                if max_daily_loss_rupees is not None
                else settings.max_daily_loss_rupees,
                "max_daily_loss_rupees",
            )
        except ValueError as exc:
            return False, str(exc)

        if limit <= ZERO:
            return False, "max_daily_loss_rupees must be greater than zero"

        projected = current + proposed
        if projected < -limit:
            return (
                False,
                f"Daily loss limit would be exceeded: projected {projected:.2f}, "
                f"limit {-limit:.2f}",
            )
        return True, None

    @staticmethod
    def check_max_open_positions(current_open: int) -> Tuple[bool, Optional[str]]:
        """Check whether one more distinct position may be opened."""
        settings = get_settings()
        if current_open < 0:
            return False, "current_open positions cannot be negative"
        result = settings.can_open_more_positions(current_open + 1)
        if not result["allowed"]:
            return False, result["reason"]
        return True, None

    @staticmethod
    def check_order(
        symbol: str,
        side: str,
        quantity: Decimal,
        entry_price: Decimal,
        stop_loss_price: Optional[Decimal] = None,
        target_price: Optional[Decimal] = None,
        *,
        contract_multiplier: Decimal = Decimal("1"),
        quantity_step: Decimal = Decimal("1"),
        max_risk_rupees: Optional[Decimal] = None,
        current_daily_pnl_rupees: Optional[Decimal] = None,
        max_daily_loss_rupees: Optional[Decimal] = None,
        current_open_positions: Optional[int] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Validate order arithmetic and supplied risk/account constraints.

        Account position count is checked only when supplied; this function
        cannot safely invent account state. Durable reservations and race-free
        account controls are implemented in the portfolio/risk ledger layer.
        """
        normalized_side = str(side).upper()
        if normalized_side not in {"BUY", "SELL"}:
            return False, "side must be BUY or SELL"

        try:
            qty = _decimal(quantity, "quantity")
            entry = _decimal(entry_price, "entry_price")
            multiplier = _decimal(contract_multiplier, "contract_multiplier")
            step = _decimal(quantity_step, "quantity_step")
        except ValueError as exc:
            return False, str(exc)

        if qty <= ZERO:
            return False, "Quantity must be positive"
        if entry <= ZERO:
            return False, "Entry price must be greater than zero"
        if multiplier <= ZERO:
            return False, "contract_multiplier must be greater than zero"
        if step <= ZERO:
            return False, "quantity_step must be greater than zero"
        if qty % step != ZERO:
            return False, f"Quantity must be a multiple of {step}"

        risk_amount = ZERO
        if stop_loss_price is not None:
            try:
                stop = _decimal(stop_loss_price, "stop_loss_price")
            except ValueError as exc:
                return False, str(exc)
            if stop <= ZERO:
                return False, "Stop loss price must be greater than zero"
            if normalized_side == "BUY" and stop >= entry:
                return False, "BUY protective stop must be below entry price"
            if normalized_side == "SELL" and stop <= entry:
                return False, "SELL protective stop must be above entry price"
            risk_amount = qty * abs(entry - stop) * multiplier

        if target_price is not None:
            try:
                target = _decimal(target_price, "target_price")
            except ValueError as exc:
                return False, str(exc)
            if target <= ZERO:
                return False, "Target price must be greater than zero"
            if normalized_side == "BUY" and target <= entry:
                return False, "BUY target must be above entry price"
            if normalized_side == "SELL" and target >= entry:
                return False, "SELL target must be below entry price"

        if max_risk_rupees is not None:
            try:
                risk_limit = _decimal(max_risk_rupees, "max_risk_rupees")
            except ValueError as exc:
                return False, str(exc)
            if risk_limit <= ZERO:
                return False, "max_risk_rupees must be greater than zero"
            if stop_loss_price is None:
                return False, "Stop loss price is required when max_risk_rupees is supplied"
            if risk_amount > risk_limit:
                return (
                    False,
                    f"Order risk {risk_amount:.2f} exceeds per-order limit {risk_limit:.2f}",
                )

        if stop_loss_price is not None:
            daily_ok, daily_reason = RiskEngine.check_daily_loss(
                -risk_amount,
                current_daily_pnl_rupees=current_daily_pnl_rupees,
                max_daily_loss_rupees=max_daily_loss_rupees,
            )
            if not daily_ok:
                return False, daily_reason

        if current_open_positions is not None:
            allowed, reason = RiskEngine.check_max_open_positions(current_open_positions)
            if not allowed:
                return False, reason

        return True, None
