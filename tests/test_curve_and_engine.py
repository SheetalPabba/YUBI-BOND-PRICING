import math
from datetime import date
from pathlib import Path

import pytest

from bondengine import Bond, Calendar, DayCount, ZeroCurve, dirty_price_from_curve, snapshot, z_spread
from bondengine.engine import load_bonds, load_curve, run, write_results
from bondengine.generate import generate

DATA = Path(__file__).resolve().parents[1] / "data"


def flat(r, ref=date(2026, 1, 1)):
    return ZeroCurve(ref, (0.5, 30.0), (r, r))


def test_flat_curve_zero_bond():
    b = Bond("Z", date(2025, 1, 1), date(2030, 1, 1), 0.0, 0, DayCount.ACT_365F)
    s = snapshot(b, date(2026, 1, 1))
    t = (date(2030, 1, 1) - date(2026, 1, 1)).days / 365
    assert dirty_price_from_curve(s, flat(0.05)) == pytest.approx(100 * math.exp(-0.05 * t), rel=1e-14)


@pytest.mark.parametrize("z", [-0.01, 0.0, 0.0125, 0.08])
def test_z_spread_round_trip(z):
    b = Bond("C", date(2024, 9, 30), date(2034, 9, 30), 0.0885, 1, DayCount.ACT_365F)
    s = snapshot(b, date(2026, 1, 7))
    c = ZeroCurve(date(2026, 1, 2), (0.25, 1, 5, 10, 30), (0.05, 0.055, 0.06, 0.065, 0.07))
    p = dirty_price_from_curve(s, c, z)
    z2, _ = z_spread(s, c, p)
    assert z2 == pytest.approx(z, abs=1e-10)


def test_curve_validation():
    with pytest.raises(ValueError):
        ZeroCurve(date(2026, 1, 1), (1.0, 0.5), (0.05, 0.05))
    with pytest.raises(ValueError):
        ZeroCurve(date(2026, 1, 1), (1.0,), (float("nan"),))


def test_sample_pipeline_statuses(tmp_path):
    cal = Calendar.from_file(DATA / "holidays.txt")
    bonds, errors = load_bonds(DATA / "bonds.csv", cal)
    assert set(bonds) == {"GSEC2034", "GSEC2054", "UST2035", "CORP2029", "STUB2031",
                          "NBFC2027Q", "EUR2033", "TBILL364"}
    assert len(errors) == 2  # BADTERMS, BADFREQ
    curve = load_curve(DATA / "curve.csv", date(2026, 12, 7))
    res = {(r.quote_id, r.status) for r in run(bonds, DATA / "quotes.csv", curve)}
    ok = {f"Q00{i}" for i in range(1, 10)}
    assert {q for q, st in res if st == "OK"} == ok
    assert {q for q, st in res if st == "REJECTED"} == {"Q010", "Q011", "Q012", "Q013", "Q014", "Q001"}


def test_rejections_carry_reasons():
    bonds, _ = load_bonds(DATA / "bonds.csv")
    by_id = {}
    for r in run(bonds, DATA / "quotes.csv"):
        by_id.setdefault(r.quote_id, []).append(r)
    assert "unknown bond_id" in by_id["Q010"][0].error
    assert "after maturity" in by_id["Q012"][0].error or "on/after maturity" in by_id["Q012"][0].error
    assert "duplicate" in by_id["Q001"][1].error


def test_missing_columns_fail_fast(tmp_path):
    p = tmp_path / "bonds.csv"
    p.write_text("bond_id,coupon_rate\nX,0.05\n")
    with pytest.raises(ValueError, match="missing columns"):
        load_bonds(p)


def test_output_is_reproducible(tmp_path):
    bonds, _ = load_bonds(DATA / "bonds.csv")
    write_results(run(bonds, DATA / "quotes.csv"), tmp_path / "a.csv")
    snapshot.cache_clear()
    write_results(run(bonds, DATA / "quotes.csv"), tmp_path / "b.csv")
    assert (tmp_path / "a.csv").read_bytes() == (tmp_path / "b.csv").read_bytes()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_out_of_sample_universe_never_crashes(tmp_path, seed):
    bp, qp = generate(tmp_path, n_bonds=60, quotes_per_bond=10, seed=seed)
    bonds, errors = load_bonds(bp)
    assert not errors
    results = run(bonds, qp)
    assert len(results) == 600
    for r in results:
        if r.status == "OK":
            assert r.dirty_price > 0 and math.isfinite(r.yield_to_maturity)
            assert abs(r.clean_price + r.accrued_interest - r.dirty_price) < 1e-9
        else:
            assert r.error
