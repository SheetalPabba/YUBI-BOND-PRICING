"""Business-day calendars and adjustment conventions.

Holidays are *data* (loaded from a file or passed in), never hard-coded.
"""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from pathlib import Path


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"

    @classmethod
    def parse(cls, text: str) -> "BusinessDayConvention":
        return cls(text.strip().upper().replace(" ", "_").replace("-", "_"))


@dataclass(frozen=True)
class Calendar:
    name: str = "WEEKENDS"
    holidays: frozenset[date] = field(default_factory=frozenset)
    weekend: frozenset[int] = frozenset({5, 6})  # Sat, Sun

    @classmethod
    def from_file(cls, path: str | Path, name: str | None = None) -> "Calendar":
        days = set()
        for line in Path(path).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                days.add(date.fromisoformat(line))
        return cls(name=name or Path(path).stem, holidays=frozenset(days))

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def adjust(self, d: date, bdc: BusinessDayConvention) -> date:
        if bdc is BusinessDayConvention.UNADJUSTED or self.is_business_day(d):
            return d
        if bdc is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        rolled = self._roll(d, +1)
        if bdc is BusinessDayConvention.MODIFIED_FOLLOWING and rolled.month != d.month:
            return self._roll(d, -1)
        return rolled

    def add_business_days(self, d: date, n: int) -> date:
        step = 1 if n >= 0 else -1
        remaining = abs(n)
        cur = d
        while remaining:
            cur += timedelta(days=step)
            if self.is_business_day(cur):
                remaining -= 1
        return cur

    def _roll(self, d: date, step: int) -> date:
        cur = d
        for _ in range(366):  # guard against a calendar with no business days
            cur += timedelta(days=step)
            if self.is_business_day(cur):
                return cur
        raise ValueError(f"calendar {self.name} has no business day near {d}")


def is_end_of_month(d: date) -> bool:
    return d.day == _cal.monthrange(d.year, d.month)[1]


def add_months(d: date, months: int, *, end_of_month: bool = False) -> date:
    """Shift by whole months, clamping the day; optionally snap to month end."""
    total = d.year * 12 + (d.month - 1) + months
    y, m = divmod(total, 12)
    m += 1
    last = _cal.monthrange(y, m)[1]
    day = last if end_of_month else min(d.day, last)
    return date(y, m, day)
