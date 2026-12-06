"""Micro/macro benchmarks: latency percentiles and batch throughput."""
from __future__ import annotations

import platform
import random
import time
from datetime import date

import numpy as np

from .bond import Bond
from .daycount import DayCount
from .pricing import dirty_price, dirty_prices, snapshot, yield_from_dirty, yields_from_dirty


def _pct(samples_ns: list[int]) -> str:
    a = np.array(samples_ns) / 1e3
    return f"p50={np.percentile(a, 50):.2f}us p99={np.percentile(a, 99):.2f}us max={a.max():.2f}us"


def run_bench(n: int = 20000, seed: int = 11) -> str:
    rng = random.Random(seed)
    bond = Bond("BENCH30Y", date(2024, 3, 15), date(2054, 3, 15), 0.0725, 2, DayCount.ACT_ACT_ICMA)
    settle = date(2026, 7, 21)
    snap = snapshot(bond, settle)
    lines = [f"env: python {platform.python_version()} numpy {np.__version__} {platform.machine()} {platform.system()}",
             f"bond: 30y 7.25% semi-annual ACT/ACT-ICMA, {len(snap.amounts)} remaining cash flows, n={n}"]

    t0 = time.perf_counter_ns()
    snapshot.cache_clear()
    for _ in range(200):
        snapshot.cache_clear()
        snapshot(bond, settle)
    lines.append(f"schedule+cashflow build (cold): {(time.perf_counter_ns() - t0) / 200 / 1e3:.1f}us per bond")
    snap = snapshot(bond, settle)

    ys = [rng.uniform(0.0, 0.15) for _ in range(n)]
    lat = []
    for y in ys:
        t = time.perf_counter_ns()
        dirty_price(snap, y)
        lat.append(time.perf_counter_ns() - t)
    lines.append(f"scalar price(yield):  {_pct(lat)}")

    ps = [dirty_price(snap, y) for y in ys]
    lat, its = [], []
    for p in ps:
        t = time.perf_counter_ns()
        _, k = yield_from_dirty(snap, p)
        lat.append(time.perf_counter_ns() - t)
        its.append(k)
    lines.append(f"scalar yield(price):  {_pct(lat)}  iterations mean={np.mean(its):.2f} max={max(its)}")

    yv = np.array(ys)
    t = time.perf_counter_ns()
    pv = dirty_prices(snap, yv)
    dt = (time.perf_counter_ns() - t) / 1e9
    lines.append(f"vector price(yield):  {n / dt:,.0f} prices/s")
    t = time.perf_counter_ns()
    yb = yields_from_dirty(snap, pv)
    dt = (time.perf_counter_ns() - t) / 1e9
    lines.append(f"vector yield(price):  {n / dt:,.0f} solves/s, max |y_round_trip - y| = {np.max(np.abs(yb - yv)):.2e}")
    return "\n".join(lines)
