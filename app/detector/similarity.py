"""Causal, calibrated multivariate sequence matching. Scores are not probabilities."""
import math
import numpy as np
from statistics import median

from app.detector.cases import PROFILES,available

MODEL_POLICY={'version':'causal-sequence-v3-contrastive','sequence_hours':12,'min_events':3,'min_event_assets':2,'min_controls':12,'min_control_assets':3,
              'calibration_quantile':.95,'minimum_score':65.,'calibration':'95th percentile of event-minus-control similarity; both neighbours exclude calibration asset','fit_bucket_seconds':86400,
              'distance':'weighted robust normalized 70% level + 30% first-difference absolute distance'}


def transform(key,value):return math.log1p(max(0,value)) if key=='volume_ratio_4h' else value


def quantile(values,p):
    rows=sorted(values)
    if not rows:return None
    position=(len(rows)-1)*p;low=int(position);fraction=position-low
    return rows[low]*(1-fraction)+rows[min(low+1,len(rows)-1)]*fraction


class SequenceModel:
    def __init__(self,cases,cutoff,profile='market'):
        self.cutoff,self.profile=cutoff,profile;self.keys=list(PROFILES[profile]);self.references=[];self.controls=[];self.threshold=None;self.margin_threshold=None;self._matrices={}
        reference_events=[c for c in cases if c['label']=='market_episode' and c['split']=='reference' and c['known_at']<=cutoff]
        comparison=[c for c in cases if c['label']=='comparison_window' and c['split']=='reference' and c['known_at']<=cutoff and available(c['frames'],profile)]
        for case in sorted(reference_events,key=lambda c:c['known_at'],reverse=True)[:80]:
            for phase in case['phases']:
                if available(phase['frames'],profile):self.references.append({'case':case,'phase':phase,'frames':phase['frames']})
        for case in sorted(comparison,key=lambda c:c['known_at'],reverse=True)[:256]:self.controls.append({'case':case,'frames':case['frames']})
        events={r['case']['id'] for r in self.references};assets={r['case']['asset_id'] for r in self.references};control_assets={r['case']['asset_id'] for r in self.controls}
        self.support={'reference_events':len(events),'reference_assets':len(assets),'reference_phases':len(self.references),'calibration_windows':len(self.controls),'calibration_assets':len(control_assets),'fit_cutoff':cutoff}
        self.ready=len(events)>=MODEL_POLICY['min_events'] and len(assets)>=MODEL_POLICY['min_event_assets'] and len(self.controls)>=MODEL_POLICY['min_controls'] and len(control_assets)>=MODEL_POLICY['min_control_assets']
        self.scales={}
        for key in self.keys:
            values=[transform(key,f['values'][key]) for row in self.references+self.controls for f in row['frames']]
            center=median(values) if values else 0;mad=median(abs(v-center) for v in values) if values else 0
            self.scales[key]=max(PROFILES[profile][key][1],mad*1.4826)
        for row in self.references+self.controls:row['vector']=self.encode(row['frames'])
        if self.ready:
            scores=[]
            for row in self.controls:
                found=self.best(row['vector'],self.references,row['case']['asset_id'])
                counter=self.best(row['vector'],self.controls,row['case']['asset_id'])
                if found and counter:scores.append(found[0]-counter[0])
            if len(scores)<MODEL_POLICY['min_controls']:self.ready=False
            else:
                self.threshold=MODEL_POLICY['minimum_score']
                self.margin_threshold=quantile(scores,MODEL_POLICY['calibration_quantile'])+.01

    def encode(self,frames):
        return [[transform(key,f['values'][key])/self.scales[key] for f in frames] for key in self.keys]

    def score(self,left,right):
        errors=[];weighted=0;total=0
        for key,x,y in zip(self.keys,left,right):
            level=sum(min(abs(a-b),6) for a,b in zip(x,y))/len(x)
            delta=sum(min(abs((x[i]-x[i-1])-(y[i]-y[i-1])),6) for i in range(1,len(x)))/(len(x)-1)
            error=.7*level+.3*delta;weight=PROFILES[self.profile][key][0]
            errors.append(error);weighted+=weight*error;total+=weight
        return 100*math.exp(-weighted/total/2),errors

    def best(self,vector,rows,exclude_asset):
        if not rows:return None
        key=id(rows)
        if key not in self._matrices:self._matrices[key]=np.asarray([row['vector'] for row in rows],dtype=float)
        indices=[i for i,row in enumerate(rows) if row['case']['asset_id']!=exclude_asset]
        if not indices:return None
        matrix=self._matrices[key][indices];point=np.asarray(vector,dtype=float)
        level=np.minimum(np.abs(matrix-point),6).mean(axis=2)
        delta=np.minimum(np.abs(np.diff(matrix,axis=2)-np.diff(point,axis=1)),6).mean(axis=2)
        errors=.7*level+.3*delta
        weights=np.asarray([PROFILES[self.profile][k][0] for k in self.keys],dtype=float)
        scores=100*np.exp(-(errors@weights/weights.sum())/2)
        at=int(np.argmax(scores))
        return float(scores[at]),rows[indices[at]],errors[at].tolist()

    def match(self,frames,asset_id):
        base={'model_version':MODEL_POLICY['version'],'profile':self.profile,'support':self.support,'threshold':self.threshold,'margin_threshold':self.margin_threshold,
              'notice':'과거 시장 사건 전개 구간과의 거리 기반 유사도이며 범죄 확률·향후 수익률·매매 지시가 아닙니다.'}
        if not self.ready or not available(frames,self.profile):return {**base,'state':'판정 불가','score':None,'matched':False,'reason':'해당 시각 이전에 확정된 참조 사례·비교군 또는 12h 연속 지표가 부족합니다.'}
        vector=self.encode(frames);best=self.best(vector,self.references,asset_id);counter=self.best(vector,self.controls,asset_id)
        if best is None or counter is None:return {**base,'state':'판정 불가','score':None,'matched':False,'reason':'동일 자산을 제외한 참조/반대 사례가 부족합니다.'}
        score,row,errors=best;counter_score,counter_row,_=counter
        matched=score>=self.threshold and score-counter_score>=self.margin_threshold
        case,phase=row['case'],row['phase']
        dimensions=[]
        for key,error in zip(self.keys,errors):
            dimensions.append({'feature':key,'normalized_distance':error,'similarity':100*math.exp(-error/2),
                               'current_mean':sum(f['values'][key] for f in frames)/len(frames),'reference_mean':sum(f['values'][key] for f in phase['frames'])/len(phase['frames'])})
        return {**base,'state':'유사 흐름 관찰' if matched else '유사 기준 미충족','matched':matched,'score':score,'counter_score':counter_score,'margin':score-counter_score,
                'reason':'비교군으로 보정한 유사도 기준과 반대 사례 대비 간격을 충족했습니다.' if matched else '점수 또는 비교군 대비 차이가 보정 기준을 충족하지 않았습니다.',
                'reference':{'case_id':case['id'],'asset_id':case['asset_id'],'symbol':case['symbol'],'source':case['source'],'pair':case['pair'],'peak_time':case['peak_time'],
                             'phase_cutoff':phase['cutoff'],'historical_hours_before_peak':phase['hours_to_observed_peak'],'known_at':case['known_at'],'rise_pct':case['rise_pct'],'fall_pct':case['fall_pct']},
                'counter_reference':{'case_id':counter_row['case']['id'],'asset_id':counter_row['case']['asset_id'],'symbol':counter_row['case']['symbol'],'cutoff':counter_row['case']['cutoff']},
                'dimensions':dimensions,'overlay':[{'relative_hour':i-11,'current':frames[i]['price']/frames[0]['price']*100,'reference':phase['frames'][i]['price']/phase['frames'][0]['price']*100} for i in range(12)]}


