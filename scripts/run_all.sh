#!/bin/sh
set -e
echo "== 1/4 test suite (unit, edge-case, invariant/property) =="
python -m pytest -q
echo
echo "== 2/4 sample evaluation data =="
python -m bondengine run --bonds data/bonds.csv --quotes data/quotes.csv \
  --holidays data/holidays.txt --curve data/curve.csv --curve-date 2026-12-07 \
  --out out/results.csv
echo
echo "== 3/4 out-of-sample stress universe (seeded random term sheets) =="
python -m bondengine generate --out-dir out/generated --bonds 500 --quotes-per-bond 20 --seed "${SEED:-7}"
python -m bondengine run --bonds out/generated/bonds.csv --quotes out/generated/quotes.csv \
  --out out/generated/results.csv --summary-only
echo
echo "== 4/4 benchmark =="
python -m bondengine bench --n 20000
