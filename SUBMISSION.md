**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** [Full Name]
**Institution & Roll Identifier:** [College Name | Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [SHA]

## 1. Problem Definition
Turn term sheets and market quotes (clean price, dirty price or yield) into exact settlement-date analytics, deterministically and at high throughput. The analytics are accrued interest, clean and dirty price, yield, and price sensitivity: duration, convexity, DV01 and yield elasticity (our reading of "price elasticity"). The hard part is the conventions: day counts, stubs, month-end rolls and holidays, where one wrong day is a P&L error.

## 2. Solution Approach
1. Term sheets are validated into immutable `Bond` objects; invalid sheets are rejected with a reason.
2. Each quote gets a T+n business-day settlement date on a holiday calendar.
3. A cached cash-flow snapshot is built per (bond, settlement) pair.
4. A price is solved to a yield, or a yield is priced; risk and Z-spread follow.
5. Bad rows (unknown bond, NaN, negative price, past maturity, duplicate ID) are rejected one at a time and never abort the batch.

**Trade-off:** float64 with `math.fsum` instead of `Decimal`. Pricing involves fractional powers, so Decimal adds no real precision and costs about 50× in speed. Day counts use integer arithmetic with one final division. The yield tolerance is 1e-12.

## 3. User Interface
A CLI (`run`, `generate`, `bench`) with CSV in and CSV out, which pipes easily into risk systems.

## 4. System Architecture & Technical Approach
- **Pricing:** Dirty(y) = Σ CFₖ/(1+y/m)^(w+k), where w is the remaining fraction of the current period in the bond's own day count. Zero-coupon bonds compound annually.
- **Schedule:** dates are generated backward as `maturity − k·months` from the anchor, never cumulatively, so 31st-of-month dates don't drift. A short front stub uses the notional regular period as its ACT/ACT-ICMA reference. Accrual dates are unadjusted; payment dates follow the business-day convention.
- **Solver:** Newton safeguarded by bisection. Price is strictly decreasing in yield, so the root is unique and convergence is guaranteed (mean 5.85 iterations). The lower bracket walks toward −m adaptively, so the price is never evaluated where it would overflow.
- **Performance:** `lru_cache` on schedules and snapshots turns repeat pricing into a dot product. NumPy-vectorised price and Newton paths handle batch and scenario work.

## 5. Invariants & Edge Conditions
The suite has 56 tests, including Hypothesis property tests over random term sheets. It checks that:
- the yield→price→yield round trip holds to |Δy| < 1e-9
- clean + accrued = dirty
- 0 ≤ accrued ≤ the current coupon, and accrued is 0 on a coupon date
- price is strictly decreasing and convex in yield
- analytic duration and convexity match finite differences
- the scalar and vectorised paths agree
- schedule periods are contiguous, and only the front period can be a stub
- every full ICMA period is exactly 1/f
- output is bit-for-bit reproducible

Exact-value checks: a par bond at 100, the annuity closed form, mid-period ICMA accrual, the zero-coupon closed form, and ISDA 30/360 and ACT/ACT reference cases.

Adversarial cases: prices of 0.5 and 1500, negative yields, settlement on or after maturity, NaN or infinite quotes, Modified Following rolls at month end, holiday settlement, and malformed CSVs.

## 6. Empirical Benchmarks
Environment: Docker `python:3.12.7-slim`, NumPy 2.1.3, Apple Silicon, single thread. The benchmark bond is a 30-year 7.25% semi-annual ACT/ACT-ICMA bond with 56 cash flows.

| Operation | Result |
|---|---|
| Snapshot build (cold) | ~25 µs |
| Price from yield | p50 3.8 µs, p99 4.8 µs |
| Yield from price | p50 49 µs, p99 58 µs, ≤7 iterations |
| Vectorised pricing | ~2.3 M/s |
| Vectorised yield solve | ~270 k/s, round-trip error 4.7e-16 |
| CSV pipeline | ~18 k quotes/s (10,000 random quotes, 0 failures) |

## 7. Trade-Off Analysis & Scalability Limits
- Caching trades a few KB per snapshot for about a 6× speed-up on repeat quotes.
- Python with NumPy favours auditability over raw speed.
- 30/360 follows the ISDA bond basis, not the SIA February rules.
- The final period uses compound yield, not simple money-market yield.

**At 10× scale:**
- The bottleneck is the per-row Python loop.
- Remediation: group quotes by (bond, settlement) into the vectorised solver, which is already about 13× faster.
- Shard bonds across processes. Snapshots are immutable, so no locks are needed.
- Move I/O to Arrow or Parquet, and port `pricing.py` to Rust or Numba if needed.

## 8. AI Assistance Audit Log
Tool used: an AI coding assistant (Claude) helped generate the code and tests. Every formula was verified against independent closed forms.

- **Overflow bug:** the AI-written solver started its lower bracket at −0.99·m. Hypothesis found a 12-year monthly bond where (0.01)^−154 overflowed. Fix: an adaptive bracket that approaches −m only until price ≥ target. It is now covered by the property test.
- **Wrong test constant:** an AI-supplied "textbook" price (92.5612528) was wrong. The engine matched the independent annuity formula (92.5612626), so the test was corrected.
- **Pipeline crash:** an AI-written `| head` in the run script caused a BrokenPipe crash. It was replaced with a `--summary-only` flag.
