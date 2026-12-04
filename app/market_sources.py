"""Verified inputs for the market model. Archive dates are publication vintages, not observation dates."""
import csv
import gzip
import hashlib
import io
import json
import os
import re
import zipfile
from calendar import monthrange
from datetime import date, timedelta, datetime
from pathlib import Path
from math import isfinite
from time import time

import duckdb
import httpx

from .provider import MoomooProvider

INDEXES=('SPY','QQQ','DIA','IWM','RSP','SOXX')
SECTORS=('XLK','XLF','XLV','XLY','XLP','XLE','XLI','XLB','XLU','XLRE','XLC')
PUBLIC='https://api.github.com/repos/Johnbrick123/sp500-data/releases/tags/data'
ALFRED='https://alfred.stlouisfed.org/graph/alfredgraph.csv'
FED_DATABASES='https://www.stlouisfed.org/research/economists/mccracken/fred-databases'
HY='BAMLH0A0HYM2'
IG='BAMLC0A0CM'
# Maximum age of the latest observation, measured in calendar days.
AGES={**dict.fromkeys(('CPIAUCSL','CPILFESL','PCEPI','PCEPILFE','UNRATE'),80),
      **dict.fromkeys(('DFF','DGS10','DGS2','DFII10',HY,IG),10),
      'WALCL':19,'NFCI':24,'ICSA':20,'GDPC1':145}


