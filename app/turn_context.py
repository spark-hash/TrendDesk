"""Five- and ten-session comparisons kept separate from reversal scores."""
from math import isfinite
from threading import Lock
from time import monotonic

from .market import calendar
from .provider import MoomooProvider

PEERS = {'MU':'SOXX','AMD':'SOXX','NVDA':'SOXX','AMAT':'SOXX','AVGO':'SOXX','INTC':'SOXX',
         'AAPL':'XLK','MSFT':'XLK','GOOGL':'XLC','GOOG':'XLC','META':'XLC',
         'AMZN':'XLY','TSLA':'XLY','KO':'XLP','JPM':'XLF'}


class TurnContext:
    def __init__(self,engine):
        self.engine=engine
        self.lock=Lock()
        self.retry={}

    def read(self,symbol,day):
        store=self.engine.store
        dates=[s.date().isoformat() for s in calendar().sessions_window(day,-11)]
        def performance(bars):
            closes={b['time'][:10]:b['close'] for b in bars}
            result={}
            for n in (5,10):
                window=dates[-n-1:]
                complete=all(d in closes and isfinite(closes[d]) and closes[d]>0 for d in window)
                result[n]=100*(closes[day]/closes[window[0]]-1) if complete else None
            return result
        peer=PEERS.get(symbol)
        values={code:performance(store.bars(code,'1D')) for code in dict.fromkeys([symbol,'SPY','QQQ'])}
        if peer:
            with self.lock:
                bars=store.bars(peer,'1D')
                value=performance(bars)
                saved=store.get('turn_peer_'+peer,{})
                if saved.get('day')==day:
                    for n,key in [(5,'value'),(10,'value_10d')]:
                        if value[n] is None: value[n]=saved.get(key)
                if value[10] is None and self.engine.connected and monotonic()>=self.retry.get((peer,day),0):
                    client=MoomooProvider()
                    try:
                        client.connect(store.settings()['port'])
                        bars=client.history(peer,'1D',start=dates[0],end=day)
                        for n,ret in performance(bars).items():
                            if ret is not None: value[n]=ret
                        if value[5] is not None:
                            # Keep peer quotes separate from the full chart history of watchlist tickers.
                            store.set('turn_peer_'+peer,dict(day=day,value=value[5],value_10d=value[10]))
                    except (OSError,RuntimeError,ValueError):
                        pass
                    finally:
                        client.close()
                        self.retry[peer,day]=monotonic()+300
                values[peer]=value
        def gap(n):
            if peer and values[symbol][n] is not None and values[peer][n] is not None:
                return values[symbol][n]-values[peer][n]
            return None
        return dict(date=day,peer=peer,returns_5d={s:v[5] for s,v in values.items()},relative_pct_points=gap(5),
                    returns_10d={s:v[10] for s,v in values.items()},relative_10d_pct_points=gap(10))
