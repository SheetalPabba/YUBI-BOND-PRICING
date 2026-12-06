"""Term sheet model and coupon schedule generation."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

from .calendar import BusinessDayConvention, Calendar, add_months, is_end_of_month
from .daycount import DayCount, year_fraction

VALID_FREQUENCIES = (0, 1, 2, 4, 12)


@dataclass(frozen=True)
class Period:
    accrual_start: date  # unadjusted
    accrual_end: date  # unadjusted
    ref_start: date  # notional regular period (differs from accrual_start for a stub)
    ref_end: date
    payment_date: date  # adjusted with the business-day convention
    is_stub: bool


@dataclass(frozen=True)
class Bond:
    """Fixed-rate bullet bond (``frequency=0`` means zero-coupon)."""

    bond_id: str
    issue_date: date
    maturity_date: date
    coupon_rate: float  # decimal, e.g. 0.0725 for 7.25%
    frequency: int
    day_count: DayCount
    face: float = 100.0
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    settlement_days: int = 1
    end_of_month: bool = True
    calendar: Calendar = field(default_factory=Calendar)

    def __post_init__(self) -> None:
        errors = []
        if not self.bond_id:
            errors.append("bond_id is empty")
        if self.maturity_date <= self.issue_date:
            errors.append("maturity_date must be after issue_date")
        if self.frequency not in VALID_FREQUENCIES:
            errors.append(f"frequency must be one of {VALID_FREQUENCIES}")
        if not math.isfinite(self.coupon_rate) or not 0.0 <= self.coupon_rate < 1.0:
            errors.append("coupon_rate must be a decimal in [0, 1)")
        if self.frequency == 0 and self.coupon_rate != 0.0:
            errors.append("zero-coupon bond (frequency=0) must have coupon_rate=0")
        if self.frequency == 0 and self.day_count is DayCount.ACT_ACT_ICMA:
            errors.append("ACT/ACT-ICMA needs a coupon frequency")
        if not math.isfinite(self.face) or self.face <= 0:
            errors.append("face must be positive")
        if not 0 <= self.settlement_days <= 10:
            errors.append("settlement_days must be in [0, 10]")
        if errors:
            raise ValueError(f"invalid term sheet {self.bond_id!r}: " + "; ".join(errors))

    @property
    def is_zero_coupon(self) -> bool:
        return self.frequency == 0

    @property
    def months_per_period(self) -> int:
        return 12 // self.frequency

    def settlement_date(self, trade_date: date) -> date:
        return self.calendar.add_business_days(trade_date, self.settlement_days)

    def schedule(self) -> tuple[Period, ...]:
        return _schedule(self)

    def coupon_amount(self, p: Period) -> float:
        yf = year_fraction(
            self.day_count,
            p.accrual_start,
            p.accrual_end,
            ref_start=p.ref_start,
            ref_end=p.ref_end,
            frequency=self.frequency or None,
        )
        return self.face * self.coupon_rate * yf


@lru_cache(maxsize=65536)
def _schedule(bond: Bond) -> tuple[Period, ...]:
    """Generate coupon periods backwards from maturity.

    Dates are computed as ``maturity - k * months`` from the anchor (not
    cumulatively) so the day-of-month never drifts (31 -> 30 -> 28 ...).
    An irregular first period becomes a short front stub whose reference
    period is the notional regular period ending at the first coupon date.
    """
    adj = lambda d: bond.calendar.adjust(d, bond.business_day_convention)  # noqa: E731
    if bond.is_zero_coupon:
        return (
            Period(bond.issue_date, bond.maturity_date, bond.issue_date,
                   bond.maturity_date, adj(bond.maturity_date), False),
        )
    step = bond.months_per_period
    eom = bond.end_of_month and is_end_of_month(bond.maturity_date)
    dates = [bond.maturity_date]
    k = 1
    while True:
        d = add_months(bond.maturity_date, -k * step, end_of_month=eom)
        if d <= bond.issue_date:
            notional_start = d
            break
        dates.append(d)
        k += 1
    dates.reverse()  # ascending coupon dates

    periods = []
    prev = bond.issue_date
    for i, end in enumerate(dates):
        if i == 0:
            stub = notional_start != bond.issue_date
            ref_start = notional_start
        else:
            stub = False
            ref_start = prev
        periods.append(Period(prev, end, ref_start, end, adj(end), stub))
        prev = end
    return tuple(periods)
