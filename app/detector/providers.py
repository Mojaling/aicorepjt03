"""Documented, public read-only market endpoints. No account/trading credentials."""
import math
import re
import time
from datetime import datetime,timezone
from threading import Lock
from functools import wraps

import requests

ADDRESS=re.compile(r"^0x[0-9a-fA-F]{40}$")
CHAINS={"ethereum":1,"binance-smart-chain":56}


class SourceError(Exception):
    def __init__(self,source,code):
        self.source,self.code=source,code
        super().__init__(f"{source}: {code}")


def validated(source):
    def decorate(method):
        @wraps(method)
        def wrapped(*args,**kwargs):
            try:return method(*args,**kwargs)
            except SourceError:raise
            except (ValueError,KeyError,TypeError,AttributeError,IndexError,OverflowError):raise SourceError(source,"INVALID_RESPONSE") from None
        return wrapped
    return decorate


def numeric(value):
    if isinstance(value,bool):raise ValueError("boolean")
    number=float(value)
    if not math.isfinite(number):raise ValueError("finite number required")
    return number


def normalize_candles(rows,kind,now=None):
    """Normalize known exchange formats; keep closed hours and gaps, never fill them."""
    now=time.time() if now is None else now
    result={}
    for row in rows:
        if kind=="upbit":
            t=int(datetime.fromisoformat(row['candle_date_time_utc']+'+00:00').timestamp())
            o,h,l,c,b,q=(row[k] for k in ('opening_price','high_price','low_price','trade_price','candle_acc_trade_volume','candle_acc_trade_price'))
        elif kind=="gate":t,q,c,h,l,o,b=row[:7]
        elif kind=="okx":t,o,h,l,c,b,_,q,closed=row[:9];t=int(t)//1000
        elif kind=="kucoin":t,o,c,h,l,b,q=row[:7]
        elif kind=="bybit":t,o,h,l,c,b,q=row[:7];t=int(t)//1000
        else:t,o,h,l,c,b,_,q=row[:8];t=int(t)//1000
        t=int(t)
        if t%3600:raise ValueError("non-hour candle")
        if t+3600>now:continue
        o,h,l,c,b,q=map(numeric,(o,h,l,c,b,q))
        if min(o,h,l,c)<=0 or min(b,q)<0 or not l<=min(o,c)<=max(o,c)<=h:raise ValueError("invalid candle")
        item={"time":t,"open":o,"high":h,"low":l,"close":c,"base_volume":b,"quote_volume":q}
        if t in result and result[t]!=item:raise ValueError("conflicting candle")
        result[t]=item
    return sorted(result.values(),key=lambda r:r["time"])


class PublicGateway:
    def __init__(self,settings,store):
        self.settings,self.store=settings,store
        self.lock=Lock();self.last={}

    def get(self,source,url,params=None,ttl=60):
        import json
        key=url+json.dumps(params or {},sort_keys=True)
        cached=self.store.cache(key,ttl)
        if cached is not None:return cached
        if self.store.cache("cooldown:"+source,120):raise SourceError(source,"RATE_LIMITED_COOLDOWN")
        if source=="CoinGecko" and not self.store.reserve(source,1,self.settings.detector_cg_monthly_budget,monthly=True):
            raise SourceError(source,"LOCAL_MONTHLY_BUDGET")
        # A deliberately low keyless rate, and one rate gate shared across all jobs.
        interval=(.7 if self.settings.coingecko_demo_key.get_secret_value() else 13) if source=="CoinGecko" else .3
        with self.lock:
            delay=interval-(time.monotonic()-self.last.get(source,0))
            if delay>0:time.sleep(delay)
            self.last[source]=time.monotonic()
        headers={}
        if source=="CoinGecko" and self.settings.coingecko_demo_key.get_secret_value():
            if not url.startswith("https://api.coingecko.com/api/v3/"):raise ValueError("key destination")
            headers["x-cg-demo-api-key"]=self.settings.coingecko_demo_key.get_secret_value()
        try:
            response=requests.get(url,params=params,headers=headers,timeout=(3.05,12),allow_redirects=False)
            if response.status_code==429:self.store.put_cache("cooldown:"+source,True)
            if response.status_code!=200:raise SourceError(source,f"HTTP_{response.status_code}")
            body=response.json()
            if not isinstance(body,(list,dict)):raise ValueError("JSON shape")
            self.store.put_cache(key,body)
            return body
        except (requests.RequestException,ValueError):raise SourceError(source,"UNAVAILABLE_OR_INVALID_JSON") from None


