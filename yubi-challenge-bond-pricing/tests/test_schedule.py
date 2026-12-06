from datetime import date

import pytest
from hypothesis import given, settings

from bondengine import Bond, BusinessDayConvention, Calendar, DayCount, year_fraction
from bondengine.calendar import add_months

from conftest import bonds_and_settlements

BDC = BusinessDayConvention


def test_regular_semiannual_schedule():
    b = Bond("X", date(2025, 2, 15), date(2027, 2, 15), 0.05, 2, DayCount.ACT_ACT_ICMA,
             business_day_convention=BDC.UNADJUSTED)
    ends = [p.accrual_end for p in b.schedule()]
    assert ends == [date(2025, 8, 15), date(2026, 2, 15), date(2026, 8, 15), date(2027, 2, 15)]
    assert not any(p.is_stub for p in b.schedule())


def test_no_day_of_month_drift_without_eom():
    b = Bond("X", date(2029, 1, 1), date(2030, 8, 31), 0.05, 4, DayCount.THIRTY_360_US,
             end_of_month=False, business_day_convention=BDC.UNADJUSTED)
    ends = [p.accrual_end for p in b.schedule()]
    assert ends[-4:] == [date(2029, 11, 30), date(2030, 2, 28), date(2030, 5, 31), date(2030, 8, 31)]


def test_end_of_month_rule():
    b = Bond("X", date(2025, 6, 10), date(2031, 2, 28), 0.065, 2, DayCount.ACT_ACT_ICMA,
             business_day_convention=BDC.UNADJUSTED)
    ends = [p.accrual_end for p in b.schedule()]
    assert ends[0] == date(2025, 8, 31) and ends[1] == date(2026, 2, 28) and ends[2] == date(2026, 8, 31)


def test_short_front_stub_reference_period():
    b = Bond("X", date(2025, 6, 10), date(2031, 2, 28), 0.065, 2, DayCount.ACT_ACT_ICMA)
    first = b.schedule()[0]
    assert first.is_stub and first.accrual_start == date(2025, 6, 10)
    assert first.ref_start == date(2025, 2, 28) and first.ref_end == date(2025, 8, 31)
    expected = 100 * 0.065 * (date(2025, 8, 31) - date(2025, 6, 10)).days / (2 * 184)
    assert b.coupon_amount(first) == pytest.approx(expected, rel=1e-15)


def test_payment_date_adjustment():
    # 2026-10-31 is a Saturday
    mf = Bond("X", date(2025, 10, 31), date(2026, 10, 31), 0.05, 1, DayCount.ACT_365F,
              business_day_convention=BDC.MODIFIED_FOLLOWING)
    fo = Bond("X", date(2025, 10, 31), date(2026, 10, 31), 0.05, 1, DayCount.ACT_365F,
              business_day_convention=BDC.FOLLOWING)
    assert mf.schedule()[-1].payment_date == date(2026, 10, 30)
    assert fo.schedule()[-1].payment_date == date(2026, 11, 2)
    assert fo.schedule()[-1].accrual_end == date(2026, 10, 31)  # accrual stays unadjusted


def test_holiday_calendar_settlement():
    cal = Calendar(holidays=frozenset({date(2026, 12, 25)}))
    b = Bond("X", date(2025, 1, 1), date(2030, 1, 1), 0.05, 2, DayCount.THIRTY_360_US, calendar=cal)
    assert b.settlement_date(date(2026, 12, 24)) == date(2026, 12, 28)


@pytest.mark.parametrize("kwargs", [
    dict(maturity_date=date(2020, 1, 1)),
    dict(frequency=3),
    dict(coupon_rate=-0.01),
    dict(coupon_rate=float("nan")),
    dict(face=0.0),
    dict(frequency=0),  # zero-coupon with a non-zero coupon
])
def test_invalid_term_sheets_rejected(kwargs):
    base = dict(bond_id="X", issue_date=date(2025, 1, 1), maturity_date=date(2030, 1, 1),
                coupon_rate=0.05, frequency=2, day_count=DayCount.THIRTY_360_US)
    base.update(kwargs)
    with pytest.raises(ValueError):
        Bond(**base)


def test_add_months_clamps():
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2024, 2, 29), -12, end_of_month=True) == date(2023, 2, 28)


@settings(max_examples=300, deadline=None)
@given(bonds_and_settlements())
def test_schedule_invariants(bs):
    bond, _ = bs
    periods = bond.schedule()
    assert periods[0].accrual_start == bond.issue_date
    assert periods[-1].accrual_end == bond.maturity_date
    for a, b in zip(periods, periods[1:]):
        assert a.accrual_end == b.accrual_start  # contiguous, no gaps/overlap
    for p in periods:
        assert p.accrual_start < p.accrual_end
        assert p.ref_start <= p.accrual_start
        assert bond.calendar.is_business_day(p.payment_date) or bond.business_day_convention is BDC.UNADJUSTED
    assert all(not p.is_stub for p in periods[1:])  # only the front period can be irregular
    if bond.day_count is DayCount.ACT_ACT_ICMA:
        for p in periods:
            if not p.is_stub:
                kw = dict(ref_start=p.ref_start, ref_end=p.ref_end, frequency=bond.frequency)
                assert year_fraction(bond.day_count, p.accrual_start, p.accrual_end, **kw) == 1 / bond.frequency
