"""Outcome-defined market episodes with explicit label availability and controls."""
import hashlib
import math

from app.detector.engine import features_at

POLICY={'version':'market-sequence-v3-calendar-controls','rise_lookback_hours':24,'rise_pct':50,'fall_horizon_hours':48,'fall_pct':-30,'control_confirmation_hours':84,
        'episode_gap_hours':72,'sequence_hours':12,'control_stride_hours':336,'control_sampling':'fixed UTC 14-day grid; asset ID hash determines phase, independent of future tape length'}
PROFILES={
    'market':{'price_return_4h_pct':(2,5),'volume_ratio_4h':(2,.35),'distance_vwap_pct':(1,3)},
    'market_derivatives':{'price_return_4h_pct':(2,5),'volume_ratio_4h':(2,.35),'distance_vwap_pct':(1,3),'oi_change_4h_pct':(2,5),'funding_8h_bps':(1,3)},
}


def split_for(asset_id):
    return 'asset-held-out'


def sequence(frames,end,length=12):
    if end<length-1:return None
    result=frames[end-length+1:end+1]
    if len(result)!=length or any(b['time']-a['time']!=3600 for a,b in zip(result,result[1:])):return None
    return result


def available(frames,profile):
    return bool(frames) and len(frames)==12 and all(b['time']-a['time']==3600 for a,b in zip(frames,frames[1:])) and all(all(row['values'].get(key) is not None and math.isfinite(row['values'][key]) for key in PROFILES[profile]) for row in frames)


def feature_frames(candles,derivatives):
    return [{**features_at(candles,derivatives.get('oi',[]),derivatives.get('funding',[]),i),'price':bar['close']} for i,bar in enumerate(candles)]


def extract_cases(tape,policy=None):
    policy=policy or POLICY;bars=tape['candles'];frames=feature_frames(bars,tape['derivatives']);n=len(bars)
    asset=tape['asset'];events=[];control=[];last_peak=-1000;gaps=[0]*n
    for i in range(1,n):gaps[i]=gaps[i-1]+int(bars[i]['time']-bars[i-1]['time']!=3600)
    def clean(low,high):return 0<=low<=high<n and gaps[low]==gaps[high]
    common={'asset_id':asset['id'],'symbol':asset['symbol'],'name':asset['name'],'contracts':asset.get('contracts',{}),'source':tape['source'],'pair':tape['symbol'],
            'quote':tape['quote'],'source_url':tape['source_url'],'data_sha256':tape['sha256'],'split':split_for(asset['id']),
            'legal_classification':'미판단. 시장 가격 사건의 기계적 분류이며 범죄·조작 라벨이 아닙니다.'}
    horizon=policy['fall_horizon_hours'];lookback=policy['rise_lookback_hours']
    for i in range(max(40,lookback),n-horizon):
        if i-last_peak<policy['episode_gap_hours'] or not clean(i-lookback,i+horizon):continue
        price=bars[i]['close'];trough=min(range(i-lookback,i),key=lambda j:bars[j]['close'])
        rise=(price/bars[trough]['close']-1)*100
        if rise<policy['rise_pct'] or price<max(row['close'] for row in bars[i-6:i+7]):continue
        bottom=min(range(i+1,i+horizon+1),key=lambda j:bars[j]['close'])
        fall=(bars[bottom]['close']/price-1)*100
        if fall>policy['fall_pct']:continue
        phases=[]
        for end in sorted(set([i-12,i-8,i-4,i,max(trough+2,i-16)])):
            if end<trough+1 or end>i:continue
            seq=sequence(frames,end,policy['sequence_hours'])
            if available(seq,'market'):
                phases.append({'cutoff':frames[end]['time'],'hours_to_observed_peak':i-end,'frames':seq})
        peak_time=frames[i]['time'];last_peak=i
        identifier='event-'+hashlib.sha256(f"{asset['id']}:{peak_time}:{policy['version']}".encode()).hexdigest()[:20]
        events.append({**common,'id':identifier,'label':'market_episode','label_definition':f"이전 {lookback}h 저점 대비 +{policy['rise_pct']}% 이상, 이후 {horizon}h 안에 -{abs(policy['fall_pct'])}% 이하인 국소 종가 고점",
                       'trough_time':frames[trough]['time'],'peak_time':peak_time,'drop_time':frames[bottom]['time'],'known_at':frames[i+horizon]['time'],
                       'rise_pct':rise,'fall_pct':fall,'peak_price':price,'trough_price':bars[trough]['close'],'bottom_price':bars[bottom]['close'],
                       'phases':phases,'data_start':bars[0]['time'],'data_end':frames[-1]['time']})
    # A control is a non-event observation window, never a claim that the asset is safe.
    candidates=[]
    # Excluding a nearby future episode needs up to 12h before its trough,
    # 24h trough-to-peak and 48h outcome: 84h, not merely the event's 48h.
    control_horizon=policy['control_confirmation_hours']
    stride=policy['control_stride_hours'];phase=int(hashlib.sha256(asset['id'].encode()).hexdigest()[:8],16)%stride
    for i in range(48,n-control_horizon):
        if (frames[i]['time']//3600)%stride!=phase:continue
        if not clean(i-39,i+control_horizon):continue
        cutoff=frames[i]['time']
        if any(e['trough_time']-12*3600<=cutoff<=e['peak_time']+policy['episode_gap_hours']*3600 for e in events):continue
        seq=sequence(frames,i,policy['sequence_hours'])
        if available(seq,'market'):candidates.append((i,seq))
    for i,seq in candidates:
        cutoff=frames[i]['time'];identifier='control-'+hashlib.sha256(f"{asset['id']}:{cutoff}:{policy['version']}".encode()).hexdigest()[:20]
        control.append({**common,'id':identifier,'label':'comparison_window','label_definition':'확보한 전체 미래 관측 범위에서 정의한 시장 사건 구간에 해당하지 않는 비교 시점. 정상 코인 라벨이 아닙니다.',
                        'cutoff':cutoff,'known_at':frames[i+control_horizon]['time'],'frames':seq,'data_start':bars[0]['time'],'data_end':frames[-1]['time']})
    return events+control
