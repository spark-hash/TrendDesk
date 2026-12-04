"""Research invariants: publication timing, missing data and outcome alignment."""
import numpy as np
import pandas as pd

from scripts.research_difficulty_v2 import align_macro, composite, outcomes, scale_current, transforms, CODES


def test_outcomes_start_at_next_open_and_require_complete_horizon():
    idx=pd.bdate_range('2020-01-01',periods=25)
    prices=pd.DataFrame(dict(open=100.,high=105.,low=99.,close=101.),index=idx)
    prices.loc[idx[0],'low']=1  # Already happened, must not enter the future label.
    prices.loc[idx[20],'low']=80
    prices.loc[idx[21],'low']=50  # Outside the first20-session horizon.
    result=outcomes(prices)
    assert abs(result.loc[idx[0],'mae20']-20)<1e-9
    assert abs(result.loc[idx[0],'return20']-1)<1e-9
    assert result.loc[idx[0],'end20']==idx[20]
    assert result.mae20.iloc[-20:].isna().all()


def test_vintage_not_visible_same_day_and_missing_release_not_carried():
    idx=pd.bdate_range('2020-01-01',periods=15)
    events=pd.DataFrame([dict(code=c,vintage=d,score=s) for c in CODES
                         for d,s in [('2020-01-03',10.),('2020-01-10',np.nan)]])
    result=align_macro(events,idx)
    assert result.loc['2020-01-03'].isna().all()
    assert (result.loc['2020-01-06']==10).all()
    assert result.loc['2020-01-13'].isna().all()
    delayed=align_macro(events,idx,extra_delay=1)
    assert delayed.loc['2020-01-06'].isna().all()
    assert (delayed.loc['2020-01-07']==10).all()


def test_scaling_excludes_current_value_and_requires_warmup():
    idx=pd.date_range('2000-01-01',periods=61,freq='MS')
    values=pd.Series(np.arange(61,dtype=float),index=idx)
    assert np.isnan(scale_current(values.iloc[:60],'monthly'))
    assert scale_current(values,'monthly')==100.
    values.iloc[-1]=0
    assert scale_current(values,'monthly')==0.


def test_transforms_have_no_forward_dependence_and_claim_windows_do_not_overlap():
    values=pd.Series(np.linspace(100,150,90),index=pd.date_range('2000-01-01',periods=90,freq='MS'))
    for code in ('PCEPILFE','PAYEMS','UNRATE','DPCERA3M086SBEA'):
        short=transforms(code,values.iloc[:70])
        full=transforms(code,values)
        for a,b in zip(short,full):
            pd.testing.assert_series_equal(a,b.iloc[:70])
    claims=pd.Series([100.]*13+[200.]*4,index=pd.date_range('2000-01-01',periods=17,freq='7D'))
    assert transforms('ICSA',claims)[0].iloc[-1]==100.


def test_candidate_weights_and_missing_credit_do_not_silently_renormalize():
    idx=pd.bdate_range('2020-01-01',periods=2)
    market=pd.DataFrame({'market':20.,'vix_only':20.,'v1_monthly':20.},index=idx)
    macro=pd.DataFrame(80.,index=idx,columns=list(CODES))
    macro.loc[idx[1],'BAA10Y']=np.nan
    result=composite(market,macro)
    assert result.loc[idx[0],['w0','w20','w40']].tolist()==[20.,32.,44.]
    assert result.loc[idx[1],['w20','w40']].isna().all()
    assert result.loc[idx[1],'nocredit40']==44.
