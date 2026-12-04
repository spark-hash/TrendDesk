"""Build the same market model as the local workbench from dated source archives."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.market_model import MarketModel, VERSION
from app.market_sources import AGES, cboe, load, macro_archive, quote_tail, read_archive, save
from app.market_trend import assemble


def run(folder,end,online=False,full_vintages=False,port=11111):
    folder.mkdir(parents=True,exist_ok=True)
    if online:
        with httpx.Client(follow_redirects=True,timeout=65) as client:
            archive=read_archive(folder,client)
            vol={s:cboe(client,s) for s in ('VIX','VIX3M')}
            save(folder/'vol.gz',vol)
            macro=macro_archive(folder,client,end,history=full_vintages)
    else:
        archive=load(folder/'archive.gz')
        if not archive: raise ValueError('首次运行需要 --online')
        vol=load(folder/'vol.gz',{})
        alfred=load(folder/'macro.gz',{}).get('series',{})
        releases=load(folder/'fed-publications.gz',{}).get('series',{})
        rates=load(folder/'ny-fed.gz',{})
        macro={s:{**(rates if s=='DFF' else {}),**releases.get(s,{}),**alfred.get(s,{})} for s in AGES}
    etfs=archive['etfs']
    tails=load(folder/'tail.gz',{})
    for s,data in etfs.items():
        data.update({d:v for d,v in tails.get(s,{}).items() if d>max(archive['etfs'][s],default='')})
        etfs[s]={d:v for d,v in data.items() if d<=end}
    if online:quote_tail(etfs,end,port)
    model=MarketModel(etfs,archive['breadth'],vol,macro)
    return assemble(model,{},datetime.now(timezone.utc))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('end',help='最后一个已收盘的美股交易日 YYYY-MM-DD')
    parser.add_argument('output',type=Path,help='研究输出路径，独立于已冻结的实盘账本')
    parser.add_argument('--online',action='store_true')
    parser.add_argument('--full-vintages',action='store_true',help='补充历史 ALFRED 版本；遇到限流停止')
    args=parser.parse_args()
    book=run(args.folder,args.end,args.online,args.full_vintages)
    save(args.output,book)
    d=book['dashboard']
    print(VERSION,d['date'],d['state'],len(d['episodes']),'轮预警')
    for key,m in d['modules'].items():print(m['title'],m['earned'],m['coverage'])
