"""Versioned public-market tapes and case provenance. Labels never assert a crime."""
import hashlib
import json
import time
from datetime import datetime,timezone

from app.storage import dump
from app.detector.providers import ADDRESS,CHAINS,SourceError


class PatternStore:
    def __init__(self,base):
        self.base=base
        with base.connection() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS pattern_tapes(asset_id TEXT PRIMARY KEY,fetched REAL NOT NULL,body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pattern_versions(id TEXT PRIMARY KEY,created REAL NOT NULL,body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pattern_cases(id TEXT PRIMARY KEY,version_id TEXT NOT NULL,asset_id TEXT NOT NULL,label TEXT NOT NULL,known_at REAL NOT NULL,body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS pattern_case_version ON pattern_cases(version_id,label);
            CREATE TABLE IF NOT EXISTS pattern_control(id INTEGER PRIMARY KEY CHECK(id=1),lease_until REAL NOT NULL DEFAULT 0,next_due REAL NOT NULL DEFAULT 0,body TEXT NOT NULL DEFAULT '{}');
            INSERT OR IGNORE INTO pattern_control(id) VALUES(1);
            ''')

    def status(self):
        with self.base.connection() as db:row=db.execute('SELECT * FROM pattern_control').fetchone()
        return {**json.loads(row['body']),'building':row['lease_until']>time.time(),'next_due':row['next_due']}

    def claim(self):
        now=time.time()
        with self.base.connection() as db:return db.execute('UPDATE pattern_control SET lease_until=? WHERE id=1 AND lease_until<=? AND next_due<=?',(now+1800,now,now)).rowcount>0

    def request(self):
        with self.base.connection() as db:db.execute('UPDATE pattern_control SET next_due=0 WHERE id=1')

    def progress(self,message):
        with self.base.connection() as db:db.execute('UPDATE pattern_control SET body=?,lease_until=? WHERE id=1',(dump({'progress':message}),time.time()+1800))

    def finish(self,body,delay=86400):
        with self.base.connection() as db:db.execute('UPDATE pattern_control SET body=?,lease_until=0,next_due=? WHERE id=1',(dump(body),time.time()+delay))

    def tape(self,identifier,ttl=86400):
        with self.base.connection() as db:row=db.execute('SELECT body FROM pattern_tapes WHERE asset_id=? AND fetched>=?',(identifier,time.time()-ttl)).fetchone()
        return json.loads(row[0]) if row else None

    def tapes(self):
        with self.base.connection() as db:return [json.loads(row[0]) for row in db.execute('SELECT body FROM pattern_tapes ORDER BY asset_id')]

    def put_tape(self,value):
        with self.base.connection() as db:db.execute('INSERT OR REPLACE INTO pattern_tapes VALUES(?,?,?)',(value['asset']['id'],value.get('fetched_at',time.time()),dump(value)))

    def save(self,version,cases):
        with self.base.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO pattern_versions VALUES(?,?,?)',(version['id'],time.time(),dump(version)))
            for case in cases:
                key=version['id']+':'+case['id']
                db.execute('INSERT OR IGNORE INTO pattern_cases VALUES(?,?,?,?,?,?)',(key,version['id'],case['asset_id'],case['label'],case['known_at'],dump(case)))
            return json.loads(db.execute('SELECT body FROM pattern_versions WHERE id=?',(version['id'],)).fetchone()[0])

    def latest(self):
        with self.base.connection() as db:row=db.execute('SELECT body FROM pattern_versions ORDER BY created DESC,rowid DESC LIMIT 1').fetchone()
        return json.loads(row[0]) if row else None

    def cases(self,version=None,include_frames=False):
        latest=self.latest()
        if not latest:return []
        with self.base.connection() as db:rows=db.execute('SELECT body FROM pattern_cases WHERE version_id=? ORDER BY known_at DESC',(version or latest['id'],)).fetchall()
        result=[json.loads(row[0]) for row in rows]
        if not include_frames:
            for case in result:
                case.pop('frames',None)
                for phase in case.get('phases',[]):phase.pop('frames',None)
        return result


CONTROL_IDS=['chainlink','uniswap','aave','pepe','shiba-inu','ethena','pendle','worldcoin-wld','arbitrum','optimism','floki','ondo-finance']


def research_universe(providers,radar_store,maximum=30):
    """Selection is disclosed and is independent of the later event labels."""
    platform_rows=providers.g.get('CoinGecko','https://api.coingecko.com/api/v3/coins/list',{'include_platform':'true'},ttl=86400)
    by_id={r['id']:r for r in platform_rows};markets={}
    with radar_store.base.connection() as db:rows=db.execute("SELECT body FROM radar_cache WHERE key LIKE 'https://api.coingecko.com/api/v3/coins/markets%'").fetchall()
    for row in rows:
        data=json.loads(row[0])
        if isinstance(data,list):
            for item in data:markets[item['id']]=item
    def convert(identifier,reason):
        coin=by_id.get(identifier);market=markets.get(identifier)
        if not coin or not market or (market.get('market_cap') or 0)<1e6:return None
        contracts={str(cid):a.lower() for key,a in (coin.get('platforms') or {}).items() if (cid:=CHAINS.get(key)) and isinstance(a,str) and ADDRESS.fullmatch(a)}
        if not contracts:return None
        return {'id':identifier,'name':coin['name'],'symbol':coin['symbol'].upper(),'contracts':contracts,'market_cap_usd':market['market_cap'],
                'weekly_change_pct':market.get('price_change_percentage_7d_in_currency'),'price_usd':market.get('current_price'),
                'selection_reason':reason,'market_cap_scope':'수집 당시 글로벌 자산 시총. 과거 사건 당시 시총을 확인한 값은 아닙니다.',
                'identity_source':'CoinGecko asset ID + platform mapping + asset-specific CEX ticker','url':'https://www.coingecko.com/en/coins/'+identifier}
    selected=[];seen=set()
    def add(identifier,reason):
        value=convert(identifier,reason)
        if value and identifier not in seen:selected.append(value);seen.add(identifier)
    for identifier in CONTROL_IDS:add(identifier,'유동성 있는 비교 자산. 정상/사건 라벨은 이후 같은 기준으로 계산')
    named=[c['id'] for c in platform_rows if c['symbol'].lower() in ('siren','aria','iris')]
    for identifier in named:add(identifier,'사용자가 언급한 심볼의 검증 가능한 ETH/BSC 매핑. 범죄 라벨 없음')
    for asset in radar_store.assets():add(asset['id'],'기존 관찰 대상. 사건 라벨 없음')
    ordered=sorted(markets.values(),key=lambda r:abs(r.get('price_change_percentage_7d_in_currency') or 0),reverse=True)
    for row in ordered:
        if len(selected)>=maximum:break
        if (row.get('total_volume') or 0)>=100000:add(row['id'],'주간 변동폭 후보. 사건 라벨은 과거 시계열로 별도 계산')
    return selected[:maximum]


def collect_tape(providers,asset,days=60,stopped=lambda:False):
    end=int(time.time())//3600*3600;start=end-days*86400
    venues=providers.venues(asset);errors=[]
    # One venue per asset throughout the tape; no synthetic stitching of prices.
    for venue in venues[:3]:
        if stopped():raise SourceError('pattern corpus','STOPPED')
        name=venue['venue'];chunk=96 if name in ('WEEX','OKX') else 192 if name=='Upbit' else 480 if name=='MEXC' else 600
        candles={};source=None;failed=0
        for high in range(end,start,-chunk*3600):
            if stopped():raise SourceError('pattern corpus','STOPPED')
            low=max(start,high-chunk*3600)
            try:
                data=providers.candles(venue,start=low,end=high,limit=1000);source=data
                for bar in data['candles']:
                    if bar['time'] in candles and candles[bar['time']]!=bar:raise ValueError('conflicting historical bar')
                    candles[bar['time']]=bar
            except SourceError as exc:
                failed+=1;errors.append({'source':exc.source,'code':exc.code,'from':low,'to':high})
                if not candles and failed>=2:break
        bars=sorted(candles.values(),key=lambda r:r['time'])
        if len(bars)<96:continue
        derivative={'oi':[],'funding':[]}
        try:derivative=providers.derivatives(asset,start=start,end=end)
        except SourceError as exc:errors.append({'source':exc.source,'code':exc.code})
        body={'asset':asset,'candles':bars,'derivatives':derivative,'source':source['source'],'symbol':source['symbol'],'quote':source['quote'],'source_url':source['url'],
              'requested_start':start,'requested_end':end,'fetched_at':time.time(),'observed_start':bars[0]['time'],'observed_end':bars[-1]['time']+3600,
              'coverage_hours':len(bars),'requested_hours':days*24,'errors':errors,'scope':'공개 CEX 실제 완료 1h 캔들. 빈 시간과 상장 전 자료를 합성하지 않았습니다.'}
        body['sha256']=hashlib.sha256(dump({'candles':bars,'derivatives':derivative}).encode()).hexdigest()
        return body
    raise SourceError('pattern corpus','NO_SUFFICIENT_VERIFIED_HISTORY')
