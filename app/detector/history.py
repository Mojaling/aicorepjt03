"""Optional The Graph v4 historical TVL. Never mix this valuation with DexScreener."""
import re
import time
from decimal import Decimal,InvalidOperation
import requests
from app.detector.dex import MANAGERS

QUERY='''query History($pool:ID!,$manager:ID!,$before:Int!,$after:Int!,$at:Block_height){
 _meta(block:$at){block{number hash} hasIndexingErrors}
 poolManager(id:$manager,block:$at){id}
 pool(id:$pool,block:$at){id createdAtBlockNumber token0{id} token1{id}
  poolHourData(first:168,orderBy:periodStartUnix,orderDirection:desc,
   where:{periodStartUnix_lt:$before,periodStartUnix_gte:$after}){periodStartUnix tvlUSD volumeUSD}
 }
}'''

SNAPSHOT_QUERY='''query History($pool:ID!,$filter:String!,$manager:ID!,$before:String!,$after:String!,$reference:String!,$at:Block_height){
 _meta(block:$at){block{number hash} hasIndexingErrors}
 poolManager(id:$manager,block:$at){id}
 pool(id:$pool,block:$at){id createdAtBlockNumber token0{id} token1{id} fee tickSpacing hooks}
 points:poolSnapshots(first:168,block:$at,orderBy:timestamp,orderDirection:desc,
  where:{pool:$filter,timestamp_lte:$before,timestamp_gte:$after}){timestamp blockNumber tvlUSD volumeUSD}
 reference:poolSnapshots(first:1,block:$at,orderBy:timestamp,orderDirection:desc,
  where:{pool:$filter,timestamp_lte:$reference}){timestamp blockNumber tvlUSD volumeUSD}
}'''


def parse_snapshots(data,chain_id,address,pool_id,block,now):
    # Reuse all chain, identity and indexer checks without inventing hourly bars.
    pool=data['pool'];saved=pool.get('poolHourData');pool['poolHourData']=[]
    result=parse_history(data,chain_id,address,pool_id,block,now)
    if saved is None:pool.pop('poolHourData')
    else:pool['poolHourData']=saved
    points=[]
    for row in data['points']:
        stamp=int(row['timestamp']);number=int(row['blockNumber'])
        if not now-8*86400<=stamp<=block['timestamp'] or not 0<=number<=block['number']:raise ValueError('snapshot bounds')
        points.append({'time':stamp,'block':number,'tvl_usd':str(positive(row['tvlUSD']))})
    points.sort(key=lambda r:(r['time'],r['block']))
    comparisons=[]
    if points and 0<=now-points[-1]['time']<=26*3600 and data.get('reference'):
        latest=points[-1];old=data['reference'][0];previous_time=int(old['timestamp']);previous=positive(old['tvlUSD'])
        age=latest['time']-previous_time
        if previous>0 and 22*3600<=age<=26*3600 and 0<=int(old['blockNumber'])<=block['number']:
            comparisons=[{'pool':pool_id,'previous_time':previous_time,'current_time':latest['time'],'previous':str(previous),'current':latest['tvl_usd'],
                          'change_pct':float((Decimal(latest['tvl_usd'])/previous-1)*100),'elapsed_seconds':age,'source':'The Graph 동일 PoolSnapshot.tvlUSD'}]
    result.update(points=points,hours=[],comparisons=comparisons,pool_key={'currency0':pool['token0']['id'].lower(),'currency1':pool['token1']['id'].lower(),'fee':int(pool['fee']),'tick_spacing':int(pool['tickSpacing']),'hooks':pool['hooks'].lower()},
                  latest_point_time=points[-1]['time'] if points else None,
                  scope='동일 배포·동일 풀의 실제 TVL 스냅샷. 이 배포는 관측상 일별 간격이며 최신 점은 최대 26시간 지연될 수 있습니다. 실제 간격 22~26시간끼리만 비교하고 각 시각을 표시합니다. RPC 블록 해시·PoolManager·토큰을 대조하며 가격 변화도 TVL에 영향을 줍니다.')
    return result


def positive(value):
    result=Decimal(str(value))
    if not result.is_finite() or result<0 or result>Decimal('1e100'):raise ValueError('TVL value')
    return result


