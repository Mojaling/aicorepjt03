"use strict";
const monitorState={selected:null,loading:false};
const txLink=hash=>`<a href="https://etherscan.io/tx/${escape(hash)}" target="_blank" rel="noopener noreferrer">${escape(short(hash))}</a>`;
const flowAmount=e=>e.amount==null ? `${e.raw_value} (원본 정수 · 단위 미확인)` : e.amount;
const addressLink=address=>address ? `<a href="https://etherscan.io/address/${escape(address)}" target="_blank" rel="noopener noreferrer">${escape(short(address))}</a>` : "확인 불가";
const poolLink=pool=>!pool ? "확인 불가" : pool.pool_identifier_type==="pool_id" || pool.pool_address?.length===66 ? safeLink(pool.url,short(pool.pool_address)+" · 풀 ID") : addressLink(pool.pool_address);
function monitorMetric(metric,index) {
  const value=metric.value || {};let primary="확인 불가",sub="";
  if(index===0){const conflict=value.balance_supply_check?.status==="자료 불일치";primary=conflict ? "자료 불일치" : number(value.observed_percent,"%");sub=conflict ? "보유 잔액 합계와 확정 블록 총공급량의 불일치" : "상위 주소 보유 비율 합계 · 기본 기준 50%";}
  if(index===1){primary=value.observed_large_transfer_event_count==null ? "발행량 확인 필요" : number(value.observed_large_transfer_event_count,"건 관측");sub=`전송 ${number(value.observed_transfer_event_count)}건 · 발행량 1% 이상 기준`;}
  if(index===2){primary=value.current_liquidity_usd==null ? "확인 불가" : "$"+number(value.current_liquidity_usd);sub="같은 풀의 1시간·24시간 이력 비교";}
  if(index===3){primary=value.authorities?.owner ? value.authorities.owner=== "0x"+"0".repeat(40) ? "owner() = 0" : short(value.authorities.owner) : "권한 일부 미확인";sub=`owner·프록시 슬롯 직접 조회 · 변경 이벤트 ${number(value.change_event_count)}건`;}
  return `<article class="panel monitor-metric"><h3>${escape(metric.name)}</h3>${metricTag(metric.status)}<div class="metric-number">${escape(primary)}</div><p>${escape(sub)}</p><details><summary>관찰 기준·한계</summary><p>${escape(metric.criterion)}</p>${metric.limitations.map(limit=>`<p>${escape(limit)}</p>`).join("")}</details></article>`;
}
function monitorHistory(history) {
  const points=history.map((row,i)=>({i,x:row.as_of,y:row.liquidity_usd==null ? null : Number(row.liquidity_usd)}));
  const valid=points.filter(p=>p.y!==null && Number.isFinite(p.y));
  if(!valid.length)return `<p class="monitor-detail-note">유동성 기록을 아직 확보하지 못했습니다.</p>`;
  if(valid.length===1)return `<p class="monitor-detail-note">첫 기록 ${escape(date(valid[0].x))} (KST) · $${escape(number(valid[0].y))}<br>첫 조회 이후 실제 기록이 쌓이면 변화 그래프와 감소율을 표시합니다.</p>`;
  const actualLow=Math.min(...valid.map(p=>p.y)),actualHigh=Math.max(...valid.map(p=>p.y)),range=Math.max(actualHigh-actualLow,Math.abs(actualHigh)*.01,1),low=Math.max(0,actualLow-(range-(actualHigh-actualLow))/2),high=low+range;
  const timeLow=new Date(points[0].x).getTime(),timeHigh=new Date(points[points.length-1].x).getTime();
  const x=p=>160+(new Date(p.x).getTime()-timeLow)/Math.max(timeHigh-timeLow,1)*540,y=p=>210-(p.y-low)/range*145;
  let paths=[],path="";points.forEach(p=>{if(p.y===null){if(path)paths.push(path);path="";}else path+=`${path ? " L" : "M"}${x(p).toFixed(1)},${y(p).toFixed(1)}`;});if(path)paths.push(path);
  return `<div class="monitor-graphic-wrap"><svg class="monitor-chart" viewBox="0 0 740 270" role="img" aria-label="저장된 같은 풀의 달러 유동성 이력"><line class="grid" x1="160" y1="65" x2="700" y2="65"/><line class="grid" x1="160" y1="210" x2="700" y2="210"/><text x="2" y="70">$${escape(number(high))}</text><text x="2" y="215">$${escape(number(low))}</text>${paths.map(d=>`<path class="line" d="${d}"/>`).join("")}${valid.map(p=>`<circle cx="${x(p)}" cy="${y(p)}" r="3" fill="#467154"><title>${escape(date(p.x))} · $${escape(number(p.y))}</title></circle>`).join("")}<text x="160" y="250">${escape(date(points[0].x))}</text><text x="700" y="250" text-anchor="end">${escape(date(points[points.length-1].x))} KST</text></svg></div>`;
}
function flowMarkup(flow) {
  const edges=(flow.edges || []).slice(0,8),names=[...new Set(edges.flatMap(e=>[e.from,e.to]))];
  if(!edges.length)return `<p>확인된 전송 연결이 없습니다. 수집 범위를 함께 확인하세요.</p>`;
  const positions=Object.fromEntries(names.map((name,i)=>{const a=i/names.length*Math.PI*2-Math.PI/2;return [name,{x:360+275*Math.cos(a),y:180+130*Math.sin(a)}];}));
  const svg=`<svg class="flow-svg" viewBox="0 0 720 360" role="img" aria-label="관측된 토큰 전송의 주소 연결"><defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="21" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#91a780"/></marker></defs>${edges.filter(e=>e.from!==e.to).map(e=>{const a=positions[e.from],b=positions[e.to];return `<path d="M${a.x},${a.y} Q360,180 ${b.x},${b.y}" fill="none" stroke="#a4b59b" stroke-width="1.4" marker-end="url(#flow-arrow)"><title>${escape(short(e.from))} → ${escape(short(e.to))} · ${escape(flowAmount(e))}</title></path>`;}).join("")}${names.map(name=>{const p=positions[name],role=flow.nodes.find(n=>n.address===name)?.role || "주소";return `<g><circle class="node" cx="${p.x}" cy="${p.y}" r="17"/><text x="${p.x}" y="${p.y+34}" text-anchor="middle">${escape(short(name))}</text><text x="${p.x}" y="${p.y+49}" text-anchor="middle">${escape(role)}</text></g>`;}).join("")}</svg>`;
  return `<div class="monitor-graphic-wrap">${svg}</div>`+`<p class="monitor-meta">그래프는 큰 연결 8개를 표시합니다. 주소 ${flow.nodes.length}개 · 관측 연결 ${flow.edge_total}개. ${escape(flow.notice)}</p><details><summary>전송 수량과 원본 거래</summary><div class="monitor-table-wrap"><table class="monitor-table"><thead><tr><th>보낸 주소</th><th>받은 주소</th><th>토큰 수량</th><th>근거 예시</th></tr></thead><tbody>${flow.edges.map(e=>`<tr><td>${addressLink(e.from)}</td><td>${addressLink(e.to)}</td><td>${escape(flowAmount(e))}</td><td>${e.examples.map(url=>safeLink(url,"거래")).join(" · ")}</td></tr>`).join("")}</tbody></table></div></details>`;
}
function patternMarkup(patterns) {
  return patterns.map(p=>`<article class="case-card"><h4>${escape(p.name)}</h4>${tag(p.status,p.status==="순서 일치" ? "warning" : "neutral")}<p>${escape(p.matched_count)} / ${escape(p.required_count)}단계의 연속된 순서 관측</p><ol>${p.steps.map((step,i)=>`<li>${escape(step.label)}${p.matched_steps[i] ? ` · ${txLink(p.matched_steps[i].transaction_hash)}` : " · 미확인"}</li>`).join("")}</ol><small>${escape(p.case_type)} · 원 사건 체인 ${escape(p.chain_id)}<br>${escape(p.legal_status)}<br>${escape(p.comparison_scope)}<br>${escape(p.validation)}</small><p>${safeLink(p.source,"사례 출처 확인")}</p><details><summary>확보한 과거 원본 근거 ${p.reference_evidence?.receipt_count || 0}개 거래</summary><p>${escape(p.reference_evidence?.notice || "해당 기록의 과거 원본 근거를 확인하지 못했습니다.")}</p>${(p.reference_evidence?.events || []).map(e=>`<p class="monitor-meta">블록 ${number(e.block_number)} · ${escape(e.type)} · ${txLink(e.transaction_hash)}${e.from_address ? `<br>${addressLink(e.from_address)} → ${addressLink(e.to_address)}` : ""}</p>`).join("")}</details></article>`).join("");
}
async function loadMonitors() {
  if(monitorState.loading)return;monitorState.loading=true;
  try {
    const data=await api("/api/monitors");
    const discovery=data.discovery;
    monitorState.discoveryEnabled=discovery.enabled;
    $("#discovery-toggle").textContent=discovery.enabled ? "후보 탐색 중지" : "후보 자동 탐색 시작";
    $("#discovery-status").textContent=`${discovery.enabled ? "15분마다 탐색 중" : "자동 탐색 중지"} · ${discovery.error || discovery.message || "시작하면 입력 없이 후보를 등록합니다."}${discovery.checked_at ? " · 최근 탐색 "+date(discovery.checked_at)+" (KST)" : ""} · 동시 관찰 상한 이후 기존 대상 유지 · 전체 체인의 위험도 순위가 아닙니다.`;
    $("#monitor-cadence").textContent=`주소만 입력하면 ${Math.round(data.interval_seconds/60)}분마다 수집 · 최대 ${data.max_tokens}개 동시 관찰 · 서버 실행 중 자동 누적 · 미완료 로그는 자동 이어받기`;
    $("#monitor-count").textContent=`${data.monitors.length}개 등록 · ${data.collector_running ? "수집기 실행 중" : "수집기 중지"}`;
    if(!monitorState.selected && data.monitors.length)monitorState.selected=data.monitors[0].id;
    $("#monitor-list").innerHTML=data.monitors.map(m=>`<button class="monitor-token ${m.id===monitorState.selected ? "selected" : ""}" data-monitor="${escape(m.id)}"><strong>${escape(m.latest?.pool?.token_symbol || "Ethereum 토큰")}</strong><small>${escape(m.token_address)}</small>${tag(!m.enabled ? "일시정지" : m.collecting ? "수집 중" : m.latest ? `관찰 신호 ${m.latest.report.observed_signals.length}개` : "첫 수집 대기",!m.enabled ? "neutral" : m.collecting ? "running" : "neutral")}</button>`).join("");
    if(monitorState.selected)await renderMonitor(await api("/api/monitors/"+monitorState.selected));
  } finally{monitorState.loading=false;}
}
async function renderMonitor(monitor) {
  const fingerprint=JSON.stringify([monitor.id,monitor.next_due,monitor.enabled,monitor.collecting,monitor.last_error,monitor.latest?.as_of]);
  if(monitorState.fingerprint===fingerprint)return;
  monitorState.fingerprint=fingerprint;
  const previousOpen=monitorState.rendered===monitor.id ? [...$("#monitor-detail").querySelectorAll("details")].map(e=>e.open) : [];
  monitorState.rendered=monitor.id;
  const sample=monitor.latest;
  let html=`<section class="panel monitor-summary"><div class="monitor-summary-top"><div><div class="section-kicker">OBSERVATION RECORD</div><h2>${escape(sample?.pool?.token_symbol || "토큰")} 관찰</h2><p class="monitor-meta">${escape(monitor.token_address)}<br>다음 수집 ${!monitor.enabled ? "일시정지" : monitor.collecting ? "수집 중" : !monitor.next_due ? "수집 대기" : escape(date(new Date(monitor.next_due*1000).toISOString()))} (KST)</p></div><div class="monitor-actions"><button class="small-button" data-monitor-action="collect" ${!monitor.enabled || monitor.collecting ? "disabled" : ""}>지금 수집</button><button class="small-button" data-monitor-action="${monitor.enabled ? "pause" : "resume"}">${monitor.enabled ? "일시정지" : "관찰 재개"}</button></div></div>`;
  if(monitor.last_error)html+=`<div class="monitor-errors">${escape(monitor.last_error)}</div>`;
  if(!sample){html+=`<p>첫 수집을 준비하고 있습니다. 조회가 완료되는 순서대로 기록합니다.</p></section>`;$("#monitor-detail").innerHTML=html;return;}
  const report=sample.report,coverage=sample.coverage;
  html+=`<div class="monitor-summary-top"><div>${metricTag(report.status)}<p class="monitor-meta">종합 상태 · 조회 ${escape(date(sample.as_of))} (KST)<br>한 지표라도 확인이 부족하면 종합 상태는 판정 불가입니다.</p></div><div class="monitor-meta">판단 가능한 지표 ${report.rationale.filter(m=>m.status!=="판정 불가").length} / 4 · 기록 ${monitor.state.sample_count || monitor.history.length}개</div></div>`;
  if(coverage)html+=`<div class="coverage-track"><span style="width:${coverage.queried_block_percent || 0}%"></span></div><p class="monitor-meta">최근 24시간 조회 완료 블록 ${number(coverage.covered_blocks)} / ${number(coverage.total_blocks)} (${number(coverage.queried_block_percent)}%) · ${coverage.confirmations}블록 확정 대기 제외<br>${coverage.complete ? "요청한 확정 블록 범위 조회 완료" : "미완료 구간은 다음 수집에서 이어 조회합니다. 현재 건수는 확인된 범위의 하한입니다."}</p>`;
  html+=`<div class="monitor-signals"><h3>관찰된 신호 ${report.observed_signals.length}개</h3>${report.observed_signals.length ? report.observed_signals.map(s=>`<p>${escape(s)}</p>`).join("") : `<p>현재 확인된 자료에서 기본 관찰 기준에 해당하는 신호가 없습니다. 데이터 부족과 안전 여부는 별도로 확인하세요.</p>`}</div><details><summary>자동 적용한 관찰 기준</summary><p class="monitor-detail-note">상위 주소 합계 50% · 전송 규모 기준 발행량 1% · 유동성 감소 20% · 24시간 이동 거래량 감소 30%. ${escape(sample.policy.description)}</p></details></section>`;
  html+=`<div class="monitor-metrics">${report.rationale.map(monitorMetric).join("")}</div>`;
  const comparisons=report.rationale[2].value?.comparisons || [];
  html+=`<section class="panel monitor-panel"><h3>같은 풀의 유동성 이력</h3><p class="monitor-meta">풀 ${poolLink(sample.pool)} · 달러 표시 유동성 · 실제 저장된 관찰 값</p>${monitorHistory(monitor.history)}<div class="monitor-table-wrap"><table class="monitor-table"><thead><tr><th>비교 기준</th><th>실제 비교 시각</th><th>유동성 감소율</th><th>이동 거래량 감소율</th></tr></thead><tbody>${comparisons.map(c=>`<tr><td>${c.hours}시간 전</td><td>${c.baseline_at ? `${escape(date(c.baseline_at))} · 실제 ${number(c.actual_seconds/3600)}시간 간격` : "이력 수집 중"}</td><td>${c.liquidity_drop_percent==null ? "판정 불가" : escape(number(c.liquidity_drop_percent,"%"))}</td><td>${c.volume_drop_percent==null ? "판정 불가" : escape(number(c.volume_drop_percent,"%"))}</td></tr>`).join("")}</tbody></table></div></section>`;
  const rights=report.rationale[3].value || {};
  html+=`<div class="monitor-columns"><section class="panel monitor-panel"><h3>확인된 주소 간 전송 흐름</h3>${flowMarkup(sample.flow)}</section><section class="panel monitor-panel"><h3>권한 확인 범위</h3><p>직접 읽은 값과 확인하지 못한 권한을 구분합니다. 전체 관리자 권한은 판정 불가입니다.</p><table class="monitor-table"><tbody>${Object.entries(rights.authorities || {}).map(([key,value])=>`<tr><th>${escape(key)}</th><td>${value=== "0x"+"0".repeat(40) ? "0 주소 · 권한 없음의 증명 아님" : addressLink(value)}<br><small>${escape(rights.controller_kinds?.[value] || "")}</small></td></tr>`).join("")}</tbody></table><p class="monitor-meta">확정 블록 ${number(rights.block?.number)} · 표준 변경 이벤트 ${number(rights.change_event_count)}건<br>역할 전체·멀티시그·타임락·비표준 프록시는 전수 검증하지 않습니다.</p></section></div>`;
  html+=`<section class="panel monitor-panel"><h3>과거 사례와의 공통 흐름</h3><p>사건의 관측 가능한 일부 순서만 비교합니다. 같은 흐름은 일반 운영에서도 나타날 수 있으며, 새 토큰의 사기 여부나 범죄 확률을 뜻하지 않습니다.</p>${patternMarkup(sample.patterns)}</section><details class="panel monitor-panel"><summary>전체 데이터 한계와 출처</summary>${report.data_limitations.map(limit=>`<p>${escape(limit)}</p>`).join("")}<p>${escape(report.source)}<br>${escape(report.notice)}</p></details>`;
  $("#monitor-detail").innerHTML=html;
  $("#monitor-detail").querySelectorAll("details").forEach((e,i)=>{if(previousOpen[i])e.open=true;});
}
$("#monitor-form").addEventListener("submit",async event=>{
  event.preventDefault();const button=event.submitter;button.disabled=true;
  try{const value=await api("/api/monitors",{method:"POST",body:JSON.stringify({token_address:$("#monitor-address").value.trim()})});monitorState.selected=value.id;await loadMonitors();toast("관찰 대상을 등록했습니다. 첫 수집 후 주기적으로 기록합니다.");}
  catch(error){toast(error.message);}finally{button.disabled=false;}
});
$("#discovery-toggle").addEventListener("click",async event=>{
  event.target.disabled=true;
  try{await api("/api/discovery/"+(monitorState.discoveryEnabled ? "stop" : "start"),{method:"POST"});await loadMonitors();}
  catch(error){toast(error.message);}finally{event.target.disabled=false;}
});
$("#monitor-list").addEventListener("click",event=>{const button=event.target.closest("[data-monitor]");if(button){monitorState.selected=button.dataset.monitor;loadMonitors().catch(error=>toast(error.message));}});
$("#monitor-detail").addEventListener("click",async event=>{const button=event.target.closest("[data-monitor-action]");if(!button)return;button.disabled=true;try{await api(`/api/monitors/${monitorState.selected}/${button.dataset.monitorAction}`,{method:"POST"});await loadMonitors();}catch(error){toast(error.message);}finally{button.disabled=false;}});
setInterval(()=>{if(!$("#page-monitors").hidden && !document.hidden)loadMonitors().catch(()=>{});},5000);
showPage("monitors");
