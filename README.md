# Yubi Challenge — Problem 1: High-Precision Bond Pricing Engine

A deterministic, high-throughput pricing engine for fixed-rate bullet and zero-coupon bonds:
term-sheet validation → coupon schedule (stubs, end-of-month, business-day rolls, holiday calendars)
→ day-count accruals → price ⇄ yield → duration / convexity / DV01 / yield-elasticity → Z-spread over a zero curve.

## One-command run

```bash
make run
```

`make run` builds the Docker image (pinned base image and pinned dependencies) and runs the whole pipeline in about 45 s:

1. the full test suite (unit, edge-case and property-based invariant tests)
2. pricing of the sample evaluation data in `data/`, including deliberately malformed rows
3. a seeded **out-of-sample stress universe** (500 random term sheets × 20 quotes)
4. a latency and throughput benchmark

Without Docker:

```bash
pip install -r requirements-dev.txt
make local-run           # same pipeline
make local-test          # tests only
```

Without Docker or make:

```bash
docker build -t yubi-bond-engine:1.0.0 . && docker run --rm yubi-bond-engine:1.0.0
```

## CLI

```bash
python -m bondengine run --bonds data/bonds.csv --quotes data/quotes.csv \
    --holidays data/holidays.txt --curve data/curve.csv --curve-date 2026-12-07 --out out/results.csv
python -m bondengine generate --bonds 500 --quotes-per-bond 20 --seed 42   # new unseen universe
python -m bondengine bench --n 20000
```

(Set `PYTHONPATH=src` or `pip install -e .` first.)

### Inputs
| File | Columns |
|---|---|
| bonds.csv | `bond_id, issue_date, maturity_date, coupon_rate, frequency(0/1/2/4/12), day_count, face, business_day_convention, settlement_days, end_of_month` |
| quotes.csv | `quote_id, bond_id, trade_date, quote_type (CLEAN_PRICE / DIRTY_PRICE / YIELD), value` |
| curve.csv | `tenor_years, zero_rate` (continuous compounding, ACT/365F) |
| holidays.txt | one ISO date per line |

Supported day counts: `ACT/360`, `ACT/365F`, `30/360` (ISDA bond basis), `30E/360`, `ACT/ACT-ISDA` and `ACT/ACT-ICMA`.
Supported business-day conventions: `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING` and `PRECEDING`.

### Output (`out/results.csv`)
Each quote gets one row: `status` is OK or REJECTED, rejected rows carry an `error` reason, and priced rows include settlement date, clean, dirty, accrued, accrued days, YTM,
Macaulay/modified duration, convexity, DV01, yield elasticity, Z-spread and solver iterations.

## Execution flow

```
bonds.csv ──► Bond (frozen, validated) ──► schedule()  [cached]
                                             │ backward generation from maturity, stub + EOM + BDC
trade_date ─► settlement (T+n business days) ▼
                         snapshot(bond, settle) [cached] = cash-flow vector + exponents + accrued
                                             │
             quote ──────────────────────────┼─► YIELD        → price(y)
                                             ├─► CLEAN/DIRTY  → safeguarded Newton → y
                                             ├─► risk(y)      → MacD, ModD, convexity, DV01, elasticity
                                             └─► curve        → Z-spread (same solver)
```

## Layout
```
src/bondengine/
  daycount.py   day-count conventions (integer day math, one final division)
  calendar.py   holiday calendars, business-day conventions, month arithmetic
  bond.py       term sheet + validation, schedule generation (stubs, EOM)
  pricing.py    cash-flow snapshot, price⇄yield (scalar + vectorised), risk measures
  curve.py      zero curve, curve pricing, Z-spread
  engine.py     CSV ingestion, per-row fault isolation, results writer
  generate.py   seeded random universe for out-of-sample / stress runs
  bench.py      latency percentiles + throughput
tests/          56 tests: exact closed-form checks, ISDA day-count cases, Hypothesis property invariants
```