def parse_history(data,chain_id,address,pool_id,block,now):
    meta=data['_meta'];pool=data['pool']
    if meta['hasIndexingErrors'] is not False:raise ValueError('indexing errors')
    reported_hash=meta['block']['hash']
    pinned=reported_hash is None and data.get('_queried_block_hash')==block['hash']
    if int(meta['block']['number'])!=block['number'] or not (pinned or str(reported_hash).lower()==block['hash']):raise ValueError('chain anchor')
    if not 0<=now-block['timestamp']<=1800:raise ValueError('indexer lag')
    if data['poolManager']['id'].lower()!=MANAGERS[chain_id] or pool['id'].lower()!=pool_id or address not in [pool['token0']['id'].lower(),pool['token1']['id'].lower()]:raise ValueError('pool identity')
    points=[]
    for row in pool['poolHourData']:
        start=int(row['periodStartUnix']);tvl=positive(row['tvlUSD']);volume=positive(row['volumeUSD'])
        if start%3600 or not now-8*86400<=start or start+3600>block['timestamp']:raise ValueError('incomplete/future hour')
        points.append({'time':start+3600,'tvl_usd':str(tvl),'volume_usd':str(volume)})
    points.sort(key=lambda row:row['time'])
    if len({r['time'] for r in points})!=len(points):raise ValueError('duplicate hours')
    comparisons=[]
    if points and 0<=now-points[-1]['time']<=7200:
        latest=points[-1];previous=next((r for r in points if r['time']==latest['time']-86400),None)
        if previous and Decimal(previous['tvl_usd'])>0:
            comparisons.append({'pool':pool_id,'previous_time':previous['time'],'current_time':latest['time'],
                                'previous':previous['tvl_usd'],'current':latest['tvl_usd'],
                                'change_pct':float((Decimal(latest['tvl_usd'])/Decimal(previous['tvl_usd'])-1)*100),
                                'source':'The Graph 同一 Uniswap v4 poolHourData.tvlUSD'.replace('同一','동일')})
    creation=int(pool['createdAtBlockNumber'])
    if not 0<=creation<=block['number']:raise ValueError('creation block')
    return {'state':'조회 완료','source':'The Graph Uniswap v4 subgraph','as_of':now,'chain_id':chain_id,'pool':pool_id,
            'indexed_block':block,'initialization_block':creation,'hours':points,'comparisons':comparisons,
            'scope':'동일 배포·동일 풀의 완료한 시간별 파생 USD TVL. RPC 블록 해시·PoolManager·토큰 주소를 대조합니다. 가격 변동도 USD TVL에 영향을 줍니다.'}


class GraphHistory:
    def __init__(self,settings,store):self.settings,self.store=settings,store

    def fetch(self,chain_id,address,pools,rpc,observation):
        deployment=self.settings.graph_v4_subgraph_id if chain_id==1 else self.settings.graph_bsc_v4_subgraph_id
        if not self.settings.graph_api_key.get_secret_value():return {'state':'GRAPH_NOT_CONFIGURED','scope':'선택 연동 키 없음. 저장한 동일 풀 이력 비교는 계속합니다.'}
        if not deployment or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{40,60}',deployment):return {'state':'SUBGRAPH_NOT_CONFIGURED_FOR_CHAIN'}
        pool=next((p for p in pools if p['dex']=='uniswap' and p['pool_identifier_type']=='pool_id' and 'v4' in p.get('labels',[])),None)
        if not pool:return {'state':'NO_SUPPORTED_HISTORY_POOL'}
        pid=pool['pool_address'];key=f'graph-history:{chain_id}:{deployment}:{pid}'
        cached=self.store.cache(key,900)
        if cached:return cached
        url='https://gateway.thegraph.com/api/subgraphs/id/'+deployment
        snapshot=deployment=='8B2wKxnkciCTc5HSgsAojF6vhKn6wxQ1nVecYzMge1hA'
        variables={'pool':pid,'manager':MANAGERS[chain_id],'before':observation['block']['timestamp']//3600*3600,'after':observation['block']['timestamp']-7*86400,'at':None}
        if snapshot:variables.update(filter=pid,before=str(observation['block']['timestamp']),after=str(observation['block']['timestamp']-7*86400),reference=str(observation['block']['timestamp']-86400))
        def request():
            if not self.store.reserve('The Graph',1,80000,monthly=True):raise ValueError('local quota')
            response=requests.post(url,json={'query':SNAPSHOT_QUERY if snapshot else QUERY,'variables':variables},headers={'Authorization':'Bearer '+self.settings.graph_api_key.get_secret_value()},timeout=(3.05,12),allow_redirects=False)
            if response.status_code!=200:raise ValueError('provider HTTP error')
            body=response.json()
            if body.get('errors') or not body.get('data'):raise ValueError('GraphQL response')
            return body['data']
        stage='GRAPHQL'
        try:
            data=request();number=int(data['_meta']['block']['number'])
            stage='RPC_ANCHOR';latest_anchor=rpc.block(number)
            if not latest_anchor.ok or str(data['_meta']['block']['hash']).lower()!=latest_anchor.data['hash']:raise ValueError('chain anchor')
            number=min(number,observation['block']['number'])
            anchor=latest_anchor if number==latest_anchor.data['number'] else rpc.block(number)
            if not anchor.ok:raise ValueError('RPC anchor unavailable')
            variables['at']={'hash':anchor.data['hash']}
            if snapshot and data.get('points'):
                variables['reference']=str(max(int(r['timestamp']) for r in data['points'])-22*3600)
            stage='GRAPHQL_PINNED';data=request();data['_queried_block_hash']=anchor.data['hash']
            stage='HISTORY_VALIDATION';result=(parse_snapshots if snapshot else parse_history)(data,chain_id,address,pid,anchor.data,time.time())
            result['subgraph_id']=deployment;self.store.put_cache(key,result)
            return result
        except (requests.RequestException,ValueError,TypeError,KeyError,AttributeError,InvalidOperation) as exc:
            known={'indexing errors','chain anchor','indexer lag','pool identity','incomplete/future hour','duplicate hours','creation block','snapshot bounds','GraphQL response','provider HTTP error','RPC anchor unavailable'}
            return {'state':'HISTORY_UNAVAILABLE_OR_UNVERIFIED','error_stage':stage,'validation_reason':str(exc) if str(exc) in known else 'DATA_INVALID',
                    'scope':'인증·스키마·인덱서 지연·체인 해시 대조 중 하나를 확인하지 못했습니다. 과거 TVL을 추정하지 않습니다.'}
