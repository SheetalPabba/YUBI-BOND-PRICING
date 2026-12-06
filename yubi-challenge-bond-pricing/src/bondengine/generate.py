"""Seeded random term-sheet / quote generator for out-of-sample and stress runs."""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

DAY_COUNTS = ["ACT/ACT-ICMA", "30/360", "30E/360", "ACT/365F", "ACT/360", "ACT/ACT-ISDA"]
BDCS = ["FOLLOWING", "MODIFIED_FOLLOWING", "PRECEDING", "UNADJUSTED"]


def generate(out_dir: str | Path, n_bonds: int, quotes_per_bond: int, seed: int) -> tuple[Path, Path]:
    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bonds_path, quotes_path = out / "bonds.csv", out / "quotes.csv"
    bonds = []
    for i in range(n_bonds):
        issue = date(2015, 1, 1) + timedelta(days=rng.randrange(0, 365 * 9))
        freq = rng.choice([0, 1, 2, 2, 2, 4, 12])
        mat = issue + timedelta(days=rng.randrange(180, 365 * 30))
        dc = rng.choice(DAY_COUNTS if freq else [d for d in DAY_COUNTS if d != "ACT/ACT-ICMA"])
        coupon = 0.0 if freq == 0 else round(rng.uniform(0.0, 0.14), 4)
        bonds.append(dict(
            bond_id=f"GEN{i:05d}", issue_date=issue.isoformat(), maturity_date=mat.isoformat(),
            coupon_rate=coupon, frequency=freq, day_count=dc, face=100,
            business_day_convention=rng.choice(BDCS), settlement_days=rng.choice([0, 1, 2]),
            end_of_month=rng.choice(["true", "false"]),
        ))
    with bonds_path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(bonds[0]))
        w.writeheader()
        w.writerows(bonds)
    with quotes_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["quote_id", "bond_id", "trade_date", "quote_type", "value"])
        q = 0
        for b in bonds:
            issue, mat = date.fromisoformat(b["issue_date"]), date.fromisoformat(b["maturity_date"])
            for _ in range(quotes_per_bond):
                td = issue + timedelta(days=rng.randrange(0, max(1, (mat - issue).days - 10)))
                kind = rng.choice(["YIELD", "CLEAN_PRICE", "DIRTY_PRICE"])
                val = round(rng.uniform(-0.005, 0.18), 6) if kind == "YIELD" else round(rng.uniform(40, 140), 4)
                w.writerow([f"Q{q:07d}", b["bond_id"], td.isoformat(), kind, val])
                q += 1
    return bonds_path, quotes_path