class CausalMatcher:
    def __init__(self,cases):self.cases=cases;self.models={}

    def model(self,cutoff,profile,excluded_asset):
        bucket=int(cutoff)//MODEL_POLICY['fit_bucket_seconds']*MODEL_POLICY['fit_bucket_seconds'];key=(bucket,profile,excluded_asset)
        if key not in self.models:
            reference=[{**c,'split':'reference'} for c in self.cases if c['asset_id']!=excluded_asset]
            self.models[key]=SequenceModel(reference,bucket,profile)
        return self.models[key]

    def match(self,frames,asset_id,cutoff):
        if not frames or any(r['time']>cutoff for r in frames):return {'state':'판정 불가','matched':False,'score':None,'reason':'시점 이후 자료가 있거나 지표 구간이 없습니다.'}
        for profile in ('market_derivatives','market'):
            model=self.model(cutoff,profile,asset_id)
            if available(frames,profile) and model.ready:return model.match(frames,asset_id)
        return self.model(cutoff,'market',asset_id).match(frames,asset_id)


def evaluate_holdout(cases,evaluation_start=None):
    matcher=CausalMatcher(cases);events=[c for c in cases if c['label']=='market_episode' and (evaluation_start is None or c['peak_time']>=evaluation_start)]
    controls=[c for c in cases if c['label']=='comparison_window' and (evaluation_start is None or c['cutoff']>=evaluation_start)];event_results=[];control_results=[]
    for case in events:
        scored=[{'cutoff':p['cutoff'],'lead_hours':p['hours_to_observed_peak'],'result':matcher.match(p['frames'],case['asset_id'],p['cutoff'])} for p in case['phases']]
        hits=[r for r in scored if r['result']['matched']];assessable=any(r['result'].get('score') is not None for r in scored)
        event_results.append({'case_id':case['id'],'asset_id':case['asset_id'],'peak_time':case['peak_time'],'detected':bool(hits),'assessable':assessable,
                              'first_detection_lead_hours':max(r['lead_hours'] for r in hits) if hits else None,'phases':scored})
    for case in controls:
        result=matcher.match(case['frames'],case['asset_id'],case['cutoff'])
        control_results.append({'case_id':case['id'],'asset_id':case['asset_id'],'cutoff':case['cutoff'],'alert':result['matched'],'assessable':result.get('score') is not None,'result':result})
    hit=sum(e['detected'] for e in event_results);evaluated_events=sum(e['assessable'] for e in event_results)
    fp=sum(c['alert'] for c in control_results);evaluated_controls=sum(c['assessable'] for c in control_results);leads=[e['first_detection_lead_hours'] for e in event_results if e['detected']]
    summary={'holdout_events':len(events),'assessable_events':evaluated_events,'detected_events':hit,'missed_events':len(events)-hit,
             'unassessable_events':len(events)-evaluated_events,'event_recall_all':hit/len(events) if events else None,
             'event_recall_assessable':hit/evaluated_events if evaluated_events else None,'holdout_controls':len(controls),'assessable_controls':evaluated_controls,
             'false_alerts':fp,'false_alert_rate':fp/evaluated_controls if evaluated_controls else None,'unassessable_controls':len(controls)-evaluated_controls,
             'median_lead_hours':median(leads) if leads else None,'event_alert_precision_in_this_sample':hit/(hit+fp) if hit+fp else None}
    return {'policy':MODEL_POLICY,'summary':summary,'events':event_results,'controls':control_results,
            'method':'Leave-one-asset-out: 평가하는 자산 전체를 참조·정규화·기준 보정에서 제외합니다. 매 시점 직전 UTC 일 경계까지 라벨이 확정된 다른 자산 자료만 사용합니다. 개발 중 동일 표본의 반복 평가이며 독립 최종 성능이 아닙니다.',
            'limitations':['라벨은 +50%/24h 이후 -30%/48h 시장 사건 정의입니다. 범죄/조작 정답이나 안전 자산 정답이 아닙니다.',
                           '현재 상장·시총·조회 가능 자산을 선택해 생존 편향이 있습니다. 원래 상폐된 전체 자산을 포함하지 못합니다.',
                           'API는 현재 조회한 과거 자료입니다. 당시 API 지연·정정 시점·체결 비용을 복원한 실시간 성과가 아닙니다.',
                           '비교 시점의 표본 비율은 실제 시장 발생률이 아닙니다. 표본 정밀도를 범죄 확률로 해석하지 않습니다.',
                           '모델 초기의 참조 부족은 미판정이며, 전체 놓침과 평가 가능 구간의 놓침을 함께 보고합니다.']}
