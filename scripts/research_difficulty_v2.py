"""Offline, versioned research only. Never imports or writes the live market model."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import gzip
import hashlib
from html import escape
import io
import json
from pathlib import Path
import time

import httpx
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/difficulty-v2-20261205'
SOURCE = OUT / 'market-source'
CODES = {
    'PCEPILFE': ('inflation', 6, 'monthly'),
    'CPILFESL': ('inflation', 4, 'monthly'),
    'CES0500000003': ('inflation', 2, 'monthly'),
    'PAYEMS': ('employment', 5, 'monthly'),
    'UNRATE': ('employment', 4, 'monthly'),
    'ICSA': ('employment', 3, 'weekly'),
    'DPCERA3M086SBEA': ('demand', 4, 'monthly'),
    'INDPRO': ('demand', 2, 'monthly'),
    'BAA10Y': ('finance', 6, 'daily'),
    'DFII10': ('finance', 4, 'daily'),
}
SPEC = {
    'id': 'difficulty-v2-research-20261205-01',
    'production_changes': False,
    'weights': [0, .2, .4],
    'market_weights': [.4, .35, .25],
    'macro_components': CODES,
    'credit_substitution': 'BAA10Y replaces unavailable BAMLH0A0HYM2; this is NOT the exact proposed v2.',
    'credit_ablation': 'Remove credit 6/40 and explicitly normalize remaining 34 weights; separate model.',
    'vintages': 'Fridays 2015-01-02 through 2026-11-27. Available first trading session strictly after vintage date.',
    'normalization': 'Past 10y, minimum 5y feature observations: monthly60/weekly260/daily1260. q20->0 q90->100; exclude current observation; at-vintage history only.',
    'historical_normalization': 'Each vintage uses its own then-known revised historical values, not current final data. Frozen earlier scored vintages never overwritten.',
    'signal_timing': 'Score after close; buy hypothetical next session open. Weekly macro snapshots are delayed information, not announcement-time signals.',
    'primary': 'Spearman(score, maximum adverse excursion from entry to lowest intraday low over next20 sessions), positive risk magnitude.',
    'secondary': ['AUC for MAE20>=5%', 'return20', 'MAE5', 'MAE60', 'high score rebound return20>=5%'],
    'out_of_sample_start': '2018-01-01',
    'threshold_calibration': '2015-2017 initial; annually refreshed trailing5y past scores; q20/q80 fixed for following year.',
    'bootstrap': 'Paired moving blocks of60 trading observations,2000 draws; rerank Spearman in each draw; sensitivity20/120 blocks.',
    'selection': 'Only 0/20/40; optional yearly selection on previous5y matured20d labels; purge outcomes crossing cutoff.',
    'missing': 'Complete common dates for comparisons, no silent imputation. Report excluded days.',
    'costs': 'Diagnostic entry/exit outcomes, not a self-financing strategy or trading recommendation. Returns before costs.',
    'history_warning': 'Retrospective time-ordered research; historical crises have been seen before. Not genuinely blind prospective validation.',
    'seed': 20261205,
}


def read_gz(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def freeze():
    OUT.mkdir(exist_ok=True)
    target = OUT / 'protocol.json'
    if target.exists():
        assert json.loads(target.read_text(encoding='utf8')) == json.loads(json.dumps(SPEC)), 'Protocol changed after freeze'
    else:
        write_json(target, SPEC)
    return hashlib.sha256(target.read_bytes()).hexdigest()


def vintage_dates():
    return pd.date_range('2015-01-02', '2026-11-27', freq='W-FRI').strftime('%Y-%m-%d').tolist()


def collect():
    print('Frozen protocol', freeze(), flush=True)
    cache = OUT / 'raw'
    cache.mkdir(exist_ok=True)
    dates = vintage_dates()
    jobs = [(code, dates[i:i+12]) for code in CODES for i in range(0, len(dates), 12)]

    def fetch(job):
        code, ds = job
        path = cache / f'{code}_{ds[0]}_{ds[-1]}.csv.gz'
        if path.exists():
            return code, 'cached'
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            response = client.get('https://alfred.stlouisfed.org/graph/alfredgraph.csv', params={
                'id': ','.join([code]*len(ds)), 'vintage_date': ','.join(ds),
            })
        if response.status_code in (403, 429):
            raise RuntimeError(f'ALFRED access/rate limit {response.status_code}; collection stopped')
        response.raise_for_status()
        header = response.text.splitlines()[0].lstrip('\ufeff')
        expected = [code+'_'+d.replace('-', '') for d in ds]
        if not all(col in header.split(',') for col in expected):
            raise ValueError(f'Unexpected columns for {code} {ds[0]}')
        path.write_bytes(gzip.compress(response.content))
        time.sleep(.15)
        return code, 'downloaded'

    counts = {'cached': 0, 'downloaded': 0}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fetch, job) for job in jobs]
        try:
            for i, future in enumerate(as_completed(futures), 1):
                code, status = future.result()
                counts[status] += 1
                if i % 20 == 0 or i == len(jobs):
                    print(f'{i}/{len(jobs)} {code} {counts}', flush=True)
        except Exception:
            for future in futures:
                future.cancel()
            raise


def transforms(code, series):
    """All series are a single genuine historical vintage, at native frequency."""
    if code in ('PCEPILFE', 'CPILFESL', 'CES0500000003'):
        growth = ((series / series.shift(3))**4-1)*100
        return [growth, growth-growth.shift(3)]
    if code in ('PAYEMS', 'DPCERA3M086SBEA', 'INDPRO'):
        growth = (series/series.shift(3)-1)*100
        return [-growth, -(growth-growth.shift(3))]
    if code == 'UNRATE':
        average = series.rolling(3).mean()
        return [(average-average.shift().rolling(12).min()).clip(lower=0)]
    if code == 'ICSA':
        # Non-overlapping windows: most recent4 weeks versus preceding13 weeks.
        return [(series.rolling(4).mean()/series.shift(4).rolling(13).mean()-1)*100]
    return [series, series-series.shift(20)]


def native_series(code, series):
    series = series.sort_index()
    freq = CODES[code][2]
    if freq == 'monthly':
        return series.reindex(pd.date_range(series.index[0], series.index[-1], freq='MS'))
    if freq == 'weekly':
        return series.reindex(pd.date_range(series.index[0], series.index[-1], freq='7D'))
    # Missing holiday prints are not made into zero values or fake observations.
    return series.dropna()


def scale_current(feature, freq):
    if pd.isna(feature.iloc[-1]):
        return np.nan
    history = feature.loc[feature.index >= feature.index[-1]-pd.DateOffset(years=10)].iloc[:-1].dropna()
    minimum = {'monthly': 60, 'weekly': 260, 'daily': 1260}[freq]
    if len(history) < minimum:
        return np.nan
    low, high = history.quantile([.2, .9])
    if high <= low:
        return 0. if feature.iloc[-1] <= low else 100.
    return float(np.clip((feature.iloc[-1]-low)/(high-low), 0, 1)*100)


def macro_events():
    rows, audit = [], {}
    for code, (group, weight, freq) in CODES.items():
        observations = []
        for path in sorted((OUT/'raw').glob(code+'_*.csv.gz')):
            frame = pd.read_csv(io.BytesIO(gzip.decompress(path.read_bytes())), index_col=0, parse_dates=True)
            for column in frame:
                vintage = pd.Timestamp(column.rsplit('_', 1)[1])
                raw = pd.to_numeric(frame[column], errors='coerce').dropna()
                raw = raw.loc[raw.index <= vintage]
                if raw.empty:
                    continue
                series = native_series(code, raw)
                features = transforms(code, series)
                components = [scale_current(f, freq) for f in features]
                observed = series.index[-1]
                observation_end = observed + pd.offsets.MonthEnd(0) if freq == 'monthly' else observed
                age = (vintage-observation_end).days
                maximum = {'monthly': 75, 'weekly': 21, 'daily': 10}[freq]
                score = float(np.mean(components)) if np.isfinite(components).all() and age <= maximum else np.nan
                rows.append(dict(code=code, vintage=str(vintage.date()), observed=str(observed.date()),
                                 value=float(series.iloc[-1]), score=score, group=group, weight=weight,
                                 features=[None if pd.isna(f.iloc[-1]) else float(f.iloc[-1]) for f in features]))
                observations.append((vintage, score))
        valid = [d for d, s in observations if np.isfinite(s)]
        audit[code] = dict(vintages=len(observations), scored=len(valid),
                           first=str(min(valid).date()) if valid else None, last=str(max(valid).date()) if valid else None)
        print('Features', code, audit[code], flush=True)
    events = pd.DataFrame(rows).sort_values(['code', 'vintage']).drop_duplicates(['code', 'vintage'], keep='last')
    events.to_json(OUT/'macro-events.json', orient='records', force_ascii=False, indent=2)
    write_json(OUT/'macro-coverage.json', audit)
    return events, audit


def market_inputs():
    archive = read_gz(SOURCE/'archive.gz')
    prices = pd.DataFrame.from_dict(archive['etfs']['SPY'], orient='index', columns=['open', 'high', 'low', 'close', 'volume'])
    prices.index = pd.to_datetime(prices.index)
    prices = prices.sort_index()
    assert prices.index.is_unique and (prices[['open', 'high', 'low', 'close']] > 0).all().all()
    assert (prices.low <= prices[['open', 'close']].min(axis=1)+1e-9).all()
    assert (prices.high >= prices[['open', 'close']].max(axis=1)-1e-9).all()
    breadth = pd.DataFrame.from_dict(archive['breadth'], orient='index')
    breadth.index = pd.to_datetime(breadth.index)
    breadth = breadth.reindex(prices.index)
    below = (100-breadth.a50).where(breadth.n50/breadth.members >= .9).ffill(limit=1)
    volatility = pd.Series(read_gz(SOURCE/'vol.gz')['VIX'], dtype=float)
    volatility.index = pd.to_datetime(volatility.index)
    volatility = volatility.reindex(prices.index)
    def drawdown(a):
        return float(np.max(1-a[1:]/np.maximum.accumulate(a)[1:])*100)
    features = pd.DataFrame({
        'drawdown': prices.close.rolling(21).apply(drawdown, raw=True),
        'breadth': below.rolling(20, min_periods=18).mean(),
        'vix': volatility.rolling(20, min_periods=18).mean(),
    })
    scored = pd.DataFrame(index=prices.index)
    for code in features:
        value = features[code]
        prior = value.shift().rolling(2520, min_periods=1260)
        low, high = prior.quantile(.2), prior.quantile(.9)
        scored[code] = ((value-low)/(high-low)).clip(0, 1)*100
    scored['market'] = scored.mul([.4, .35, .25]).sum(axis=1, min_count=3)
    # Independent minimal baseline; use the same volatility input and calibration.
    scored['vix_only'] = scored.vix
    # Reproduce the deployed calendar-month v1 independently, using the same raw data.
    # Whole future months are available here only for prefix precomputation. The query
    # for a date explicitly uses earlier months and only today's prefix in this month.
    month_prefixes = []
    v1 = pd.Series(np.nan,index=prices.index)
    for month, frame in prices.loc['2000-01-01':].groupby(lambda day:day.to_period('M')):
        ids=frame.index
        prefixes={}
        for n,day in enumerate(ids,1):
            start=prices.index.get_loc(ids[0])
            b=below.loc[ids[:n]].dropna()
            vx=volatility.loc[ids[:n]].dropna()
            if start==0 or min(len(b),len(vx))<.9*n:
                continue
            close=frame.close.iloc[:n].to_numpy()
            peak=np.maximum.accumulate(np.r_[prices.close.iloc[start-1],close])[1:]
            values=np.array([np.max(100*(1-close/peak)),b.mean(),vx.mean()])
            prefixes[n]=values
            past=np.array([p[n] for p in month_prefixes if n in p])
            if len(past)>=10:
                ranks=100*((past<values).sum(axis=0)+.5*(past==values).sum(axis=0))/len(past)
                v1.loc[day]=np.dot(ranks,[.4,.35,.25])
        # The first calendar month has no previous month within the deployed ledger.
        if month!=pd.Period('2000-01','M'):
            month_prefixes.append(prefixes)
    scored['v1_monthly']=v1
    return prices, features, scored


def align_macro(events, index, extra_delay=0):
    out = pd.DataFrame(index=index)
    for code in CODES:
        rows = events.loc[events.code == code].copy()
        source_dates = pd.to_datetime(rows.vintage)
        pos = index.searchsorted(source_dates, side='right')+extra_delay
        keep = pos < len(index)
        aligned = pd.Series(rows.loc[keep, 'score'].to_numpy(), index=index[pos[keep]])
        # Preserve explicit missing values at new vintages; never forward-fill a failed score.
        aligned = aligned[~aligned.index.duplicated(keep='last')]
        out[code] = aligned.reindex(index, method='ffill')
        date_series = pd.Series(source_dates[keep].to_numpy(), index=index[pos[keep]])
        date_series = date_series[~date_series.index.duplicated(keep='last')].reindex(index, method='ffill')
        out[code] = out[code].where((index.to_series()-date_series).dt.days <= 10+extra_delay*3)
    return out


def outcomes(prices):
    result = pd.DataFrame(index=prices.index)
    for n in (5, 20, 60):
        entry = prices.open.shift(-1)
        future_low = prices.low.shift(-1).iloc[::-1].rolling(n, min_periods=n).min().iloc[::-1]
        result[f'mae{n}'] = (100*(1-future_low/entry)).clip(lower=0)
        result[f'return{n}'] = 100*(prices.close.shift(-n)/entry-1)
        ends = pd.Series(prices.index, index=prices.index).shift(-n)
        result[f'end{n}'] = ends
    return result


def composite(market, macro):
    df = market[['market', 'vix_only','v1_monthly']].copy()
    weights = pd.Series({k:v[1] for k,v in CODES.items()})
    df['macro'] = macro.mul(weights).sum(axis=1, min_count=len(CODES))/40
    noncredit = [c for c in CODES if c != 'BAA10Y']
    df['macro_no_credit'] = macro[noncredit].mul(weights[noncredit]).sum(axis=1, min_count=len(noncredit))/34
    for group in ('inflation', 'employment', 'demand', 'finance'):
        names = [c for c in CODES if CODES[c][0] == group]
        df[group] = macro[names].mul(weights[names]).sum(axis=1, min_count=len(names))/weights[names].sum()
    for w in (0, 20, 40):
        df[f'w{w}'] = market.market if not w else (1-w/100)*market.market+w/100*df.macro
        df[f'nocredit{w}'] = market.market if not w else (1-w/100)*market.market+w/100*df.macro_no_credit
    for group in ('inflation', 'employment', 'demand', 'finance'):
        names = [c for c in CODES if CODES[c][0] != group]
        reduced = macro[names].mul(weights[names]).sum(axis=1, min_count=len(names))/weights[names].sum()
        df['without_'+group] = .6*market.market+.4*reduced
    return df


def corr(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    valid = np.isfinite(a) & np.isfinite(b)
    if valid.sum() < 5 or np.std(a[valid]) == 0 or np.std(b[valid]) == 0:
        return None
    x = pd.Series(a[valid]).rank().to_numpy()
    y = pd.Series(b[valid]).rank().to_numpy()
    return float(np.corrcoef(x, y)[0, 1])


def auc(score, event):
    score, event = np.asarray(score), np.asarray(event, dtype=bool)
    positive, negative = event.sum(), (~event).sum()
    if not positive or not negative:
        return None
    ranks = pd.Series(score).rank().to_numpy()
    return float((ranks[event].sum()-positive*(positive+1)/2)/(positive*negative))


def describe(df, key):
    sub = df.dropna(subset=[key, 'mae20'])
    return dict(n=len(sub), spearman=corr(sub[key], sub.mae20), auc5=auc(sub[key], sub.mae20 >= 5),
                mean_mae=float(sub.mae20.mean()), mean_return=float(sub.return20.mean()),
                spearman5=corr(sub[key], sub.mae5), spearman60=corr(sub[key], sub.mae60))


def bootstrap(df, reps=2000, block=60):
    rng = np.random.default_rng(SPEC['seed']+block)
    scores = df[['w0', 'w20', 'w40']].to_numpy()
    risks = df.mae20.to_numpy()
    values = {w:[] for w in (20,40)}
    aucvalues = {w:[] for w in (20,40)}
    n = len(df)
    for _ in range(reps):
        starts = rng.integers(0, n-block+1, size=int(np.ceil(n/block)))
        indices = (starts[:,None]+np.arange(block)).reshape(-1)[:n]
        sample, target = scores[indices], risks[indices]
        base = corr(sample[:,0], target)
        baseauc = auc(sample[:,0], target >= 5)
        for j,w in enumerate((20,40),1):
            r = corr(sample[:,j], target)
            if r is not None and base is not None:
                values[w].append(r-base)
            a = auc(sample[:,j], target>=5)
            if a is not None and baseauc is not None:
                aucvalues[w].append(a-baseauc)
    return {str(w):dict(spearman_difference_ci=np.quantile(values[w],[.025,.975]).tolist(),
                         auc_difference_ci=np.quantile(aucvalues[w],[.025,.975]).tolist(),
                         draws=len(values[w]), block=block) for w in (20,40)}


def assign_bins(all_data, keys):
    output = all_data.copy()
    threshold_log = []
    for year in range(2018, 2027):
        cutoff = pd.Timestamp(year=year, month=1, day=1)
        training = all_data.loc[(all_data.index < cutoff) & (all_data.index >= cutoff-pd.DateOffset(years=5))]
        mask = all_data.index.year == year
        for key in keys:
            sample = training[key].dropna()
            if len(sample) < 252:
                continue
            boundaries = sample.quantile([.2,.4,.6,.8]).to_numpy()
            output.loc[mask, key+'_bin'] = np.searchsorted(boundaries, all_data.loc[mask,key].to_numpy(), side='right')
            threshold_log.append(dict(year=year,key=key,n=len(sample),boundaries=boundaries.tolist()))
    return output, threshold_log


def group_result(frame):
    if frame.empty:
        return dict(n=0,mae=None,risk5=None,return20=None,rebound5=None)
    return dict(n=len(frame), mae=float(frame.mae20.mean()), risk5=float((frame.mae20>=5).mean()*100),
                return20=float(frame.return20.mean()), rebound5=float((frame.return20>=5).mean()*100))


def analyze():
    protocol_hash = freeze()
    events, coverage = macro_events()
    prices, features, market = market_inputs()
    macro = align_macro(events, prices.index)
    data = composite(market, macro).join(outcomes(prices))
    data = data.loc[data.index >= '2015-01-01']
    required = ['w0', 'w20', 'w40', 'mae20']
    complete = data.dropna(subset=required)
    binned, thresholds = assign_bins(complete, ['w0','w20','w40','market','macro'])
    study = binned.loc[binned.index >= '2018-01-01'].copy()
    if len(study) < 500:
        raise RuntimeError(f'Insufficient complete common sample: {len(study)}')
    print('Common evaluation', study.index[0], study.index[-1], len(study), flush=True)
    keys = ['w0','w20','w40','vix_only','v1_monthly','nocredit0','nocredit20','nocredit40'] + ['without_'+g for g in ('inflation','employment','demand','finance')]
    summary = {'protocol_hash':protocol_hash, 'coverage':coverage,
               'dates':dict(first=str(study.index[0].date()), last=str(study.index[-1].date()), price_end=str(prices.index[-1].date()), n=len(study)),
               'all':{k:describe(study,k) for k in keys},
               'by_year':{}, 'quintiles':{}, 'conditional':[], 'bootstrap':{}, 'nonoverlap':{}, 'walk_forward':[]}
    eligible = data.loc[(data.index >= '2018-01-01') & data.mae20.notna()]
    summary['exclusions'] = dict(eligible_with_outcome=len(eligible), common=len(study),
                                 removed=len(eligible)-len(study), missing={c:int(macro.loc[eligible.index,c].isna().sum()) for c in CODES})
    for year, frame in study.groupby(study.index.year):
        summary['by_year'][str(year)] = {k:describe(frame,k) for k in ['w0','w20','w40']}
    for k in ['w0','w20','w40']:
        summary['quintiles'][k] = {str(int(b)):group_result(f) for b,f in study.groupby(k+'_bin')}
    for market_bin, frame in study.groupby('market_bin'):
        low = frame.loc[frame.macro_bin == 0]
        high = frame.loc[frame.macro_bin == 4]
        summary['conditional'].append(dict(market_bin=int(market_bin), low=group_result(low), high=group_result(high),
                                           incremental_corr=corr(frame.macro, frame.mae20)))
    for block,reps in [(60,2000),(20,1000),(120,1000)]:
        summary['bootstrap'][str(block)] = bootstrap(study,reps,block)
        print('Bootstrap',block,summary['bootstrap'][str(block)],flush=True)
    no_credit=study.drop(columns=['w0','w20','w40']).rename(columns={f'nocredit{w}':f'w{w}' for w in (0,20,40)})
    summary['no_credit_bootstrap']=bootstrap(no_credit,2000,60)
    # Offsets evaluated separately; never pool20 overlapping offset experiments.
    for offset in range(20):
        positions = prices.index.get_indexer(study.index)
        sub = study.loc[positions % 20 == offset]
        summary['nonoverlap'][str(offset)] = {k:describe(sub,k) for k in ['w0','w20','w40']}
    delayed = composite(market, align_macro(events, prices.index,extra_delay=1)).join(outcomes(prices))
    delayed = delayed.loc[study.index].dropna(subset=required)
    summary['extra_day_delay'] = {k:describe(delayed,k) for k in ['w0','w20','w40']}
    for year in range(2018,2027):
        cutoff = pd.Timestamp(year=year,month=1,day=1)
        train = complete.loc[(complete.index >= cutoff-pd.DateOffset(years=5)) & (complete.end20 < cutoff)]
        test = study.loc[study.index.year == year]
        if len(train)<252 or len(test)<20:
            continue
        correlations = {k:corr(train[k],train.mae20) for k in ['w0','w20','w40']}
        selected = max(correlations,key=correlations.get)
        summary['walk_forward'].append(dict(year=year,train_n=len(train),train_last_label=str(train.end20.max().date()),
                                            selected=selected,training_correlations=correlations,
                                            selected_test=describe(test,selected),baseline_test=describe(test,'w0')))
    study.to_json(OUT/'daily-results.json',orient='table',date_format='iso',force_ascii=False)
    write_json(OUT/'thresholds.json',thresholds)
    manifest = {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                [SOURCE/'archive.gz',SOURCE/'vol.gz',Path(__file__),*(OUT/'raw').glob('*.gz')]}
    write_json(OUT/'input-hashes.json',manifest)
    write_json(OUT/'results.json',summary)
    print(json.dumps(summary['all'],ensure_ascii=False,indent=2),flush=True)
    report(summary)


def report(result):
    labels={'w0':'宏观0%','w20':'宏观20%','w40':'宏观40%','vix_only':'仅VIX',
            'v1_monthly':'现有v1月度分','nocredit0':'去信用：宏观0%',
            'nocredit20':'去信用：宏观20%','nocredit40':'去信用：宏观40%',
            'without_inflation':'40%版去通胀组','without_employment':'40%版去就业组',
            'without_demand':'40%版去需求组','without_finance':'40%版去利率信用组'}
    def table(headers, rows):
        def row(items,tag): return '<tr>'+''.join(f'<{tag}>{escape(str(x))}</{tag}>' for x in items)+'</tr>'
        return '<div class="scroll"><table><thead>'+row(headers,'th')+'</thead><tbody>'+''.join(row(r,'td') for r in rows)+'</tbody></table></div>'
    def fmt(x,d=3): return '—' if x is None or not np.isfinite(x) else f'{x:.{d}f}'
    page=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>做多难度 v2 · 宏观增量回测</title><style>body{max-width:1100px;margin:auto;padding:32px;font:16px/1.7 system-ui;color:#23303d;background:#f7f9fc}h1,h2{line-height:1.3}h2{margin-top:40px}.notice{padding:16px;background:#fff0d6;border-left:4px solid #c3791e}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;background:white}td,th{padding:9px;border-bottom:1px solid #dbe2ec;text-align:left}th{background:#e9eff7}code{overflow-wrap:anywhere}a{color:#125aac}</style><h1>做多难度 v2：宏观权重 0%、20%、40%</h1>''']
    dates=result['dates']
    page.append(f'<p>研究日期：2026-12-05。共同检验样本：{dates["first"]} 至 {dates["last"]}，{dates["n"]} 个交易日；行情截至 {dates["price_end"]}。</p>')
    page.append('<p class="notice"><b>严格原方案未完成：</b>高收益债利差只有最近三年历史，不能满足五年标准化。以下主表将其替换为 Baa 投资级公司债—10年国债利差，属于替代版研究；另列去信用项消融。宏观按周取得历史版本并延后到下一交易日收盘使用，不能证明公告即时更新的预测价值。线上评分未修改。</p>')
    page.append('<p><b>本轮判断：没有发现将宏观权重提高到20%或40%能稳定改善风险判断的证据，暂不合并进线上评分。</b>两个版本的全期风险排序与AUC点估计均略低于0%基线，增量95%区间均跨零。去掉信用替代项后结论相同；八个检验年份中，两种宏观权重各只有四年风险排序优于0%。这些结果不等于证明宏观数据没有任何价值。</p>')
    page.append('<p class="notice"><b>2026年未进入主检验：</b>失业率2025年10月原始读数缺失，连续三月均值及此前12个月最低值的规则无法完整计算，影响后续窗口。因此共同样本止于2025-12-19，而非行情最新日期。没有插值、补零或用后来的值填补。<a href="https://www.bls.gov/cps/methods/2025-federal-government-shutdown-impact-cps.htm">BLS说明该月调查未采集</a>。主样本总计剔除282个原本具有完整20日后续行情的交易日；数据可得性可能影响代表性。</p>')
    page.append('<p>市场部分按回撤40%、弱势广度35%、VIX25%混合，再分别赋总权重100%、80%、60%。宏观部分按下列比例混合，再赋总权重0%、20%、40%。全部规则先固定，未根据检验期结果改权重。</p>')
    names={'PCEPILFE':'核心PCE','CPILFESL':'核心CPI','CES0500000003':'全体私营雇员平均时薪','PAYEMS':'非农就业','UNRATE':'失业率','ICSA':'初请失业金','DPCERA3M086SBEA':'实际个人消费','INDPRO':'工业生产','BAA10Y':'Baa投资级利差（替代项）','DFII10':'10年实际国债收益率'}
    page.append(table(['分项','系列','宏观组内权重'],[[names[k],k,f'{v[1]/40*100:g}%'] for k,v in CODES.items()]))
    page.append('<h2>主要结果</h2><p>Spearman 衡量分数与未来20日最大不利幅度的排序关系，越大越好；AUC 衡量未来20日不利幅度达到5%的区分能力，0.5为无区分。均不是收益率。</p>')
    page.append(table(['宏观权重','样本','风险排序 Spearman','≥5%风险 AUC','5日风险排序','60日风险排序'],[
        [f'{w}%',result['all'][f'w{w}']['n'],*[fmt(result['all'][f'w{w}'][k]) for k in ('spearman','auc5','spearman5','spearman60')]] for w in (0,20,40)]))
    page.append('<h2>相对0%的增量与不确定性</h2><p>成对移动区块重采样；每次重新计算秩。主检验60日区块、2,000轮；20/120日区块各1,000轮作为敏感性对照。区间不控制全部探索性检验的多重比较。</p>')
    page.append(table(['区块天数','宏观权重','Spearman 增量95%区间','AUC增量95%区间'],[
        [b,w+'%',' 至 '.join(fmt(x) for x in v['spearman_difference_ci']),' 至 '.join(fmt(x) for x in v['auc_difference_ci'])]
        for b,items in result['bootstrap'].items() for w,v in items.items()]))
    page.append('<h2>逐年表现</h2>')
    page.append(table(['年份','样本','0%','20%','40%'],[[y,items['w0']['n'],*[fmt(items[f'w{w}']['spearman']) for w in (0,20,40)]] for y,items in result['by_year'].items()]))
    page.append('<h2>事先分组后的实际风险和反弹</h2><p>每年分档边界只用此前最多5年分数，首段用2015—2017年校准。因此当年各档样本数不一定相等。反弹列为随后20日期末收益≥5%的比例，提醒高压力并非必然低收益。</p>')
    page.append(table(['权重','分档0最低/4最高','样本','平均不利幅度%','≥5%不利比例%','平均期末收益%','≥5%反弹比例%'],[
        [labels[k],b,v['n'],*[fmt(v[x],2) for x in ('mae','risk5','return20','rebound5')]] for k,groups in result['quintiles'].items() for b,v in groups.items()]))
    page.append('<h2>同等市场压力下，宏观是否进一步区分风险</h2>')
    page.append(table(['市场压力档','低宏观样本','高宏观样本','低宏观不利幅度%','高宏观不利幅度%','组内宏观风险相关'],[
        [r['market_bin'],r['low']['n'],r['high']['n'],fmt(r['low']['mae'],2),fmt(r['high']['mae'],2),fmt(r['incremental_corr'])] for r in result['conditional']]))
    page.append('<h2>替代项与分组消融</h2><p>去信用项模型将其余宏观权重34显式归一化；去分组模型将剩余宏观分组归一化。均为不同的研究模型，不能冒充完整原方案。</p>')
    page.append(table(['模型','Spearman','AUC'],[[labels.get(k,k),fmt(v['spearman']),fmt(v['auc5'])] for k,v in result['all'].items() if k not in ('w0','w20','w40')]))
    page.append(table(['去信用项宏观权重','相对0%风险排序增量95%区间'],[[w+'%',' 至 '.join(fmt(x) for x in v['spearman_difference_ci'])] for w,v in result['no_credit_bootstrap'].items()]))
    page.append('<h2>每年只用过去结果选择权重</h2><p>剔除20日结果跨越年初边界的训练样本；选定权重后验证下一整年。这是回顾性的时间顺序验证，尚非真实前瞻检验。</p>')
    page.append(table(['检验年','训练样本','训练标签截止','选定','选定后检验相关','0%检验相关'],[
        [r['year'],r['train_n'],r['train_last_label'],labels[r['selected']],fmt(r['selected_test']['spearman']),fmt(r['baseline_test']['spearman'])] for r in result['walk_forward']]))
    page.append('<h2>再延迟一个交易日</h2>')
    page.append(table(['权重','样本','Spearman','AUC'],[[labels[k],v['n'],fmt(v['spearman']),fmt(v['auc5'])] for k,v in result['extra_day_delay'].items()]))
    page.append('<h2>不重叠样本</h2><p>每隔20个交易日观察一次，20种起始偏移分别报告，不把各偏移混合当成独立样本。</p>')
    page.append(table(['起始偏移','样本','0%','20%','40%'],[[k,v['w0']['n'],*[fmt(v[f'w{w}']['spearman']) for w in (0,20,40)]] for k,v in result['nonoverlap'].items()]))
    page.append('<h2>数据覆盖与口径</h2>')
    page.append(table(['系列','下载版本数','可评分版本数','首个评分版本','最后评分版本'],[[k,v['vintages'],v['scored'],v['first'],v['last']] for k,v in result['coverage'].items()]))
    page.append('<p>样本剔除：'+escape(json.dumps(result['exclusions'],ensure_ascii=False))+'</p>')
    page.append('<p>宏观采用每个历史版本当时已知的历史值标准化，原始下载文件、协议、评分明细及输入摘要均保存在同一研究目录。市场成分来自现有逐日成员档案，仍受第三方历史行情及成员档案质量限制。收益使用复权开盘/收盘；不利幅度使用复权最低价；未计交易成本，不是可相加的组合回报。</p>')
    page.append('<p>0%固定窗口市场基线不等于线上v1；v1的月度分另外列为对照。全期相关性为正，并不保证每年有效：逐年相关性中有多段为负。各模型最高分档后的20日平均收益仍为正，说明高压力也可能伴随反弹，不能把本研究直接解释为卖出规则。</p>')
    page.append('<p>协议 SHA256：<code>'+result['protocol_hash']+'</code></p><p><a href="https://fred.stlouisfed.org/docs/api/fred/realtime_period.html">ALFRED版本口径</a> · <a href="https://fred.stlouisfed.org/series/BAMLH0A0HYM2">高收益利差三年范围说明</a> · <a href="https://fred.stlouisfed.org/series/BAA10Y">Baa利差替代项</a></p></html>')
    (OUT/'report.html').write_text('\n'.join(page),encoding='utf8')


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['collect','analyze','report'])
    args=parser.parse_args()
    if args.command=='collect': collect()
    elif args.command=='analyze': analyze()
    else: report(json.loads((OUT/'results.json').read_text(encoding='utf8')))