VENUES={"gate":"Gate","mxc":"MEXC","mexc":"MEXC","weex":"WEEX","binance":"Binance","bybit_spot":"Bybit","kucoin":"KuCoin","okex":"OKX","okx":"OKX","upbit":"Upbit"}


class MarketProviders:
    def __init__(self,gateway):self.g=gateway

    @validated("CoinGecko")
    def discover(self,progress=lambda value:None):
        cached=self.g.store.cache("detector:discovery",self.g.settings.detector_discovery_hours*3600)
        if cached and not cached.get("errors") and 'screening_assets' in cached:return cached
        platforms=self.g.get("CoinGecko","https://api.coingecko.com/api/v3/coins/list",{"include_platform":"true"},ttl=86400)
        mapping={row["id"]:{str(cid):address.lower() for name,address in (row.get("platforms") or {}).items() if (cid:=CHAINS.get(name)) and isinstance(address,str) and ADDRESS.fullmatch(address)} for row in platforms}
        found=[];screening=[];scanned=0;pages=0;errors=[]
        for page in range(1,self.g.settings.detector_market_pages+1):
            progress(f"시총 순 후보 탐색 {page}/{self.g.settings.detector_market_pages} 페이지")
            try:rows=self.g.get("CoinGecko","https://api.coingecko.com/api/v3/coins/markets",{"vs_currency":"usd","order":"market_cap_desc","per_page":250,"page":page,"sparkline":"false","price_change_percentage":"7d"},ttl=6*3600)
            except SourceError as exc:errors.append({"source":exc.source,"code":exc.code});break
            if not isinstance(rows,list):raise SourceError("CoinGecko","INVALID_MARKETS")
            pages+=1;scanned+=len(rows)
            for row in rows:
                cap=row.get("market_cap");weekly=row.get("price_change_percentage_7d_in_currency")
                contracts=mapping.get(row.get("id"),{})
                base_eligible=False
                try:
                    updated=datetime.fromisoformat(row["last_updated"].replace("Z","+00:00")).timestamp()
                    base_eligible=contracts and numeric(cap)>=1e6 and 0<=time.time()-updated<=86400
                    eligible=base_eligible and weekly is not None and (numeric(weekly)>=100 or numeric(weekly)<=-50)
                except (TypeError,ValueError,KeyError):eligible=False;base_eligible=False
                if eligible:
                    found.append({"id":row["id"],"name":row["name"],"symbol":str(row["symbol"]).upper(),"contracts":contracts,
                                  "market_cap_usd":cap,"weekly_change_pct":weekly,"price_usd":row.get("current_price"),"market_updated":updated,
                                  "identity_source":"CoinGecko platforms + markets","url":"https://www.coingecko.com/en/coins/"+row["id"]})
                if base_eligible and (row.get('total_volume') or 0)>=100000:
                    screening.append({'id':row['id'],'name':row['name'],'symbol':str(row['symbol']).upper(),'contracts':contracts,'market_cap_usd':cap,
                                      'weekly_change_pct':weekly,'price_usd':row.get('current_price'),'market_updated':updated,'volume_24h_usd':row['total_volume'],
                                      'weekly_volatile':bool(eligible),'identity_source':'CoinGecko platforms + markets','url':'https://www.coingecko.com/en/coins/'+row['id']})
            if not rows or (rows[-1].get("market_cap") is not None and rows[-1]["market_cap"]<1e6):break
        found=list({r["id"]:r for r in sorted(found,key=lambda r:r["market_updated"])}.values())
        count=self.g.settings.pattern_universe_size
        diverse=sorted(screening,key=lambda r:abs(r.get('weekly_change_pct') or 0),reverse=True)[:count//2]
        diverse+=sorted(screening,key=lambda r:r['volume_24h_usd'],reverse=True)
        chosen=[];seen=set()
        for item in diverse:
            if item['id'] not in seen:chosen.append(item);seen.add(item['id'])
        diverse=chosen[:count]
        result={"as_of":time.time(),"assets":sorted(found,key=lambda r:abs(r["weekly_change_pct"]),reverse=True),"scanned":scanned,"pages":pages,"errors":errors,
                'screening_assets':diverse,'screening_scope':'시총 USD 1M 이상·24h 제공자 거래량 USD 100k 이상·ETH/BSC 매핑. 최근 변동폭과 거래량 상위 혼합 최대 30개. 이미 +100%가 된 종목만 기다리지 않고 6개씩 순환 확인합니다.',
                "scope":"CoinGecko 시총 순 조회 페이지 범위. 시총 USD 1M 이상, 7일 +100% 이상 또는 -50% 이하, Ethereum/BSC 주소 매핑. 시총은 자산 전체 값입니다."}
        if not errors:self.g.store.put_cache("detector:discovery",result)
        return result

    @validated("CoinGecko")
    def venues(self,asset):
        body=self.g.get("CoinGecko",f"https://api.coingecko.com/api/v3/coins/{asset['id']}/tickers",{"page":1,"order":"volume_desc"},ttl=6*3600)
        result=[]
        for row in body.get("tickers",[]):
            venue=VENUES.get((row.get("market") or {}).get("identifier"))
            base=str(row.get("base",""));quote=str(row.get("target",""))
            try:fresh=0<=time.time()-datetime.fromisoformat(row["last_traded_at"].replace("Z","+00:00")).timestamp()<=86400
            except (KeyError,TypeError,ValueError):fresh=False
            if venue and base.upper()==asset["symbol"] and (quote=="USDT" or venue=="Upbit" and quote=="KRW") and fresh and not row.get("is_anomaly") and not row.get("is_stale"):
                result.append({"venue":venue,"base":base,"quote":quote,"volume_usd":(row.get("converted_volume") or {}).get("usd"),"observed_trade_at":row['last_traded_at'],"url":row.get("trade_url"),"identity":"CoinGecko asset-specific ticker; exact base symbol; exchange active-market check"})
        result.sort(key=lambda r:float(r["volume_usd"] or 0),reverse=True)
        return result

    @validated("CEX spot")
    def candles(self,venue,*,start=None,end=None,limit=200):
        name,base=venue["venue"],venue["base"]
        symbol=base+"USDT";now=time.time();kind="standard"
        if name=="Gate":
            symbol=base+"_USDT"
            meta=self.g.get(name,f"https://api.gateio.ws/api/v4/spot/currency_pairs/{symbol}",ttl=3600)
            if meta.get("trade_status")!="tradable" or meta.get("base")!=base or meta.get("quote")!="USDT":raise SourceError(name,"INACTIVE_OR_WRONG_MARKET")
            url="https://api.gateio.ws/api/v4/spot/candlesticks";params={"currency_pair":symbol,"interval":"1h","limit":200};kind="gate"
        elif name in ("MEXC","WEEX","Binance"):
            host={"MEXC":"https://api.mexc.com","WEEX":"https://api-spot.weex.com","Binance":"https://api.binance.com"}[name]
            meta=self.g.get(name,host+"/api/v3/exchangeInfo",{"symbol":symbol},ttl=3600)
            items=[r for r in meta.get("symbols",[]) if r.get("symbol")==symbol and r.get("baseAsset")==base and r.get("quoteAsset")=="USDT"]
            if not items or str(items[0].get("status")) not in ("1","TRADING") or items[0].get("isSpotTradingAllowed") is False or items[0].get("enableTrade") is False:raise SourceError(name,"INACTIVE_OR_WRONG_MARKET")
            url=host+("/api/v3/market/historyKlines" if name=="WEEX" else "/api/v3/klines")
            params={"symbol":symbol,"interval":"60m" if name=="MEXC" else "1h","limit":100 if name=="WEEX" else 200}
        elif name=="Bybit":
            meta=self.g.get(name,"https://api.bybit.com/v5/market/instruments-info",{"category":"spot","symbol":symbol},ttl=3600)
            items=meta.get("result",{}).get("list",[])
            if not any(r.get("symbol")==symbol and r.get("baseCoin")==base and r.get("status")=="Trading" for r in items):raise SourceError(name,"INACTIVE_OR_WRONG_MARKET")
            url="https://api.bybit.com/v5/market/kline";params={"category":"spot","symbol":symbol,"interval":"60","limit":200};kind="bybit"
        elif name=="OKX":
            symbol=base+'-USDT'
            meta=self.g.get(name,'https://www.okx.com/api/v5/public/instruments',{'instType':'SPOT','instId':symbol},ttl=3600)
            if meta.get('code')!='0' or not any(r.get('instId')==symbol and r.get('baseCcy')==base and r.get('state')=='live' for r in meta.get('data',[])):raise SourceError(name,'INACTIVE_OR_WRONG_MARKET')
            url='https://www.okx.com/api/v5/market/candles';params={'instId':symbol,'bar':'1H','limit':200};kind='okx'
        elif name=="Upbit":
            symbol='KRW-'+base
            meta=self.g.get(name,'https://api.upbit.com/v1/market/all',{'is_details':'true'},ttl=3600)
            if not any(r.get('market')==symbol for r in meta):raise SourceError(name,'INACTIVE_OR_WRONG_MARKET')
            url='https://api.upbit.com/v1/candles/minutes/60';params={'market':symbol,'count':200};kind='upbit'
        elif name=="KuCoin":
            symbol=base+"-USDT"
            meta=self.g.get(name,"https://api.kucoin.com/api/v2/symbols",{"symbol":symbol},ttl=3600)
            if not any(r.get("symbol")==symbol and r.get("baseCurrency")==base and r.get("enableTrading") for r in meta.get("data",[])):raise SourceError(name,"INACTIVE_OR_WRONG_MARKET")
            url="https://api.kucoin.com/api/v1/market/candles";params={"symbol":symbol,"type":"1hour","startAt":int(now)-200*3600,"endAt":int(now)};kind="kucoin"
        else:raise SourceError(name,"NO_DOCUMENTED_ADAPTER")
        historical=start is not None and end is not None
        if historical:
            if not 0<=start<end<=now or end-start>1000*3600:raise SourceError(name,'INVALID_HISTORY_WINDOW')
            if kind=='gate':params={'currency_pair':symbol,'interval':'1h','from':int(start),'to':int(end)-1}
            elif kind=='bybit':params.update(start=int(start*1000),end=int(end*1000)-1,limit=min(1000,limit))
            elif kind=='kucoin':params.update(startAt=int(start),endAt=int(end)-1)
            elif kind=='upbit':params.update(to=datetime.fromtimestamp(end,timezone.utc).isoformat(),count=200)
            elif kind=='okx':
                url='https://www.okx.com/api/v5/market/history-candles';params.update(after=str(int(end*1000)),before=str(int(start*1000)-1),limit=100)
            else:params.update(startTime=int(start*1000),endTime=int(end*1000)-1,limit=min(100 if name=='WEEX' else 1000,limit))
        body=self.g.get(name,url,params,ttl=86400 if historical else 180)
        try:
            rows=body.get("result",{}).get("list",[]) if kind=="bybit" else body.get("data",[]) if kind in ("kucoin","okx") else body
            bars=normalize_candles(rows,kind,now)
            if historical:bars=[r for r in bars if start<=r['time'] and r['time']+3600<=end]
        except (KeyError,TypeError,ValueError,IndexError):raise SourceError(name,"INVALID_CANDLES") from None
        if not bars:raise SourceError(name,"NO_CLOSED_CANDLES")
        gaps=sum((b["time"]-a["time"])//3600-1 for a,b in zip(bars,bars[1:]))
        return {"candles":bars,"source":name,"symbol":symbol,"quote":"KRW" if kind=='upbit' else "USDT","url":url,"as_of":now,"gaps":gaps,"from":bars[0]["time"],"to":bars[-1]["time"]+3600,
                "scope":"단일 거래소 현물. 시간당 실제 quote/base 거래량으로 VWAP를 계산하며 종가 시간 평균은 TWAP 근사입니다. USDT 가격은 USD와 구분합니다."}

    @validated("Bybit")
    def derivatives(self,asset,*,start=None,end=None):
        symbol=asset["symbol"]+"USDT"
        meta=self.g.get("Bybit","https://api.bybit.com/v5/market/instruments-info",{"category":"linear","symbol":symbol},ttl=86400)
        items=meta.get("result",{}).get("list",[])
        instrument=next((r for r in items if r.get("symbol")==symbol and r.get("baseCoin")==asset["symbol"] and r.get("quoteCoin")=="USDT" and r.get("status")=="Trading" and r.get("contractType")=="LinearPerpetual"),None)
        if not instrument:raise SourceError("Bybit","NO_MATCHING_LINEAR_PERPETUAL")
        points=[];payments=[];errors=[];basis=None
        try:
            raw=[];cursor=None;seen=set();historical=start is not None and end is not None
            for _ in range(9 if historical else 1):
                params={"category":"linear","symbol":symbol,"intervalTime":"1h","limit":200}
                if historical:params.update(startTime=int(start*1000),endTime=int(end*1000))
                if cursor:params['cursor']=cursor
                oi=self.g.get("Bybit","https://api.bybit.com/v5/market/open-interest",params,ttl=86400 if historical else 180)
                if oi.get("retCode")!=0:raise ValueError("OI provider error")
                raw.extend(oi['result']['list']);cursor=oi['result'].get('nextPageCursor')
                if not cursor:break
                if cursor in seen:raise ValueError('repeated OI page')
                seen.add(cursor)
            basis="singleOpenInterest" if raw and all(r.get("singleOpenInterest") is not None for r in raw) else "openInterest"
            points=sorted([{"time":int(r["timestamp"])/1000,"value":numeric(r[basis])} for r in raw],key=lambda r:r["time"])
            if len({p['time'] for p in points})!=len(points) or any(p["value"]<0 or p['time']>time.time()+2 for p in points):raise ValueError("invalid OI series")
        except (SourceError,KeyError,TypeError,ValueError,AttributeError):
            points=[];errors.append({'source':'Bybit OI','code':'OI_UNAVAILABLE'})
        try:
            raw=[];until=end;historical=start is not None and end is not None
            for _ in range(9 if historical else 1):
                params={"category":"linear","symbol":symbol,"limit":200}
                if historical:params.update(startTime=int(start*1000),endTime=int(until*1000))
                funding=self.g.get("Bybit","https://api.bybit.com/v5/market/funding/history",params,ttl=86400 if historical else 180)
                if funding.get("retCode")!=0:raise ValueError("funding provider error")
                page=funding['result']['list'];raw.extend(page)
                if not historical or len(page)<200:break
                earliest=min(int(r['fundingRateTimestamp'])/1000 for r in page)
                if earliest<=start or earliest>=until:break
                until=earliest-.001
            payments=sorted([{"time":int(r["fundingRateTimestamp"])/1000,"rate":numeric(r["fundingRate"]),"interval_hours":None} for r in raw],key=lambda r:r["time"])
            if len({p['time'] for p in payments})!=len(payments) or any(p['time']>time.time()+2 for p in payments):raise ValueError("invalid funding series")
            for i in range(3,len(payments)):
                gaps=[payments[j]["time"]-payments[j-1]["time"] for j in range(i-2,i+1)]
                if min(gaps)>0 and len(set(gaps))==1:payments[i]["interval_hours"]=gaps[0]/3600
        except (SourceError,KeyError,TypeError,ValueError,AttributeError):
            payments=[];errors.append({'source':'Bybit funding','code':'FUNDING_UNAVAILABLE'})
        return {"oi":points,"funding":payments,"source":"Bybit","symbol":symbol,"oi_basis":basis,"oi_unit":asset["symbol"],"as_of":time.time(),
                "errors":errors,
                "scope":"단일 거래소 동일 USDT 무기한 선물. OI는 코인 수량이며 명목 USD와 구분합니다. 펀딩 주기는 해당 시점 이전 3회 동일 간격으로만 추정합니다.",
                "url":"https://bybit-exchange.github.io/docs/v5/market/open-interest"}
