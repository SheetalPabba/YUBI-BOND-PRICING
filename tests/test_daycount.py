from datetime import date

import pytest

from bondengine import DayCount, year_fraction


def yf(dc, a, b, **kw):
    return year_fraction(dc, date.fromisoformat(a), date.fromisoformat(b), **kw)


def test_act_360_and_365f():
    assert yf(DayCount.ACT_360, "2026-01-01", "2026-01-31") == 30 / 360
    assert yf(DayCount.ACT_365F, "2024-01-01", "2025-01-01") == 366 / 365


@pytest.mark.parametrize("a,b,days", [
    ("2024-01-31", "2024-02-29", 29),   # D1=31 -> 30
    ("2024-01-30", "2024-03-31", 60),   # D2=31 and D1>=30 -> 30
    ("2024-01-15", "2024-03-31", 76),   # D2=31 kept when D1<30
    ("2024-02-29", "2024-08-31", 182),
])
def test_30_360_us_bond_basis(a, b, days):
    assert yf(DayCount.THIRTY_360_US, a, b) == days / 360


@pytest.mark.parametrize("a,b,days", [
    ("2024-02-28", "2024-03-31", 32),
    ("2024-01-15", "2024-03-31", 75),   # differs from US basis
    ("2024-01-31", "2024-07-31", 180),
])
def test_30e_360(a, b, days):
    assert yf(DayCount.THIRTY_E_360, a, b) == days / 360


def test_act_act_isda_splits_years():
    assert yf(DayCount.ACT_ACT_ISDA, "2023-12-30", "2024-01-02") == pytest.approx(2 / 365 + 1 / 366, abs=1e-15)
    assert yf(DayCount.ACT_ACT_ISDA, "2024-01-01", "2025-01-01") == 1.0
    assert yf(DayCount.ACT_ACT_ISDA, "2024-05-05", "2024-05-05") == 0.0


def test_act_act_icma_full_period_is_exact():
    for rs, re in [("2025-02-15", "2025-08-15"), ("2025-08-15", "2026-02-15"), ("2024-02-29", "2024-08-31")]:
        kw = dict(ref_start=date.fromisoformat(rs), ref_end=date.fromisoformat(re), frequency=2)
        assert yf(DayCount.ACT_ACT_ICMA, rs, re, **kw) == 0.5


def test_icma_requires_reference_period():
    with pytest.raises(ValueError):
        yf(DayCount.ACT_ACT_ICMA, "2025-01-01", "2025-02-01")
    with pytest.raises(ValueError):
        yf(DayCount.ACT_ACT_ICMA, "2025-01-01", "2025-09-01",
           ref_start=date(2025, 2, 15), ref_end=date(2025, 8, 15), frequency=2)


def test_reversed_dates_rejected():
    with pytest.raises(ValueError):
        yf(DayCount.ACT_360, "2026-02-01", "2026-01-01")


def test_parse_aliases():
    assert DayCount.parse("act/365") is DayCount.ACT_365F
    assert DayCount.parse("30/360 US") is DayCount.THIRTY_360_US
    with pytest.raises(ValueError):
        DayCount.parse("BUS/252")
