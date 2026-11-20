"use strict";
const API = location.port === "5173" ? "http://127.0.0.1:8000" : "";
const $ = (selector) => document.querySelector(selector);
const state = {session: localStorage.getItem("chainnote.session"), busy: false, draft: null, plans: [], editing: null, activeRun: null};
const escape = (value) => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
const short = (value) => value ? `${value.slice(0, 8)}…${value.slice(-6)}` : "확인 불가";
const number = (value, suffix = "") => value == null ? "확인 불가" : Number(value).toLocaleString("ko-KR", {maximumFractionDigits: 2}) + suffix;
const date = (value) => value ? new Intl.DateTimeFormat("ko-KR", {timeZone:"Asia/Seoul",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date(value)) : "—";
const localInput = (value) => {
  const parts = new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date(value));
  return parts.replace(" ", "T");
};
const isoKst = value => value ? value + ":00+09:00" : null;
const stageNames = {analyze:"요청 분석",plan:"작업 계획",execute:"도구 조회",verify:"실행 검증",evaluate:"조건 판단",replan:"재계획",respond:"응답 생성",runtime:"실행"};
const statuses = {pending:["실행 준비","neutral"],running:["진행 중","running"],completed:["완료","success"],needs_input:["추가 조건 필요","warning"],needs_configuration:["설정 필요","warning"],unsatisfied:["조건 미충족","warning"],failed:["실행 오류","error"]};
function tag(label, cls = "neutral") { return `<span class="status-tag ${cls}">${escape(label)}</span>`; }
function metricTag(value) { return tag(value, value === "정상" ? "success" : value === "관찰 필요" ? "warning" : "neutral"); }
let toastTimer;
function toast(message) { clearTimeout(toastTimer); $("#toast").textContent = message; $("#toast").hidden = false; toastTimer = setTimeout(() => $("#toast").hidden = true, 6500); }
async function api(path, options = {}) {
  const response = await fetch(API + path, {...options, headers: {"Content-Type":"application/json", ...(options.headers || {})}, signal: AbortSignal.timeout(45000)});
  const body = await response.json();
  if (!response.ok || !body.ok) throw new Error(body.error?.message || "요청을 처리하지 못했습니다.");
  return body.data;
}
function setBusy(busy) {
  state.busy = busy;
  document.querySelectorAll("#observation-form button, #chat-form button").forEach(button => button.disabled = busy);
  $("#plan-button").innerHTML = busy ? "조회하고 있습니다…" : "관찰 계획 만들기 ";
}
function showPage(page) {
  window.scrollTo(0,0);
  document.querySelectorAll(".page").forEach(section => {section.hidden = section.id !== "page-" + page; section.classList.toggle("active", !section.hidden);});
  document.querySelectorAll(".nav-item").forEach(button => button.classList.toggle("active", button.dataset.page === page));
  $("#page-label").textContent = {monitors:"토큰 모니터링",planner:"관찰 플래너",plans:"저장한 계획",logs:"실행 기록",resources:"문서·일정"}[page];
  $("#hero").hidden = page !== "planner";
  if (page === "plans") loadPlans().catch(error => toast(error.message));
  if (page === "logs") loadLogs().catch(error => toast(error.message));
  if (page === "resources") loadIntegrations().catch(error=>toast(error.message));
  if (page === "monitors" && typeof loadMonitors === "function") loadMonitors().catch(error=>toast(error.message));
}
document.querySelectorAll("[data-page]").forEach(button => button.addEventListener("click", () => showPage(button.dataset.page)));
function switchMode(agent) {
  $("#observation-form").hidden = agent; $("#chat-form").hidden = !agent;
  $("#structured-tab").classList.toggle("selected", !agent); $("#agent-tab").classList.toggle("selected", agent);
  $("#structured-tab").setAttribute("aria-selected", String(!agent)); $("#agent-tab").setAttribute("aria-selected", String(agent));
}
$("#structured-tab").onclick = () => switchMode(false); $("#agent-tab").onclick = () => switchMode(true);
$("#example-button").onclick = () => {
  const form = $("#observation-form");
  const tomorrow = new Date(Date.now() + 86400000);
  const day = localInput(tomorrow).slice(0, 10);
  form.elements.token.value = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48";
  form.elements.starts.value = day + "T14:00"; form.elements.ends.value = day + "T16:00";
  form.elements.interval.value = "5"; form.elements.budget.value = "20"; form.elements.alternatives.value = "10";
  $("#chat-message").value = `이더리움 토큰 ${form.elements.token.value}를 내일 14시부터 16시까지 관찰하는 계획을 만들어줘. 5분 간격을 선호하지만 유동성 조회는 20회 이내로 제한하고, 부족하면 10분 간격도 허용할게.`;
  toast("예시 조건을 넣었습니다. 토큰 주소와 조건을 확인한 뒤 실행하세요.");
};
function readConditions(inspect = false) {
  const form = $("#observation-form");
  if (!/^0x[a-fA-F0-9]{40}$/.test(form.elements.token.value.trim())) throw new Error("올바른 Ethereum 토큰 컨트랙트 주소를 입력하세요.");
  const criteria = {comparison_hours: Number(form.elements.comparison.value || 24)};
  for (const [input, key] of [["top10","top10_percent"],["large","large_transfer_amount"],["liquidity","liquidity_drop_percent"],["volume","volume_drop_percent"]]) {
    criteria[key] = form.elements[input].value !== "" ? form.elements[input].value : null;
  }
  const conditions = {token_address:form.elements.token.value.trim(),preferred_pool:null,criteria};
  if (!inspect) {
    conditions.check_calendar=form.elements.calendar.checked;
    if (!form.elements.starts.value || !form.elements.ends.value) throw new Error("관찰 시작과 종료 날짜·시각을 입력하세요.");
    conditions.starts_at = isoKst(form.elements.starts.value); conditions.ends_at = isoKst(form.elements.ends.value);
    conditions.interval_minutes = Number(form.elements.interval.value);
    conditions.max_liquidity_calls = form.elements.budget.value ? Number(form.elements.budget.value) : null;
    const raw = form.elements.alternatives.value.trim();
    if (raw && !/^\d+(\s*,\s*\d+)*$/.test(raw)) throw new Error("허용 주기는 10, 15처럼 정수와 쉼표로 입력하세요.");
    conditions.allowed_intervals = raw ? raw.split(",").map(value => Number(value.trim())) : [];
  }
  return conditions;
}
$("#observation-form").addEventListener("submit", async event => {
  event.preventDefault();
  try { await submit({mode:"structured",intent:"plan",message:"입력한 조건으로 관찰 계획 생성",conditions:readConditions()}); } catch (error) { toast(error.message); }
});
$("#inspect-button").onclick = async () => {
  try { await submit({mode:"structured",intent:"inspect",message:"현재 공개 데이터 점검",conditions:readConditions(true)}); } catch (error) { toast(error.message); }
};
$("#chat-form").addEventListener("submit", async event => {
  event.preventDefault(); const message = $("#chat-message").value.trim(); if (!message) return;
  try { await submit({mode:"agent",message}); } catch (error) { toast(error.message); }
});
$("#reset-session").onclick = () => {state.session = null; localStorage.removeItem("chainnote.session"); $("#memory-state").textContent = "새 대화 · 입력한 조건을 이어서 기억합니다"; toast("새 대화를 시작합니다. 저장한 계획과 실행 기록은 유지됩니다.");};
async function submit(payload) {
  if (state.busy) return;
  setBusy(true);
  try {
    if (state.session) payload.session_id = state.session;
    const data = await api("/api/chat", {method:"POST",body:JSON.stringify(payload)});
    state.session = data.session_id; localStorage.setItem("chainnote.session", state.session);
    $("#memory-state").textContent = `대화 ${short(state.session)} · 이전 조건 유지`;
    await watch(data.run_id);
  } finally { setBusy(false); }
}
async function watch(runId) {
  state.activeRun = runId;
  const begun = Date.now();
  $("#run-badge").className = "status-tag running"; $("#run-badge").textContent = "진행 중";
  $("#event-list").innerHTML = `<div class="timeline-empty"><strong>조회할 도구를 준비하고 있습니다.</strong><p>응답이 도착하는 순서대로 표시합니다.</p></div>`;
  while (Date.now() - begun < 240000) {
    const data = await api("/api/runs/" + runId);
    renderEvents(data.events, "#event-list");
    const [label, cls] = statuses[data.run.status] || [data.run.status,"neutral"];
    $("#run-badge").className = "status-tag " + cls; $("#run-badge").textContent = label;
    const stage = [...data.events].reverse().find(item => item.kind === "stage_enter")?.stage;
    const stages = ["analyze","plan","execute","evaluate"];
    document.querySelectorAll("#stage-track>span").forEach((item,index) => item.classList.toggle("current", stages[index] === stage));
    if (!["pending","running"].includes(data.run.status)) {
      renderResult(data.run.result, data.run.status);
      await loadPlans(); return;
    }
    await new Promise(resolve => setTimeout(resolve, 800));
  }
  toast("실행이 계속되고 있습니다. 실행 기록에서 진행 상태를 확인하세요.");
}
function eventMarkup(event) {
  const p = event.payload || {};
  let description = p.reason || p.error?.message || "";
  let label = stageNames[event.stage] || event.stage;
  if (event.kind === "stage_enter") label += " 시작";
  if (event.kind === "stage_exit") {label += " 종료"; description = `${p.duration_ms ?? 0}ms`;}
  if (event.kind === "tool_request") {label = "Tool 호출"; description = `입력 출처 · ${p.argument_source || "조건"}`;}
  if (event.kind === "tool_response") {label = p.summary?.ok ? "조회 완료" : "조회 실패"; description = p.summary?.error?.message || `${p.summary?.provider || ""} · ${p.duration_ms ?? 0}ms`;}
  if (event.kind === "tool_cached") label = "기존 조회 재사용";
  if (event.kind === "replan") {label = `재계획 ${p.attempt}회`; description = p.reason;}
  if (event.kind === "replan_limit") label = "재계획 상한 도달";
  if (event.kind === "agent_message") { label = `${p.sender} · ${p.recipient}`; description = p.message_type === "task_list" ? `${p.message.tasks.length}개 작업 · 고정 인자 전달` : p.message_type === "verification" ? `규칙 판정: ${p.message.status}` : `${p.message.tool} · ${p.message.response?.ok ? "성공" : "실패"} · Worker LLM ${p.message.llm_calls}회`; }
  if (event.kind === "worker_decision") {label="Worker 복구 판단"; description=`${p.action} · ${p.reason}`;}
  if (event.kind === "run_completed") {label = "응답 생성 완료"; description = `재계획 ${p.replans}회 · LLM 호출 ${p.llm_calls}회`;}
  if (p.tools) description += ` ${p.tools.join(" → ")}`;
  if (p.checks) description = p.checks.map(check => `${check.name}: ${check.passed ? "충족" : "미충족"}${check.actual != null && typeof check.actual === "number" ? ` (${check.actual}회)` : ""}`).join(" · ");
  return `<article class="trace-event ${event.kind.includes("replan") ? "replanning" : ""}"><div class="event-top"><span>${escape(label)}</span><span class="event-time">${escape(new Date(event.timestamp).toLocaleTimeString("ko-KR",{hour12:false,timeZone:"Asia/Seoul"}))}</span></div>${p.tool ? `<span class="event-code">${escape(p.tool)}</span>` : ""}${description ? `<div class="event-description">${escape(description)}</div>` : ""}</article>`;
}
function renderEvents(events, target) {
  if (!events.length) return;
  const box = $(target); const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  box.innerHTML = events.map(eventMarkup).join("");
  if (nearBottom) box.scrollTop = box.scrollHeight;
}
function metricValue(metric, index) {
  const v = metric.value;
  if (!v) return ["확인 불가", "조회 결과 또는 필수 데이터가 없습니다."];
  if (index === 0) return [number(v.observed_percent,"%"), "제공자가 반환한 상위 주소 비중 합계"];
  if (index === 1) return [v.observed_large_transfer_event_count == null ? "기준 미설정" : number(v.observed_large_transfer_event_count,"건"), `조회된 전송 이벤트 ${number(v.observed_transfer_event_count)}건${v.complete ? "" : " · 불완전 수집"}`];
  if (index === 2) return [v.current_liquidity_usd == null ? "확인 불가" : "$" + number(v.current_liquidity_usd), v.liquidity_drop_percent == null ? "선택 풀의 현재 유동성 · 비교값 확인 필요" : `저장한 비교 시점 대비 ${number(v.liquidity_drop_percent)}% 감소`];
  return [v.owner_address ? short(v.owner_address) : "권한 추가 확인", "프록시·역할 보유자 전체 검증은 별도 필요"];
}
function renderResult(result, status) {
  if (!result) return;
  state.draft = result.plan_draft;
  const [label, cls] = statuses[status] || [status,"neutral"];
  let html = `<div class="result-top"><div><div class="section-kicker">OBSERVATION RESULT</div><h2>요청 결과</h2></div>${tag(label,cls)}</div><p class="result-answer">${escape(result.answer)}</p>`;
  if (state.draft) {
    const d = state.draft;
    html += `<div class="draft-summary"><div><h3>${escape(d.title)}</h3><p>${escape(date(d.starts_at))} – ${escape(date(d.ends_at))} (KST)<br>${escape(d.interval_minutes)}분 간격 · ${escape(d.sample_count)}회 · ${escape(d.pool_name)}</p></div><button id="save-draft" class="primary-button">계획 저장</button></div><p class="muted-copy">${escape(result.execution_scope)}</p>`;
  }
  if (result.report) {
    const report = result.report;
    html += `<div class="report-heading"><h3>토큰 관찰 상태</h3>${metricTag(report.status)}</div><div class="metric-grid">`;
    report.rationale.forEach((metric,index) => {
      const [value, sub] = metricValue(metric,index);
      html += `<article class="metric-card"><div class="metric-head"><h4>${escape(metric.name)}</h4>${metricTag(metric.status)}</div><div class="metric-value ${index === 3 || value.length > 17 ? "small" : ""}">${escape(value)}</div><div class="metric-sub">${escape(sub)}</div><details><summary>판단 기준·한계</summary><p>${escape(metric.criterion)}</p>${metric.limitations.map(limit => `<p>${escape(limit)}</p>`).join("")}</details></article>`;
    });
    html += `</div>${report.observed_signals.length ? `<div class="signal-list">${report.observed_signals.map(signal => `<p>· ${escape(signal)}</p>`).join("")}</div>` : ""}<details class="report-notes"><summary>데이터 한계 ${report.data_limitations.length}개 확인하기</summary><ul>${report.data_limitations.map(limit => `<li>${escape(limit)}</li>`).join("")}</ul></details><p class="source-note">${escape(report.source)} · 조회 기준 ${escape(date(report.as_of))} (KST)<br>${escape(report.notice)}</p>`;
  }
  if (result.tool_failures?.length) html += `<div class="signal-list">${result.tool_failures.map(item => `<p>${escape(item.tool)} · ${escape(item.code)} · ${escape(item.message)}</p>`).join("")}</div>`;
  if (result.citations) html+=citationsMarkup(result.citations);
  if (result.knowledge_notice) html+=`<p class="source-note">${escape(result.knowledge_notice)}</p>`;
  if (result.calendar) html+=calendarMarkup(result.calendar);
  if (result.checks?.length) html+=`<details class="report-notes"><summary>계획의 계산 근거</summary>${result.checks.map(check=>`<p>${escape(check.name)}: ${check.passed ? "충족" : "미충족"}${check.minimum_interval_minutes ? ` · 상한으로 역산한 최소 주기 ${escape(check.minimum_interval_minutes)}분` : ""}<br>${escape(check.reason)}</p>`).join("")}</details>`;
  if (result.excluded_candidates?.length) html+=`<details class="report-notes"><summary>제외한 풀과 사유</summary>${result.excluded_candidates.map(item=>`<p>${escape(item.pool_address || "확인된 후보 없음")}<br>${escape(item.reason)}</p>`).join("")}</details>`;
  html+=auditMarkup(result.execution_audit);
  if (result.agent_llm_calls) html+=`<p class="source-note">Planner ${escape(result.agent_llm_calls.Planner)}회 · Worker ${escape(result.agent_llm_calls.Worker)}회 · 로깅 진단 ${escape(result.agent_llm_calls.LoggingAgent)}회</p>`;
  html += `<p class="source-note">실행 방식: ${result.agent_mode === "agent" ? "자연어 Agent" : "조건 입력 · LLM 미사용"} · 재계획 ${escape(result.replans ?? 0)}회 · LLM ${escape(result.llm_calls ?? 0)}회</p>`;
  $("#result-section").innerHTML = html; $("#result-section").hidden = false;
  if ($("#save-draft")) $("#save-draft").onclick = saveDraft;
}
const draftKeys = ["title","token_address","token_symbol","starts_at","ends_at","interval_minutes","max_liquidity_calls","pool_address","pool_name","criteria","require_volume","source_run_id"];
const packDraft = value => Object.fromEntries(draftKeys.filter(key => key in value).map(key => [key,value[key]]));
async function saveDraft() {
  const button = $("#save-draft"); button.disabled = true;
  try {const data = await api("/api/plans",{method:"POST",body:JSON.stringify(packDraft(state.draft))}); toast(data.overlaps.length ? `저장했습니다. 시간이 겹치는 기존 계획 ${data.overlaps.length}개가 있습니다.` : "관찰 계획을 저장했습니다."); button.textContent = "저장됨 ✓"; await loadPlans();} catch(error) {button.disabled=false; toast(error.message);}
}
async function loadPlans() {
  state.plans = await api("/api/plans"); $("#plan-count").textContent = state.plans.length;
  if (!state.plans.length) {$("#plans-list").innerHTML = `<div class="empty-state"><strong>아직 저장한 관찰 계획이 없습니다.</strong><p>플래너에서 조건을 확인하고 계획을 저장해 보세요.</p></div>`; return;}
  $("#plans-list").innerHTML = state.plans.map(plan => `<article class="panel plan-card"><div><div class="section-kicker">ETHEREUM · MANUAL CHECK</div><h2 class="plan-title">${escape(plan.title)}</h2><div class="plan-meta">${escape(date(plan.starts_at))} – ${escape(date(plan.ends_at))} (KST)<br>${escape(plan.interval_minutes)}분 간격 · ${escape(plan.sample_count)}회 · ${escape(plan.pool_name)}</div><div class="plan-address">${escape(plan.token_address)}</div><p class="source-note">등록 대상: ${escape(state.integrations?.calendar?.provider || "캘린더 연결 상태 확인 중")}</p></div><div class="plan-actions"><button class="primary-button" data-check="${escape(plan.id)}">지금 점검</button><button class="small-button" data-edit="${escape(plan.id)}">수정</button><button class="small-button danger" data-delete-plan="${escape(plan.id)}">삭제</button><button class="small-button" data-calendar-plan="${escape(plan.id)}">캘린더 등록</button></div></article>`).join("");
}
$("#plans-list").addEventListener("click", async event => {
  const button = event.target.closest("button"); if (!button) return;
  try {
    if (button.dataset.deletePlan) {await api("/api/plans/"+button.dataset.deletePlan,{method:"DELETE"}); toast("계획을 삭제했습니다."); await loadPlans();}
    if (button.dataset.edit) {
      state.editing = state.plans.find(plan => plan.id === button.dataset.edit); const form = $("#edit-form"), p = state.editing;
      form.elements.title.value=p.title;form.elements.starts.value=localInput(p.starts_at);form.elements.ends.value=localInput(p.ends_at);form.elements.interval.value=p.interval_minutes;form.elements.budget.value=p.max_liquidity_calls ?? ""; $("#edit-dialog").showModal();
    }
    if (button.dataset.check) {
      if (state.busy) return toast("현재 실행이 끝난 뒤 점검해 주세요.");
      setBusy(true); showPage("planner");
      try {const run = await api(`/api/plans/${button.dataset.check}/check`,{method:"POST"}); await watch(run.run_id);} finally {setBusy(false);}
    }
  } catch(error) {toast(error.message);}
});
$("#edit-form").addEventListener("submit", async event => {
  event.preventDefault(); const form = event.currentTarget;
  const draft = {...packDraft(state.editing),title:form.elements.title.value,starts_at:isoKst(form.elements.starts.value),ends_at:isoKst(form.elements.ends.value),interval_minutes:Number(form.elements.interval.value),max_liquidity_calls:form.elements.budget.value ? Number(form.elements.budget.value) : null};
  try {const data = await api("/api/plans/"+state.editing.id,{method:"PUT",body:JSON.stringify(draft)}); $("#edit-dialog").close(); toast(data.overlaps.length ? `수정했습니다. 시간이 겹치는 계획 ${data.overlaps.length}개가 있습니다.` : "계획을 수정했습니다."); await loadPlans();} catch(error) {toast(error.message);}
});
async function loadLogs(sessionId = null) {
  const [runs,sessions] = await Promise.all([api("/api/runs"+(sessionId ? "?session_id="+encodeURIComponent(sessionId) : "")),api("/api/logs")]);
  $("#log-sessions").innerHTML = `<button class="log-session-chip" data-log-session="">전체 실행</button>`+sessions.map(session => `<button class="log-session-chip" data-log-session="${escape(session.session_id)}">대화 ${escape(short(session.session_id))} · ${session.run_count}회</button>`).join("");
  $("#log-table-body").innerHTML = runs.length ? runs.map(run => `<tr><td class="mono">${escape(short(run.id))}</td><td>${tag(...(statuses[run.status] || [run.status,"neutral"]))}</td><td>${escape(date(run.created_at))}</td><td><button class="small-button" data-view-run="${escape(run.id)}">기록 보기</button></td></tr>`).join("") : `<tr><td colspan="4">아직 실행 기록이 없습니다.</td></tr>`;
}
$("#log-sessions").addEventListener("click",event => {const button=event.target.closest("[data-log-session]"); if(button)loadLogs(button.dataset.logSession || null).catch(error=>toast(error.message));});
$("#log-table-body").addEventListener("click", async event => {
  const button=event.target.closest("[data-view-run]"); if(!button)return;
  try {const data=await api("/api/runs/"+button.dataset.viewRun); $("#log-detail").innerHTML=`<div class="result-top"><h2>실행 ${escape(short(data.run.id))}</h2><div><button class="small-button" data-open-run="${escape(data.run.id)}">결과 다시 열기</button> <button class="small-button danger" data-delete-run="${escape(data.run.id)}">실행 로그 삭제</button></div></div><p class="result-answer">${escape(data.run.result?.answer || "진행 중인 실행입니다.")}</p>${auditMarkup(data.run.result?.execution_audit)}<div class="event-list">${data.events.map(eventMarkup).join("")}</div><details class="report-notes"><summary>구조화된 실행 결과</summary><pre>${escape(JSON.stringify(data.run.result,null,2))}</pre></details>`; $("#log-detail").hidden=false;} catch(error){toast(error.message);}
});
$("#log-detail").addEventListener("click",async event=>{const opener=event.target.closest("[data-open-run]");if(opener){try{const data=await api("/api/runs/"+opener.dataset.openRun);showPage("planner");renderResult(data.run.result,data.run.status);renderEvents(data.events,"#event-list");const label=statuses[data.run.status]||[data.run.status,"neutral"];$("#run-badge").className="status-tag "+label[1];$("#run-badge").textContent=label[0];}catch(error){toast(error.message);}return;}const button=event.target.closest("[data-delete-run]");if(!button)return;try{await api("/api/runs/"+button.dataset.deleteRun,{method:"DELETE"});$("#log-detail").hidden=true;toast("실행 로그를 삭제했습니다. 저장한 계획과 대화 조건은 유지됩니다.");await loadLogs();}catch(error){toast(error.message);}});
$("#tools-button").onclick=async()=>{try{const data=await api("/api/tools");$("#tools-list").innerHTML=data.tools.map(tool=>`<article class="tool-row"><strong>${escape(tool.name)}</strong><p>${escape(tool.description)}</p><small>${escape(tool.provider)} · ${tool.type === "local_server_api" ? "로컬 서버 API" : "외부 API"} · ${escape(tool.role)}</small></article>`).join("");$("#graph-view").textContent=data.graph;$("#tools-dialog").showModal();}catch(error){toast(error.message);}};
document.querySelectorAll(".close-dialog").forEach(button=>button.onclick=()=>button.closest("dialog").close());
$("#llm-check").onclick=async()=>{const button=$("#llm-check");button.disabled=true;try{const result=await api("/api/llm/check",{method:"POST"});toast(`LLM 연결 성공 · ${result.model} · ${result.selected_tools.join(", ")}`);await loadHealth();}catch(error){toast(error.message);}finally{button.disabled=false;}};
async function loadHealth(){const health=await api("/health");$("#llm-state").textContent=health.llm_configured ? "Agent 설정됨 · 연결 확인" : "LLM 연결 설정 필요";$("#llm-dot").classList.toggle("muted",!health.llm_configured);$("#configuration-note").hidden=health.llm_configured;}
$("#docs-link").href=API+"/docs";
Promise.all([loadHealth(),loadPlans()]).catch(error=>{toast("서버에 연결하지 못했습니다. FastAPI 서버 실행 상태를 확인하세요.");$("#llm-state").textContent="서버 연결 확인 필요";});
