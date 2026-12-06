"""CLI: ``python -m bondengine {run,generate,bench}``."""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

from .calendar import Calendar
from .engine import load_bonds, load_curve, run, write_results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bondengine", description="High-precision bond pricing engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="price a quote file")
    r.add_argument("--bonds", required=True)
    r.add_argument("--quotes", required=True)
    r.add_argument("--holidays", help="file with one ISO date per line")
    r.add_argument("--curve", help="CSV tenor_years,zero_rate (continuous, ACT/365F)")
    r.add_argument("--curve-date", help="curve reference date (ISO)")
    r.add_argument("--out", default="out/results.csv")
    r.add_argument("--summary-only", action="store_true", help="print counts only")

    g = sub.add_parser("generate", help="write a seeded random universe")
    g.add_argument("--out-dir", default="out/generated")
    g.add_argument("--bonds", type=int, default=500)
    g.add_argument("--quotes-per-bond", type=int, default=20)
    g.add_argument("--seed", type=int, default=7)

    b = sub.add_parser("bench", help="latency / throughput benchmark")
    b.add_argument("--n", type=int, default=20000)

    a = ap.parse_args(argv)
    if a.cmd == "generate":
        from .generate import generate
        bp, qp = generate(a.out_dir, a.bonds, a.quotes_per_bond, a.seed)
        print(f"wrote {bp} and {qp}")
        return 0
    if a.cmd == "bench":
        from .bench import run_bench
        print(run_bench(a.n))
        return 0

    cal = Calendar.from_file(a.holidays) if a.holidays else Calendar()
    t0 = time.perf_counter()
    bonds, bond_errors = load_bonds(a.bonds, cal)
    curve = None
    if a.curve:
        if not a.curve_date:
            ap.error("--curve requires --curve-date")
        curve = load_curve(a.curve, date.fromisoformat(a.curve_date))
    results = run(bonds, a.quotes, curve)
    write_results(results, a.out)
    dt = time.perf_counter() - t0

    status = Counter(r.status for r in results)
    print(f"bonds loaded: {len(bonds)}  rejected term sheets: {len(bond_errors)}")
    for e in bond_errors:
        print(f"  term-sheet rejected -> {e}")
    print(f"quotes: {len(results)}  OK: {status['OK']}  REJECTED: {status['REJECTED']}  "
          f"({dt * 1e3:.1f} ms total, {len(results) / dt:,.0f} quotes/s)")
    if a.summary_only:
        print(f"results written to {Path(a.out)}")
        return 0
    shown = 0
    for res in results:
        if res.status == "OK" and shown < 8:
            print(f"  {res.quote_id:>8} {res.bond_id:<10} settle={res.settlement_date} clean={res.clean_price:10.6f} "
                  f"AI={res.accrued_interest:8.6f} ytm={res.yield_to_maturity * 100:8.5f}% "
                  f"modD={res.modified_duration:7.4f} DV01={res.dv01:.5f}"
                  + (f" Z={res.z_spread * 1e4:7.2f}bp" if res.z_spread is not None else ""))
            shown += 1
    for res in results:
        if res.status == "REJECTED":
            print(f"  {res.quote_id:>8} REJECTED -> {res.error}")
    print(f"results written to {Path(a.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
