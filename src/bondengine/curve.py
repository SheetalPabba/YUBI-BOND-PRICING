"""Zero curve discounting and Z-spread."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np

from .daycount import DayCount, year_fraction
from .pricing import CashflowSnapshot, PricingError, _solve_decreasing


@dataclass(frozen=True)
class ZeroCurve:
    """Continuously-compounded zero rates on ACT/365F year times.

    Linear interpolation on rates, flat extrapolation at both ends.
    """

    reference_date: date
    times: tuple[float, ...]
    rates: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.times) != len(self.rates) or not self.times:
            raise ValueError("curve needs equal, non-empty times and rates")
        if any(t2 <= t1 for t1, t2 in zip(self.times, self.times[1:])):
            raise ValueError("curve times must be strictly increasing")
        if any(not math.isfinite(r) for r in self.rates) or self.times[0] < 0:
            raise ValueError("curve contains invalid points")

    def t(self, d: date) -> float:
        return year_fraction(DayCount.ACT_365F, self.reference_date, d)

    def zero_rate(self, t: float | np.ndarray) -> np.ndarray:
        return np.interp(t, self.times, self.rates)

    def discount(self, t: float | np.ndarray, spread: float = 0.0) -> np.ndarray:
        t = np.asarray(t, dtype=float)
        return np.exp(-(self.zero_rate(t) + spread) * t)


def _curve_times(snap: CashflowSnapshot, curve: ZeroCurve) -> tuple[np.ndarray, float]:
    if snap.settlement < curve.reference_date:
        raise PricingError("settlement before curve reference date")
    tp = np.array([curve.t(d) for d in snap.payment_dates])
    return tp, curve.t(snap.settlement)


def dirty_price_from_curve(snap: CashflowSnapshot, curve: ZeroCurve, spread: float = 0.0) -> float:
    """PV at settlement: sum CF * DF(t_pay) / DF(t_settle), all shifted by ``spread``."""
    tp, ts = _curve_times(snap, curve)
    dfs = curve.discount(tp, spread) / curve.discount(ts, spread)
    return math.fsum((snap.amounts * dfs).tolist())


def z_spread(snap: CashflowSnapshot, curve: ZeroCurve, dirty: float) -> tuple[float, int]:
    """Constant continuous spread over the zero curve that reprices ``dirty``."""
    if not math.isfinite(dirty) or dirty <= 0:
        raise PricingError("dirty price must be positive and finite")
    tp, ts = _curve_times(snap, curve)
    tau = tp - ts
    base = snap.amounts * curve.discount(tp) / curve.discount(ts)

    def f(z: float) -> tuple[float, float]:
        pv = base * np.exp(-z * tau)
        return math.fsum(pv.tolist()), -math.fsum((pv * tau).tolist())

    return _solve_decreasing(f, dirty, -0.5, 0.5, 0.0)
