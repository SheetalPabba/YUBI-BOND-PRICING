"""Yield <-> price conversion, accrued interest and price sensitivities.

Convention (ICMA / "street" compounding at the coupon frequency ``m``)::

    Dirty(y) = sum_k CF_k / (1 + y/m) ** (w + k)

``w`` is the fraction of the current coupon period still to run, measured in
the bond's own day count against the (notional) reference period. Zero-coupon
bonds compound annually over ``T = yearfrac(settle, maturity)``.

The cash-flow vector for a (bond, settlement) pair is built once and cached;
every pricing call after that is a dot product. Scalar paths use ``math.fsum``
(exactly-rounded summation) so results are bit-for-bit deterministic.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Callable

import numpy as np

from .bond import Bond
from .daycount import day_count_days, year_fraction

MAX_ITER = 100
YIELD_TOL = 1e-12  # absolute, in decimal yield (1e-8 bp)


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class CashflowSnapshot:
    bond: Bond
    settlement: date
    amounts: np.ndarray  # cash-flow amounts per unit of ``face``
    exponents: np.ndarray  # discounting exponents in compounding periods
    payment_dates: tuple[date, ...]
    accrued: float
    accrued_days: int
    compounding: int  # m

    @property
    def times_years(self) -> np.ndarray:
        return self.exponents / self.compounding


@lru_cache(maxsize=65536)
def snapshot(bond: Bond, settlement: date) -> CashflowSnapshot:
    if settlement < bond.issue_date:
        raise PricingError(f"{bond.bond_id}: settlement {settlement} before issue {bond.issue_date}")
    if settlement >= bond.maturity_date:
        raise PricingError(f"{bond.bond_id}: settlement {settlement} on/after maturity {bond.maturity_date}")

    if bond.is_zero_coupon:
        t = year_fraction(bond.day_count, settlement, bond.maturity_date)
        (p,) = bond.schedule()
        amounts = np.array([bond.face])
        exps = np.array([t])
        return _freeze(CashflowSnapshot(bond, settlement, amounts, exps, (p.payment_date,), 0.0, 0, 1))

    periods = bond.schedule()
    i0 = next(i for i, p in enumerate(periods) if p.accrual_end > settlement)
    cur = periods[i0]
    kw = dict(ref_start=cur.ref_start, ref_end=cur.ref_end, frequency=bond.frequency)
    full = year_fraction(bond.day_count, cur.ref_start, cur.ref_end, **kw)
    remaining = year_fraction(bond.day_count, settlement, cur.accrual_end, **kw)
    w = remaining / full
    accrued = bond.face * bond.coupon_rate * year_fraction(
        bond.day_count, cur.accrual_start, settlement, **kw
    )
    live = periods[i0:]
    amounts = np.array([bond.coupon_amount(p) for p in live])
    amounts[-1] += bond.face
    exps = w + np.arange(len(live), dtype=float)
    return _freeze(
        CashflowSnapshot(
            bond, settlement, amounts, exps, tuple(p.payment_date for p in live),
            accrued, day_count_days(bond.day_count, cur.accrual_start, settlement), bond.frequency,
        )
    )


def _freeze(s: CashflowSnapshot) -> CashflowSnapshot:
    s.amounts.setflags(write=False)
    s.exponents.setflags(write=False)
    return s


# --------------------------------------------------------------------------- yield -> price

def _base(snap: CashflowSnapshot, y: float) -> float:
    b = 1.0 + y / snap.compounding
    if not b > 0.0:
        raise PricingError(f"yield {y} is below -{snap.compounding} (undefined discounting)")
    return b


def dirty_price(snap: CashflowSnapshot, y: float) -> float:
    b = _base(snap, y)
    return math.fsum(a * b ** -e for a, e in zip(snap.amounts.tolist(), snap.exponents.tolist()))


def clean_price(snap: CashflowSnapshot, y: float) -> float:
    return dirty_price(snap, y) - snap.accrued


def dirty_prices(snap: CashflowSnapshot, yields: np.ndarray) -> np.ndarray:
    """Vectorised dirty prices for many yields on one bond."""
    b = 1.0 + np.asarray(yields, dtype=float) / snap.compounding
    if np.any(b <= 0):
        raise PricingError("yield below -compounding frequency")
    return (snap.amounts[None, :] * b[:, None] ** -snap.exponents[None, :]).sum(axis=1)


def _price_and_slope(snap: CashflowSnapshot, y: float) -> tuple[float, float]:
    b = _base(snap, y)
    m = snap.compounding
    pv = [a * b ** -e for a, e in zip(snap.amounts.tolist(), snap.exponents.tolist())]
    slope = -math.fsum(p * e for p, e in zip(pv, snap.exponents.tolist())) / (m * b)
    return math.fsum(pv), slope


# --------------------------------------------------------------------------- risk

@dataclass(frozen=True)
class Risk:
    macaulay_duration: float  # years
    modified_duration: float
    convexity: float
    dv01: float  # price change for 1bp, per bond face
    yield_elasticity: float  # (dP/P)/(dy/y): % price move per % yield move


def risk(snap: CashflowSnapshot, y: float) -> Risk:
    b = _base(snap, y)
    m = snap.compounding
    a = snap.amounts.tolist()
    e = snap.exponents.tolist()
    pv = [ai * b ** -ei for ai, ei in zip(a, e)]
    p = math.fsum(pv)
    mac = math.fsum(pi * ei for pi, ei in zip(pv, e)) / (m * p)
    mod = mac / b
    conv = math.fsum(pi * ei * (ei + 1) for pi, ei in zip(pv, e)) / (m * m * b * b * p)
    return Risk(mac, mod, conv, mod * p * 1e-4, -mod * y)


# --------------------------------------------------------------------------- solvers

def _solve_decreasing(
    f: Callable[[float], tuple[float, float]],
    target: float,
    lo: float,
    hi: float,
    guess: float,
    tol: float = YIELD_TOL,
    floor: float = -math.inf,
) -> tuple[float, int]:
    """Root of a strictly decreasing f(x) = target, Newton safeguarded by bisection.

    Monotonicity guarantees a unique root inside a valid bracket, so the
    method always converges (bisection fallback), usually in 3-5 Newton steps.
    The lower bracket walks towards ``floor`` (the domain edge) only as far as
    needed, so f is never evaluated where it would overflow.
    """
    for _ in range(80):
        flo, _ = f(lo)
        if flo >= target:
            break
        hi = lo  # f(lo) < target, so the root lies below lo
        lo = 0.5 * (lo + floor) if math.isfinite(floor) else lo * 2.0 - 1.0
    else:
        raise PricingError(f"target {target:.10g} above attainable maximum")
    for _ in range(60):
        fhi, _ = f(hi)
        if fhi <= target:
            break
        lo, hi = hi, hi * 2.0 + 1.0
    else:
        raise PricingError(f"target {target:.10g} too low to bracket")
    x = min(max(guess, lo), hi)
    for it in range(1, MAX_ITER + 1):
        fx, d = f(x)
        diff = fx - target
        if diff == 0.0:
            return x, it
        if diff > 0:
            lo = x
        else:
            hi = x
        step = diff / d if d != 0.0 else math.inf
        nx = x - step
        if not (lo < nx < hi) or not math.isfinite(nx):
            nx = 0.5 * (lo + hi)
        if abs(nx - x) <= tol or hi - lo <= tol:
            return nx, it
        x = nx
    raise PricingError("solver did not converge")  # pragma: no cover


def yield_from_dirty(snap: CashflowSnapshot, dirty: float, tol: float = YIELD_TOL) -> tuple[float, int]:
    if not math.isfinite(dirty) or dirty <= 0:
        raise PricingError(f"dirty price must be positive and finite, got {dirty}")
    m = snap.compounding
    guess = snap.bond.coupon_rate or 0.05
    return _solve_decreasing(lambda y: _price_and_slope(snap, y), dirty, -0.01, 1.0, guess, tol, floor=-float(m))


def yield_from_clean(snap: CashflowSnapshot, clean: float, tol: float = YIELD_TOL) -> tuple[float, int]:
    return yield_from_dirty(snap, clean + snap.accrued, tol)


def yields_from_dirty(snap: CashflowSnapshot, dirty: np.ndarray, tol: float = YIELD_TOL) -> np.ndarray:
    """Vectorised safeguarded Newton for many target prices on one bond."""
    target = np.asarray(dirty, dtype=float)
    if np.any(~np.isfinite(target)) or np.any(target <= 0):
        raise PricingError("dirty prices must be positive and finite")
    m = snap.compounding
    a, e = snap.amounts[None, :], snap.exponents[None, :]

    def f(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        b = (1.0 + y / m)[:, None]
        pv = a * b ** -e
        return pv.sum(axis=1), -(pv * e).sum(axis=1) / (m * b[:, 0])

    lo = np.full_like(target, -0.01)
    hi = np.full_like(target, 1.0)
    for _ in range(80):  # walk lower bracket towards -m only where needed
        need = f(lo)[0] < target
        if not need.any():
            break
        hi = np.where(need, lo, hi)
        lo = np.where(need, 0.5 * (lo - m), lo)
    else:
        raise PricingError("a target price is above the attainable maximum")
    for _ in range(60):
        need = f(hi)[0] > target
        if not need.any():
            break
        lo = np.where(need, hi, lo)
        hi = np.where(need, hi * 2.0 + 1.0, hi)
    x = np.clip(np.full_like(target, snap.bond.coupon_rate or 0.05), lo, hi)
    done = np.zeros(target.shape, dtype=bool)
    for _ in range(MAX_ITER):
        fx, d = f(x)
        diff = fx - target
        lo = np.where(~done & (diff > 0), x, lo)
        hi = np.where(~done & (diff < 0), x, hi)
        with np.errstate(divide="ignore", invalid="ignore"):
            nx = x - diff / d
        bad = ~np.isfinite(nx) | (nx <= lo) | (nx >= hi)
        nx = np.where(bad, 0.5 * (lo + hi), nx)
        nx = np.where(done | (diff == 0.0), x, nx)  # converged lanes are frozen
        done |= (np.abs(nx - x) <= tol) | (hi - lo <= tol) | (diff == 0.0)
        x = nx
        if done.all():
            return x
    raise PricingError("vectorised solver did not converge")  # pragma: no cover
