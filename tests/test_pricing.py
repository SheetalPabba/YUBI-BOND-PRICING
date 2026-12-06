import math
from datetime import date

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondengine import (
    Bond, BusinessDayConvention, DayCount, PricingError, clean_price, dirty_price, dirty_prices,
    risk, snapshot, yield_from_clean, yield_from_dirty, yields_from_dirty,
)

from conftest import bonds_and_settlements


def annuity_price(c, y, n, f=2, face=100.0):
    """Independent closed form: price on a coupon date with n coupons left."""
    i = y / f
    return face * (c / f) * (1 - (1 + i) ** -n) / i + face * (1 + i) ** -n


def ust():
    return Bond("UST", date(2025, 2, 15), date(2035, 2, 15), 0.04625, 2, DayCount.ACT_ACT_ICMA)


# ---------------------------------------------------------------- exact reference values

@pytest.mark.parametrize("dc", [DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360_US, DayCount.THIRTY_E_360])
def test_par_bond_on_coupon_date_prices_at_par(dc):
    b = Bond("P", date(2024, 4, 22), date(2034, 4, 22), 0.071, 2, dc)
    s = snapshot(b, date(2025, 4, 22))
    assert s.accrued == 0.0
    assert clean_price(s, 0.071) == pytest.approx(100.0, abs=1e-11)


def test_matches_annuity_closed_form():
    b = Bond("A", date(2025, 1, 15), date(2035, 1, 15), 0.05, 2, DayCount.THIRTY_360_US)
    s = snapshot(b, date(2025, 1, 15))
    assert dirty_price(s, 0.06) == pytest.approx(annuity_price(0.05, 0.06, 20), abs=1e-11)
    assert dirty_price(s, 0.06) == pytest.approx(92.5612626, abs=1e-6)


def test_mid_period_act_act_icma_accrual_and_price():
    s = snapshot(ust(), date(2025, 5, 15))
    days_in, elapsed = (date(2025, 8, 15) - date(2025, 2, 15)).days, (date(2025, 5, 15) - date(2025, 2, 15)).days
    assert (days_in, elapsed) == (181, 89)
    assert s.accrued == pytest.approx(100 * 0.04625 / 2 * elapsed / days_in, abs=1e-14)
    w = (days_in - elapsed) / days_in
    y = 0.0431
    expected = annuity_price(0.04625, y, 20) * (1 + y / 2) ** (1 - w)
    assert dirty_price(s, y) == pytest.approx(expected, rel=1e-14)


def test_zero_coupon_closed_form():
    b = Bond("Z", date(2026, 4, 2), date(2027, 4, 1), 0.0, 0, DayCount.ACT_365F)
    s = snapshot(b, date(2026, 12, 7))
    t = (date(2027, 4, 1) - date(2026, 12, 7)).days / 365
    assert dirty_price(s, 0.065) == pytest.approx(100 / 1.065 ** t, rel=1e-15)
    assert s.accrued == 0.0


def test_settlement_bounds():
    with pytest.raises(PricingError):
        snapshot(ust(), date(2035, 2, 15))
    with pytest.raises(PricingError):
        snapshot(ust(), date(2024, 1, 1))


def test_solver_rejects_impossible_targets():
    s = snapshot(ust(), date(2026, 1, 5))
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(PricingError):
            yield_from_dirty(s, bad)
    with pytest.raises(PricingError):
        dirty_price(s, -2.5)  # 1 + y/m <= 0


def test_extreme_but_valid_prices_converge():
    s = snapshot(ust(), date(2026, 1, 5))
    for p in (0.5, 5.0, 300.0, 1500.0):
        y, it = yield_from_dirty(s, p)
        assert dirty_price(s, y) == pytest.approx(p, rel=1e-10)
        assert it <= 100


def test_deterministic_bitwise():
    s = snapshot(ust(), date(2026, 3, 3))
    a = [yield_from_clean(s, p)[0] for p in np.linspace(80, 120, 50)]
    snapshot.cache_clear()
    s = snapshot(ust(), date(2026, 3, 3))
    b = [yield_from_clean(s, p)[0] for p in np.linspace(80, 120, 50)]
    assert a == b


# ---------------------------------------------------------------- property-based invariants

yields = st.floats(-0.02, 0.4)


@settings(max_examples=400, deadline=None)
@given(bonds_and_settlements(), yields)
def test_price_yield_round_trip(bs, y):
    bond, settle = bs
    s = snapshot(bond, settle)
    p = dirty_price(s, y)
    y2, _ = yield_from_dirty(s, p)
    assert abs(y2 - y) < 1e-9
    assert dirty_price(s, y2) == pytest.approx(p, rel=1e-11)


@settings(max_examples=300, deadline=None)
@given(bonds_and_settlements(), yields)
def test_clean_plus_accrued_equals_dirty_and_accrued_bounded(bs, y):
    bond, settle = bs
    s = snapshot(bond, settle)
    assert clean_price(s, y) + s.accrued == pytest.approx(dirty_price(s, y), abs=1e-12)
    assert s.accrued >= 0.0
    if not bond.is_zero_coupon:
        cur = next(p for p in bond.schedule() if p.accrual_end > settle)
        assert s.accrued <= bond.coupon_amount(cur) + 1e-12
        if settle == cur.accrual_start:
            assert s.accrued == 0.0


@settings(max_examples=300, deadline=None)
@given(bonds_and_settlements(), yields, st.floats(1e-4, 0.05))
def test_price_strictly_decreasing_and_convex(bs, y, dy):
    s = snapshot(*bs)
    lo, mid, hi = dirty_price(s, y - dy), dirty_price(s, y), dirty_price(s, y + dy)
    assert lo > mid > hi
    assert lo + hi - 2 * mid > -1e-9 * mid  # convexity (allow float noise)


@settings(max_examples=200, deadline=None)
@given(bonds_and_settlements(), st.floats(0.0, 0.3))
def test_analytic_risk_matches_finite_differences(bs, y):
    s = snapshot(*bs)
    h = 1e-5
    p0, pu, pd = dirty_price(s, y), dirty_price(s, y + h), dirty_price(s, y - h)
    r = risk(s, y)
    fd_dur = -(pu - pd) / (2 * h * p0)
    fd_conv = (pu + pd - 2 * p0) / (h * h * p0)
    assert r.modified_duration == pytest.approx(fd_dur, rel=1e-6, abs=1e-8)
    assert r.convexity == pytest.approx(fd_conv, rel=1e-3, abs=1e-3)
    assert r.macaulay_duration <= s.times_years[-1] + 1e-12  # never beyond final cash flow
    assert r.dv01 == pytest.approx(r.modified_duration * p0 * 1e-4)
    assert r.yield_elasticity == pytest.approx(-r.modified_duration * y)


@settings(max_examples=100, deadline=None)
@given(bonds_and_settlements(), st.lists(yields, min_size=1, max_size=40))
def test_vector_and_scalar_paths_agree(bs, ys):
    s = snapshot(*bs)
    vec = dirty_prices(s, np.array(ys))
    scal = np.array([dirty_price(s, y) for y in ys])
    np.testing.assert_allclose(vec, scal, rtol=1e-12)
    back = yields_from_dirty(s, scal)
    np.testing.assert_allclose(back, ys, atol=1e-9)


def test_duration_of_zero_equals_maturity():
    b = Bond("Z", date(2026, 1, 1), date(2031, 1, 1), 0.0, 0, DayCount.ACT_365F)
    s = snapshot(b, date(2026, 1, 1))
    assert risk(s, 0.07).macaulay_duration == pytest.approx(s.times_years[0], rel=1e-15)
