"""Day-count conventions.

Every function is pure and deterministic. Year fractions are returned as
Python floats computed from *integer* day counts, so the only rounding happens
in one final division.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date
from enum import Enum


class DayCount(str, Enum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    THIRTY_360_US = "30/360"  # ISDA 2006 4.16(f) "30/360, Bond Basis"
    THIRTY_E_360 = "30E/360"  # ISDA 2006 4.16(g) "Eurobond Basis"
    ACT_ACT_ISDA = "ACT/ACT-ISDA"
    ACT_ACT_ICMA = "ACT/ACT-ICMA"  # ICMA Rule 251, needs reference period

    @classmethod
    def parse(cls, text: str) -> "DayCount":
        key = text.strip().upper().replace(" ", "")
        for dc in cls:
            if dc.value.upper().replace(" ", "") == key:
                return dc
        aliases = {
            "30/360US": cls.THIRTY_360_US,
            "30U/360": cls.THIRTY_360_US,
            "ACT/365": cls.ACT_365F,
            "ACT/ACT": cls.ACT_ACT_ICMA,
            "ACTUAL/ACTUAL": cls.ACT_ACT_ICMA,
        }
        if key in aliases:
            return aliases[key]
        raise ValueError(f"unknown day-count convention: {text!r}")


def _thirty_360_days(d1: date, d2: date, *, european: bool) -> int:
    y1, m1, dd1 = d1.year, d1.month, d1.day
    y2, m2, dd2 = d2.year, d2.month, d2.day
    if european:
        dd1 = min(dd1, 30)
        dd2 = min(dd2, 30)
    else:
        if dd1 == 31:
            dd1 = 30
        if dd2 == 31 and dd1 >= 30:
            dd2 = 30
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (dd2 - dd1)


def _act_act_isda(d1: date, d2: date) -> float:
    if d1 == d2:
        return 0.0
    total = 0.0
    cur = d1
    while cur.year < d2.year:
        year_end = date(cur.year + 1, 1, 1)
        total += (year_end - cur).days / (366 if _cal.isleap(cur.year) else 365)
        cur = year_end
    total += (d2 - cur).days / (366 if _cal.isleap(cur.year) else 365)
    return total


def day_count_days(dc: DayCount, d1: date, d2: date) -> int:
    """Day count numerator (used for accrued-days reporting)."""
    if dc in (DayCount.THIRTY_360_US, DayCount.THIRTY_E_360):
        return _thirty_360_days(d1, d2, european=dc is DayCount.THIRTY_E_360)
    return (d2 - d1).days


def year_fraction(
    dc: DayCount,
    d1: date,
    d2: date,
    *,
    ref_start: date | None = None,
    ref_end: date | None = None,
    frequency: int | None = None,
) -> float:
    """Year fraction between ``d1`` and ``d2`` (d1 <= d2).

    ACT/ACT-ICMA requires the coupon reference period ``[ref_start, ref_end]``
    and the coupon frequency; ``d1``/``d2`` must lie inside that period.
    """
    if d2 < d1:
        raise ValueError(f"year_fraction requires d1 <= d2, got {d1} > {d2}")
    if dc is DayCount.ACT_360:
        return (d2 - d1).days / 360.0
    if dc is DayCount.ACT_365F:
        return (d2 - d1).days / 365.0
    if dc in (DayCount.THIRTY_360_US, DayCount.THIRTY_E_360):
        return _thirty_360_days(d1, d2, european=dc is DayCount.THIRTY_E_360) / 360.0
    if dc is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(d1, d2)
    if dc is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not frequency:
            raise ValueError("ACT/ACT-ICMA needs ref_start, ref_end and frequency")
        if not (ref_start <= d1 <= d2 <= ref_end):
            raise ValueError("ACT/ACT-ICMA dates must lie inside the reference period")
        return (d2 - d1).days / (frequency * (ref_end - ref_start).days)
    raise ValueError(f"unsupported day count {dc}")  # pragma: no cover
