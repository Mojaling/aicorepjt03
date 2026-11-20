"use strict";
let caseRows=[],caseVersion=null,caseLoading=false;
async function patternApi(path,body){const r=await fetch('/api/patterns/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const v=await r.json();if(!r.ok||!v.ok)throw Error(v.error?.message||'사례 자료를 확인하지 못했습니다.');return v.data;}
const ratio=v=>v==null?'평가 전':number(v*100,1)+'%';
function renderLibraryStatus(s){
 const summary=s?.summary;
 $('library-strip').firstElementChild.textContent=summary?`과거 ${summary.assets}개 자산 · ${number(summary.hours,0)}시간 · 시장 사건 ${summary.market_episodes}건 / 비교 구간 ${summary.comparison_windows}개${s.building?' · 갱신 중':''}`:s?.progress||'자동 탐색을 시작하면 과거 사례도 함께 준비합니다.';
 if(s?.building)$('case-progress').textContent=s.progress||'사례 라이브러리 갱신 중';
 $('rebuild-library').disabled=Boolean(s?.building);
 if(!$('page-cases').hidden&&s?.version_id&&caseVersion?.id!==s.version_id&&!caseLoading)loadCaseLibrary().catch(e=>toast(e.message));
}
function overlayChart(id,rows){
 const box=$(id),w=Math.max(280,box.clientWidth||800),h=210,p={l:22,r:56,t:20,b:30};
 const values=rows.flatMap(r=>[r.current,r.reference]);let lo=Math.min(...values),hi=Math.max(...values);const span=hi-lo||1;lo-=span*.12;hi+=span*.12;
 const x=i=>p.l+i/11*(w-p.l-p.r),y=v=>h-p.b-(v-lo)/(hi-lo)*(h-p.t-p.b);let svg='';
 for(let i=0;i<4;i++){const v=lo+(hi-lo)*i/3;svg+=`<line x1="${p.l}" x2="${w-p.r}" y1="${y(v)}" y2="${y(v)}" stroke="#253042" stroke-dasharray="3 5"/><text x="${w-p.r+8}" y="${y(v)+4}">${number(v,1)}</text>`;}
 for(const i of [0,5,11])svg+=`<text x="${x(i)}" y="${h-7}" text-anchor="${i===0?'start':i===11?'end':'middle'}">${i-11}h</text>`;
 for(const [key,color] of [['current','#a6b2ff'],['reference','#8ee4c2']])svg+=`<path d="${rows.map((r,i)=>(i?'L':'M')+x(i).toFixed(1)+','+y(r[key]).toFixed(1)).join(' ')}" fill="none" stroke="${color}" stroke-width="2"/>`;
 box.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="현재 구간과 과거 사례의 12시간 가격 비교. 시작 가격 100"><title>각 구간 시작 가격 100, 미래 연장 없음</title>${svg}</svg>`;
}
function renderPatternDetail(p){
 const box=$('pattern-detail');if(!p){box.innerHTML='';return;}
 if(p.score==null){box.innerHTML=`<div class="pattern-summary"><div class="eyebrow">HISTORICAL PATTERN MATCH</div><h3>사례 비교 · ${esc(p.state)}</h3><p class="muted">${esc(p.reason)}</p></div>`;return;}
 const r=p.reference,c=p.counter_reference;
 box.innerHTML=`<div class="pattern-summary ${p.matched?'matched':''}"><div class="pattern-score"><div><div class="eyebrow">HISTORICAL PATTERN MATCH</div><h3>${esc(p.state)}</h3><p>${esc(p.reason)}</p></div><strong>${number(p.score,1)}<small> / 100 · 유사도</small></strong></div><div class="pattern-criteria">유사도 ≥ ${number(p.threshold,1)} · 사건−비교군 차이 ${number(p.margin,2)} / 보정 기준 ≥ ${number(p.margin_threshold,2)}<br>프로필: ${p.profile==='market_derivatives'?'가격·거래량·VWAP·OI·펀딩':'가격·거래량·VWAP (파생 지표 제외)'} · 자료 시점 ${date(p.data_cutoff)}</div><div class="pattern-reference"><span>가장 가까운 사건 <b>${esc(r.symbol)}</b> · ${esc(r.source)} · ${date(r.phase_cutoff)}</span><button class="text-button" data-open-case="${esc(r.case_id)}">사례 기록 열기 →</button></div><p class="muted metadata">과거 해당 구간은 관측 고점 ${r.historical_hours_before_peak}시간 전이었습니다. 현재 코인이 같은 미래를 보인다는 뜻은 아닙니다.</p><div class="chart-legend">● 현재 구간 <span class="positive">● 과거 구간</span> · 각각 시작 가격 100 · 미래 구간 없음</div><div id="pattern-overlay" class="chart compact"></div><div class="pattern-dimensions">${p.dimensions.map(d=>`<div><span>${esc(features[d.feature]?.[0]||d.feature)}</span><b>${number(d.current_mean)} <small>/ 사례 ${number(d.reference_mean)}</small></b></div>`).join('')}</div><p class="muted metadata">반대 비교 구간: ${esc(c.symbol)} · ${date(c.cutoff)} · 유사도 ${number(p.counter_score,1)}. ${esc(p.notice)}</p></div>`;
 overlayChart('pattern-overlay',p.overlay);
}
document.addEventListener('click',event=>{const b=event.target.closest('[data-open-case]');if(b){page('cases');openCase(b.dataset.openCase).catch(e=>toast(e.message));}});
$('rebuild-library').addEventListener('click',async()=>{try{const s=await patternApi('rebuild',{});$('case-progress').textContent='사례 갱신을 예약했습니다. 기존 결과를 보존하면서 수집합니다.';renderLibraryStatus(s);}catch(e){toast(e.message);}});
$('case-asset-filter').addEventListener('change',renderCaseRows);
function renderCaseRows(){
 const filter=$('case-asset-filter').value,rows=caseRows.filter(c=>c.label==='market_episode'&&(filter==='all'||c.asset_id===filter));$('case-count').textContent=rows.length;
 $('case-body').innerHTML=rows.map(c=>`<tr><td><b>${esc(c.symbol)}</b><span class="token-name">${esc(c.source)} · ${esc(c.pair)}</span></td><td>${date(c.peak_time)}</td><td class="positive">${pct(c.rise_pct)}</td><td class="negative">${pct(c.fall_pct)}</td><td>${date(c.known_at)}</td><td><button class="text-button" data-open-case="${esc(c.id)}">열기 →</button></td></tr>`).join('')||'<tr><td colspan="6">아직 저장한 시장 사건이 없습니다.</td></tr>';
}
async function loadCaseLibrary(){
 if(caseLoading)return;caseLoading=true;
 try{
 const data=await patternApi('cases');caseRows=data.cases;const s=data.status;renderLibraryStatus(s);$('case-progress').textContent=s.building?s.progress:'사례와 평가 결과는 버전별로 보존합니다. 과거 가격 사건을 범죄 정답으로 취급하지 않습니다.';
 const old=$('case-asset-filter').value,unique=new Map(caseRows.filter(c=>c.label==='market_episode').map(c=>[c.asset_id,c.symbol]));$('case-asset-filter').innerHTML='<option value="all">전체 자산</option>'+[...unique].sort((a,b)=>a[1].localeCompare(b[1])).map(([id,symbol])=>`<option value="${esc(id)}">${esc(symbol)}</option>`).join('');if(unique.has(old))$('case-asset-filter').value=old;renderCaseRows();
 if(!s.version_id){$('evaluation-details').innerHTML='<p class="muted">사례 라이브러리를 준비한 후 평가 결과가 표시됩니다.</p>';return;}
 caseVersion=await patternApi('evaluation');const e=caseVersion.evaluation,v=e.summary;
 $('evaluation-metrics').innerHTML=[['수집한 시장 사건',caseVersion.summary.market_episodes+'건',caseVersion.summary.assets+'개 자산 · 180일 요청'],['사건 탐지',`${v.detected_events} / ${v.holdout_events}`,`전체 재현율 ${ratio(v.event_recall_all)}`],['비교 구간 오탐',`${v.false_alerts} / ${v.assessable_controls}`,`평가 가능 비교 구간의 ${ratio(v.false_alert_rate)}`],['관측 고점까지',v.median_lead_hours==null?'계산 불가':number(v.median_lead_hours,1)+'h','탐지한 사건의 최초 관측 중앙값']].map(([title,value,note])=>`<article class="stat"><div>${title}</div><strong>${value}</strong><p>${note}</p></article>`).join('');
 $('evaluation-details').innerHTML=`<div class="evaluation-body"><p>최근 30일: 사건 ${v.holdout_events}건 중 평가 가능 ${v.assessable_events}건, <b class="negative">놓친 사건 ${v.missed_events}건</b> (자료 부족 ${v.unassessable_events}건 포함). 비교 구간 ${v.holdout_controls}개 중 평가 불가 ${v.unassessable_controls}개.</p><p>정의한 5개 내외 시점(고점 16·12·8·4·0시간 전)을 검사합니다. 모든 시간의 실시간 탐지율이 아닙니다. 개발 중 동일 표본을 반복 검증한 결과이며, 독립 최종 성능은 아닙니다.</p><p class="muted metadata">${esc(e.method)}<br>버전 ${esc(caseVersion.id)} · 생성 ${date(caseVersion.created_at)}</p><details><summary>개별 사건의 탐지·미탐 보기</summary>${e.events.map(r=>`<div class="timeline-item"><span>${esc(caseRows.find(c=>c.id===r.case_id)?.symbol||r.asset_id)} · ${date(r.peak_time)}</span><span class="${r.detected?'positive':'negative'}">${r.detected?'탐지 · 고점 '+r.first_detection_lead_hours+'h 전':r.assessable?'미탐':'평가 불가'}</span></div>`).join('')}</details></div>`;
 $('pattern-limitations').innerHTML=e.limitations.map(esc).join('<br>');
 }finally{caseLoading=false;}
}
async function openCase(id){
 const c=await patternApi('cases/'+encodeURIComponent(id)),box=$('case-open');box.hidden=false;
 box.innerHTML=`<div class="panel-heading"><div><div class="eyebrow">CASE RECORD / ${esc(c.label)}</div><h2>${esc(c.symbol)} · ${date(c.peak_time||c.cutoff)}</h2><p>${esc(c.label_definition)}</p></div><a href="${esc(c.source_url)}" target="_blank" rel="noopener">데이터 소스 ↗</a></div><div class="evaluation-body"><p>${esc(c.legal_classification)}</p><p>거래소 ${esc(c.source)} · 페어 ${esc(c.pair)} · 참조 확정 ${date(c.known_at)}</p>${c.label==='market_episode'?`<p>24h 저점 대비 ${pct(c.rise_pct)} · 이후 48h 최저 종가 ${pct(c.fall_pct)}. 사례 진행 구간 ${c.phases.length}개.</p>`:''}<div class="address">${Object.entries(c.contracts||{}).map(([chain,address])=>esc((chain==='1'?'Ethereum':'BSC')+' '+address)).join('<br>')}</div><p class="muted metadata">원본 데이터 SHA-256 <span class="address">${esc(c.data_sha256)}</span></p></div>`;
 box.scrollIntoView({behavior:'auto',block:'start'});
}