def save(path,data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with gzip.open(tmp,'wt',encoding='utf8',compresslevel=3) as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    os.replace(tmp,path)


def load(path,default=None):
    if not path.exists(): return default
    with gzip.open(path,'rt',encoding='utf8') as f: return json.load(f)


def read_archive(folder,client):
    meta=client.get(PUBLIC)
    meta.raise_for_status()
    assets={a['name']:a for a in meta.json()['assets']}
    names=('prices.parquet','membership_intervals.parquet','recycled_tickers.csv')
    signature=[assets[name]['digest'] for name in names]
    cached=load(folder/'archive.gz',{})
    if signature==cached.get('signature'): return cached
    for name,digest in zip(names,signature):
        a=assets[name]
        target=folder/name
        expected=digest.removeprefix('sha256:')
        if target.exists():
            with target.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()==expected: continue
        with client.stream('GET',a['browser_download_url']) as r:
            r.raise_for_status()
            tmp=target.with_suffix('.part')
            check=hashlib.sha256()
            with tmp.open('wb') as f:
                for chunk in r.iter_bytes(1024*1024):
                    check.update(chunk)
                    f.write(chunk)
            if check.hexdigest()!=expected: raise ValueError('历史档案校验失败')
            tmp.replace(target)
    with duckdb.connect(config={'threads':3}) as db:
        db.read_parquet(str(folder/'prices.parquet')).create_view('prices')
        db.read_parquet(str(folder/'membership_intervals.parquet')).create_view('spans')
        bad=[x['ticker'] for x in csv.DictReader((folder/'recycled_tickers.csv').read_text().splitlines())]
        db.execute('CREATE TEMP TABLE excluded(ticker varchar)')
        if bad: db.executemany('insert into excluded values (?)',[(x,) for x in bad])
        # Roll on the SPY session grid. Missing prints cannot shorten a 252-session window.
        breadth=db.sql("""
          WITH days AS (SELECT date,row_number() over(order by date) n FROM prices WHERE ticker='SPY' AND date>='1998-01-01'),
          members AS (SELECT days.date,spans.ticker FROM days JOIN spans
            ON spans.start<=days.date AND (spans."end" IS NULL OR spans."end">days.date)),
          data AS (SELECT ticker,n,p.date,CASE WHEN adj_close>0 AND source NOT LIKE 'carried%' THEN adj_close END c
            FROM prices p JOIN days USING(date) WHERE ticker NOT IN (SELECT ticker FROM excluded)),
          roll AS (SELECT *,lag(n) over w pn,lag(c) over w prev,
            CASE WHEN count(c) over w20=20 THEN avg(c) over w20 END ma20,
            CASE WHEN count(c) over w50=50 THEN avg(c) over w50 END ma50,
            CASE WHEN count(c) over w200=200 THEN avg(c) over w200 END ma200,
            CASE WHEN count(c) over yr=252 THEN max(c) over yr END hi,
            CASE WHEN count(c) over yr=252 THEN min(c) over yr END lo
            FROM data WINDOW w AS(PARTITION BY ticker ORDER BY n),
            w20 AS(PARTITION BY ticker ORDER BY n RANGE BETWEEN 19 PRECEDING AND CURRENT ROW),
            w50 AS(PARTITION BY ticker ORDER BY n RANGE BETWEEN 49 PRECEDING AND CURRENT ROW),
            w200 AS(PARTITION BY ticker ORDER BY n RANGE BETWEEN 199 PRECEDING AND CURRENT ROW),
            yr AS(PARTITION BY ticker ORDER BY n RANGE BETWEEN 251 PRECEDING AND CURRENT ROW))
          SELECT m.date, count(*) members, count(c) priced, count(ma20) n20,count(ma50) n50,count(ma200) n200,
            avg((c>ma20)::int)*100 a20,avg((c>ma50)::int)*100 a50,avg((c>ma200)::int)*100 a200,
            count(*) FILTER(WHERE pn=n-1 and c>prev) adv,count(*) FILTER(WHERE pn=n-1 and c<prev) declines,
            count(*) FILTER(WHERE pn=n-1 and c is not null and prev is not null) pairs,
            count(hi) nyear,count(*) FILTER(WHERE c=hi) highs,count(*) FILTER(WHERE c=lo) lows
          FROM members m LEFT JOIN roll USING(ticker,date) WHERE m.date>='1999-01-01'
          GROUP BY m.date ORDER BY m.date
        """)
        keys=breadth.columns[1:]
        b={str(d.date()):dict(zip(keys,values)) for d,*values in breadth.fetchall()}
        etfs={s:{} for s in INDEXES+SECTORS}
        sql="""SELECT ticker,date,open*adj_close/close,high*adj_close/close,low*adj_close/close,adj_close,volume
               FROM prices WHERE ticker IN (SELECT unnest(?)) AND date>='1998-01-01' AND close>0
               AND low>0 AND adj_close>0 AND volume>0 ORDER BY date"""
        for s,d,*row in db.execute(sql,[list(etfs)]).fetchall():
            if all(x is not None and isfinite(x) for x in row): etfs[s][str(d.date())]=row
    if len(b)<1000 or not etfs['SPY']: raise ValueError('成分或行情档案不完整')
    out=dict(signature=signature,breadth=b,etfs=etfs)
    save(folder/'archive.gz',out)
    return out


def quote_tail(etfs,day,port):
    if max(etfs['SPY'])>=day: return
    client=MoomooProvider()
    try:
        client.connect(port)
        for symbol,series in etfs.items():
            if not series or max(series)>=day: continue
            last=max(series)
            try: bars=client.history(symbol,'1D',start=last,end=day)
            except (ValueError,RuntimeError,OSError): continue
            anchor=next((b for b in bars if b['time'][:10]==last),None)
            if not anchor or anchor['close']<=0: continue
            scale=series[last][3]/anchor['close']
            for b in bars:
                d=b['time'][:10]
                if last<d<=day:
                    series[d]=[b[k]*scale for k in ('open','high','low','close')]+[b['volume']]
    finally: client.close()


def cboe(client,code):
    url='https://cdn.cboe.com/api/global/us_indices/daily_prices/'+code+'_History.csv'
    r=client.get(url)
    r.raise_for_status()
    return {datetime.strptime(b['DATE'],'%m/%d/%Y').date().isoformat():float(b['CLOSE'])
            for b in csv.DictReader(io.StringIO(r.text.lstrip('\ufeff'))) if float(b['CLOSE'])>0}


def summarize_observations(observations):
    ordered=sorted(observations)
    obs,last=ordered[-1]
    vals=[x for _,x in ordered]
    def change(n):
        return last-vals[-1-n] if len(vals)>n else None
    def growth(n,lag=0):
        if len(vals)>n+lag and vals[-1-n-lag]:
            return (vals[-1-lag]/vals[-1-n-lag]-1)*100
    base=vals[-253:-1]
    return dict(date=obs,value=last,d1=change(1),d5=change(5),d10=change(10),d20=change(20),
                growth=growth(12),prior_growth=growth(12,3),quarter=growth(1),growth4=growth(4),
                change3=change(3),growth13=growth(13),peak10=max(vals[-10:]),
                rank=sum(x<=last for x in base)/len(base) if len(base)>=60 else None)


def vintage_batch(client,code,dates):
    first=date.fromisoformat(dates[0])
    r=client.get(ALFRED,params=dict(id=','.join([code]*len(dates)),vintage_date=','.join(dates),
                                    cosd=str(first-timedelta(days=800)),coed=dates[-1]))
    if r.status_code==404: return {}
    r.raise_for_status()
    reader=csv.DictReader(io.StringIO(r.text.lstrip('\ufeff')))
    columns={v:code+'_'+v.replace('-','') for v in dates}
    if not set(columns.values()).intersection(reader.fieldnames or []): raise ValueError('ALFRED版本列不匹配')
    values={v:[] for v in dates}
    for row in reader:
        obs=row['observation_date']
        if obs<str(first-timedelta(days=800)): continue
        for v,col in columns.items():
            val=row.get(col)
            if val and val!='.' and obs<=v and isfinite(float(val)): values[v].append((obs,float(val)))
    return {v:summarize_observations(obs) for v,obs in values.items() if obs}


def published_files(folder,client,end):
    """Separate official monthly vintage collection. Use next month, never the observation month, for availability."""
    cache=load(folder/'fed-publications.gz',{'files':[],'series':{}})
    response=client.get(FED_DATABASES)
    response.raise_for_status()
    links=set(re.findall(r'href="(/-/media/project/frbstl/stlouisfed/research/fred-md/[^"?]+)',response.text,re.I))
    for link in sorted(links):
        name=link.rsplit('/',1)[-1]
        monthly='/monthly/' in link
        if not (name.startswith('historical') and name.endswith('.zip') or
                re.fullmatch(r'\d{4}-(?:rev-)?\d{2}-(md|qd)\.csv',name)):continue
        if name in cache['files']:continue
        path=folder/name
        if not path.exists():
            r=client.get('https://www.stlouisfed.org'+link)
            r.raise_for_status()
            tmp=path.with_suffix('.part')
            tmp.write_bytes(r.content);tmp.replace(path)
        def ingest(filename,data,quarterly):
            match=re.search(r'(\d{4})[-m](?:rev-)?(\d{1,2})',Path(filename).name)
            if not match:return
            y,month=map(int,match.groups())
            vintage=str(date(y,month,monthrange(y,month)[1]))
            if vintage>=end:return
            reader=csv.DictReader(io.StringIO(data.decode('utf-8-sig',errors='replace')))
            wanted=('GDPC1',) if quarterly else ('CPIAUCSL','UNRATE','PCEPI')
            series={s:[] for s in wanted}
            for row in reader:
                d=row.get('sasdate','')
                if '/' not in d:continue
                try: obs=datetime.strptime(d,'%m/%d/%Y').date().isoformat()
                except ValueError:continue
                if obs>vintage:continue
                for code in wanted:
                    try: val=float(row[code])
                    except (ValueError,KeyError,TypeError):continue
                    if isfinite(val):series[code].append((obs,val))
            for code,vals in series.items():
                if len(vals)>=15:
                    cache['series'].setdefault(code,{})[vintage]=dict(summarize_observations(vals),
                        provider='联储 FRED-QD 月度版本' if quarterly else '联储 FRED-MD 月度版本')
        if name.endswith('.zip'):
            with zipfile.ZipFile(path) as z:
                for f in z.infolist():
                    if f.filename.endswith('.csv') and '__MACOSX' not in f.filename:
                        ingest(f.filename,z.read(f),'qd' in name)
        else:ingest(name,path.read_bytes(),not monthly)
        if name.endswith('.zip') or name[:7]<end[:7]:cache['files'].append(name)
    save(folder/'fed-publications.gz',cache)
    return cache['series']


def official_rates(folder,client,end):
    """The NY Fed publishes EFFR on the next business day. Only include unrevised, published prints."""
    path=folder/'ny-fed.gz'
    rates=load(path,{})
    if rates and max(rates)>=end:return rates
    url='https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json'
    start=str(date.fromisoformat(end)-timedelta(days=600))
    r=client.get(url,params=dict(startDate=start,endDate=end,type='rate'))
    r.raise_for_status()
    obs=sorted((b['effectiveDate'],float(b['percentRate'])) for b in r.json()['refRates']
               if b['type']=='EFFR' and not b.get('revisionIndicator','').strip() and b['effectiveDate']<=end)
    for i in range(21,len(obs)):
        # Use the NEXT observed business date as the publication vintage, and in the
        # model only use vintages strictly earlier than the scoring session.
        v=obs[i][0]
        rates.setdefault(v,dict(summarize_observations(obs[max(0,i-253):i]),provider='纽约联储 EFFR（未标记修订）'))
    save(path,rates)
    return rates


def macro_archive(folder,client,end,history=False):
    path=folder/'macro.gz'
    saved=load(path,{'done':{},'series':{}})
    jobs=[]
    yesterday=date.fromisoformat(end)-timedelta(days=1)
    for code in AGES:
        done=set(saved['done'].get(code,[]))
        requested=[]
        for year in range(1999,yesterday.year+1):
            for m in range(1,13):
                finish=date(year,m,monthrange(year,m)[1])
                if finish<yesterday: requested.append(str(finish))
        if code in (HY,IG,'DFII10','DGS10','DGS2','DFF','NFCI','WALCL','ICSA'):
            # Weekly vintages reduce staleness for high-frequency inputs.
            d=date(1999,1,1)
            while d<yesterday:
                requested.append(str(d))
                d+=timedelta(days=7)
        if not history:requested=[]
        requested.append(str(yesterday))
        if str(yesterday) not in saved['series'].get(code,{}):done.discard(str(yesterday))
        unique=sorted(set(requested)-done)
        for j in range(0,len(unique),8): jobs.append((code,unique[j:j+8]))
    for code,vs in jobs:
        if time()<saved.get('retry_after',0):break
        try:data=vintage_batch(client,code,vs)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (403,429):
                saved['retry_after']=time()+3600
                break
            continue
        except (httpx.HTTPError,ValueError,KeyError):continue
        saved['series'].setdefault(code,{}).update(data)
        saved['done'].setdefault(code,[]).extend(vs)
    save(path,saved)
    try: fallback=published_files(folder,client,end)
    except (httpx.HTTPError,ValueError,OSError,zipfile.BadZipFile):
        fallback=load(folder/'fed-publications.gz',{}).get('series',{})
    try: rates=official_rates(folder,client,end)
    except (httpx.HTTPError,ValueError,KeyError): rates=load(folder/'ny-fed.gz',{})
    return {k:{**(rates if k=='DFF' else {}),**fallback.get(k,{}),**saved['series'].get(k,{})} for k in AGES}
