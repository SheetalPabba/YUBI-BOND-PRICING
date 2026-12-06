from datetime import date, timedelta

from hypothesis import strategies as st

from bondengine import Bond, BusinessDayConvention, DayCount


@st.composite
def bonds_and_settlements(draw):
    freq = draw(st.sampled_from([0, 1, 2, 4, 12]))
    dcs = list(DayCount) if freq else [d for d in DayCount if d is not DayCount.ACT_ACT_ICMA]
    issue = date(2010, 1, 1) + timedelta(days=draw(st.integers(0, 365 * 15)))
    maturity = issue + timedelta(days=draw(st.integers(40, 365 * 40)))
    bond = Bond(
        bond_id="H",
        issue_date=issue,
        maturity_date=maturity,
        coupon_rate=0.0 if freq == 0 else draw(st.floats(0.0, 0.2)),
        frequency=freq,
        day_count=draw(st.sampled_from(dcs)),
        business_day_convention=draw(st.sampled_from(list(BusinessDayConvention))),
        end_of_month=draw(st.booleans()),
    )
    settle = issue + timedelta(days=draw(st.integers(0, (maturity - issue).days - 1)))
    return bond, settle
