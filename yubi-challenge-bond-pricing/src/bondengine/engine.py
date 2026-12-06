"""Market-data ingestion and the end-to-end quote -> analytics pipeline.

Each quote row is processed in isolation: a bad row is rejected with a reason
and never stops the batch (fail-soft per row, fail-hard on a bad file schema).
"""
from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass
from datetime import date
from enum import Enum
from pathlib import Path

from .bond import Bond
from .calendar import BusinessDayConvention, Calendar
from .curve import ZeroCurve, dirty_price_from_curve, z_spread
from .daycount import DayCount
from .pricing import (
    PricingError,
    clean_price,
    dirty_price,
    risk,
    snapshot,
    yield_from_clean,
    yield_from_dirty,
)

YIELD_BOUNDS = (-0.5, 5.0)  # sanity bounds for quoted yields (decimal)

BOND_COLUMNS = ["bond_id", "issue_date", "maturity_date", "coupon_rate", "frequency", "day_count"]
QUOTE_COLUMNS = ["quote_id", "bond_id", "trade_date", "quote_type", "value"]


class QuoteType(str, Enum):
    CLEAN_PRICE = "CLEAN_PRICE"
    DIRTY_PRICE = "DIRTY_PRICE"
    YIELD = "YIELD"


@dataclass
class Result:
    quote_id: str
    bond_id: str
    status: str  # OK | REJECTED
    error: str = ""
    settlement_date: str = ""
    clean_price: float | None = None
    dirty_price: float | None = None
    accrued_interest: float | None = None
    accrued_days: int | None = None
    yield_to_maturity: float | None = None
    macaulay_duration: float | None = None
    modified_duration: float | None = None
    convexity: float | None = None
    dv01: float | None = None
    yield_elasticity: float | None = None
    z_spread: float | None = None
    solver_iterations: int | None = None


def _require_columns(path: Path, header: list[str] | None, needed: list[str]) -> None:
    missing = [c for c in needed if c not in (header or [])]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")


def load_bonds(path: str | Path, calendar: Calendar | None = None) -> tuple[dict[str, Bond], list[str]]:
    """Returns (bonds by id, list of rejection messages)."""
    path = Path(path)
    cal = calendar or Calendar()
    bonds: dict[str, Bond] = {}
    errors: list[str] = []
    with path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        _require_columns(path, reader.fieldnames, BOND_COLUMNS)
        for n, row in enumerate(reader, start=2):
            try:
                bond = Bond(
                    bond_id=row["bond_id"].strip(),
                    issue_date=date.fromisoformat(row["issue_date"].strip()),
                    maturity_date=date.fromisoformat(row["maturity_date"].strip()),
                    coupon_rate=float(row["coupon_rate"]),
                    frequency=int(row["frequency"]),
                    day_count=DayCount.parse(row["day_count"]),
                    face=float(row.get("face") or 100.0),
                    business_day_convention=BusinessDayConvention.parse(
                        row.get("business_day_convention") or "FOLLOWING"
                    ),
                    settlement_days=int(row.get("settlement_days") or 1),
                    end_of_month=(row.get("end_of_month") or "true").strip().lower() in ("1", "true", "y", "yes"),
                    calendar=cal,
                )
                if bond.bond_id in bonds:
                    raise ValueError(f"duplicate bond_id {bond.bond_id!r}")
                bonds[bond.bond_id] = bond
            except (ValueError, KeyError, TypeError) as exc:
                errors.append(f"{path.name}:{n}: {exc}")
    return bonds, errors


def load_curve(path: str | Path, reference_date: date) -> ZeroCurve:
    path = Path(path)
    with path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        _require_columns(path, reader.fieldnames, ["tenor_years", "zero_rate"])
        pts = sorted((float(r["tenor_years"]), float(r["zero_rate"])) for r in reader)
    return ZeroCurve(reference_date, tuple(p[0] for p in pts), tuple(p[1] for p in pts))


def price_quote(
    bond: Bond, trade_date: date, quote_type: QuoteType, value: float, curve: ZeroCurve | None = None
) -> dict:
    if not math.isfinite(value):
        raise PricingError("quote value is not finite")
    settle = bond.settlement_date(trade_date)
    snap = snapshot(bond, settle)
    iters = 0
    if quote_type is QuoteType.YIELD:
        if not YIELD_BOUNDS[0] <= value <= YIELD_BOUNDS[1]:
            raise PricingError(f"yield {value} outside sanity bounds {YIELD_BOUNDS}")
        y = value
    elif quote_type is QuoteType.CLEAN_PRICE:
        if value <= 0:
            raise PricingError("clean price must be positive")
        y, iters = yield_from_clean(snap, value)
    else:
        if value <= 0:
            raise PricingError("dirty price must be positive")
        y, iters = yield_from_dirty(snap, value)
    dirty = dirty_price(snap, y)
    r = risk(snap, y)
    out = dict(
        settlement_date=settle.isoformat(),
        clean_price=clean_price(snap, y),
        dirty_price=dirty,
        accrued_interest=snap.accrued,
        accrued_days=snap.accrued_days,
        yield_to_maturity=y,
        solver_iterations=iters,
        **asdict(r),
    )
    if curve is not None:
        out["z_spread"], _ = z_spread(snap, curve, dirty)
        if abs(dirty_price_from_curve(snap, curve, out["z_spread"]) - dirty) > 1e-8 * bond.face:
            raise PricingError("z-spread failed to reprice the bond")  # invariant guard
    return out


def run(
    bonds: dict[str, Bond], quotes_path: str | Path, curve: ZeroCurve | None = None
) -> list[Result]:
    quotes_path = Path(quotes_path)
    results: list[Result] = []
    seen: set[str] = set()
    with quotes_path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        _require_columns(quotes_path, reader.fieldnames, QUOTE_COLUMNS)
        for row in reader:
            qid = (row.get("quote_id") or "").strip()
            bid = (row.get("bond_id") or "").strip()
            res = Result(quote_id=qid, bond_id=bid, status="REJECTED")
            try:
                if not qid or qid in seen:
                    raise PricingError(f"missing or duplicate quote_id {qid!r}")
                seen.add(qid)
                if bid not in bonds:
                    raise PricingError(f"unknown bond_id {bid!r}")
                qt = QuoteType(row["quote_type"].strip().upper())
                out = price_quote(bonds[bid], date.fromisoformat(row["trade_date"].strip()),
                                  qt, float(row["value"]), curve)
                for k, v in out.items():
                    setattr(res, k, v)
                res.status = "OK"
            except (PricingError, ValueError, KeyError) as exc:
                res.error = str(exc)
            results.append(res)
    return results


def write_results(results: list[Result], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(Result.__dataclass_fields__)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in results:
            row = asdict(r)
            for k, v in row.items():
                if isinstance(v, float):
                    row[k] = f"{v:.10f}"
                elif v is None:
                    row[k] = ""
            w.writerow(row)
