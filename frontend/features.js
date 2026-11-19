"use strict";
function safeLink(value,label) {
  return /^https:\/\//i.test(value || "") ? `<a href="${escape(value)}" target="_blank" rel="noopener noreferrer">${escape(label || value)}</a>` : escape(label || value);
}
function citationsMarkup(passages) {
  return `<div class="citation-list">${passages.map(p=>`<article class="citation"><h3>${escape(p.title)}</h3><p>${escape(p.text.split("\n").filter(line=>!/^#|^Source:/.test(line)).join("\n").trim())}</p><small>${escape(p.document)} · ${safeLink(p.source,"출처 확인")}</small></article>`).join("")}</div>`;
}
function auditMarkup(audit) {
  if (!audit) return "";
  return `<section class="audit-box"><div class="report-heading"><h3>Agent 실행 검증</h3>${tag(audit.status,audit.status==="이상 징후" ? "warning" : audit.status==="이상 없음" ? "success" : "neutral")}</div><p class="source-note">실행 과정에 대한 규칙 판정입니다. 토큰 관찰 상태와 별개입니다.</p>${(audit.findings || []).map(f=>`<p>${escape(f.code)} · ${escape(f.message)}<br><small>근거 이벤트 ${escape(f.event_ids.join(", "))}</small></p>`).join("")}${audit.diagnosis ? `<details><summary>원인 진단 · 규칙 판정과 구분</summary><p>${escape(audit.diagnosis.agent)}: ${escape(audit.diagnosis.cause)}</p><p>${escape(audit.diagnosis.correction)}</p></details>` : ""}${audit.diagnosis_error ? `<p>${escape(audit.diagnosis_error)}</p>` : ""}</section>`;
}
function calendarMarkup(data) {
  const events=data.event ? [data.event] : data.events || [];
  return `<div class="calendar-list"><p class="source-note">${escape(data.provider)}</p>${events.length ? events.map(e=>`<article class="calendar-entry"><strong>${escape(e.title)}</strong><p>${escape(date(e.starts_at))} – ${escape(date(e.ends_at))} (KST)${e.all_day ? " · 종일" : ""}</p>${e.link ? safeLink(e.link,"캘린더에서 확인") : ""}</article>`).join("") : `<p>조회 범위에 겹치는 일정이 없습니다.</p>`}</div>`;
}
async function loadIntegrations() {
  const data=await api("/api/integrations"); state.integrations=data;
  $("#integration-status").textContent=`문서 색인 ${data.knowledge.indexed ? "있음" : "없음"} · ${data.calendar.provider} ${data.calendar.configured ? "사용 가능" : "연결 설정 필요"}`;
  $("#calendar-destination").textContent=`등록 대상: ${data.calendar.provider}${data.calendar.configured ? "" : " · Google OAuth 연결 후 사용할 수 있습니다."}`;
  return data;
}
$("#knowledge-form").addEventListener("submit",async event=>{
  event.preventDefault(); const button=event.submitter; button.disabled=true;
  try {const data=await api("/api/knowledge/search",{method:"POST",body:JSON.stringify({query:event.target.elements.query.value})}); $("#knowledge-results").innerHTML=citationsMarkup(data.passages)+`<p class="source-note">${escape(data.notice)}</p>`;}
  catch(error){$("#knowledge-results").textContent=error.message;} finally{button.disabled=false;}
});
$("#knowledge-agent").onclick=()=>{const query=$("#knowledge-form").elements.query.value.trim();if(!query)return toast("궁금한 개념을 입력하세요.");showPage("planner");switchMode(true);$("#chat-message").value=query+". 근거 문서로 설명해줘.";toast("문장을 확인한 뒤 Agent에게 요청하기를 눌러주세요.");};
const calendarForm=$("#calendar-form");
calendarForm.elements.starts.value=localInput(new Date()).slice(0,10)+"T00:00";
calendarForm.elements.ends.value=localInput(new Date(Date.now()+7*86400000)).slice(0,10)+"T23:59";
calendarForm.addEventListener("submit",async event=>{
  event.preventDefault(); const button=event.submitter;button.disabled=true;
  try{const params=new URLSearchParams({starts_at:isoKst(calendarForm.elements.starts.value),ends_at:isoKst(calendarForm.elements.ends.value)});$("#calendar-results").innerHTML=calendarMarkup(await api("/api/calendar/events?"+params));}
  catch(error){$("#calendar-results").textContent=error.message;}finally{button.disabled=false;}
});
$("#plans-list").addEventListener("click",async event=>{
  const button=event.target.closest("[data-calendar-plan]");if(!button)return;
  button.disabled=true;
  try {const data=await api("/api/calendar/registrations",{method:"POST",body:JSON.stringify({plan_id:button.dataset.calendarPlan})});toast(`${data.provider}에 저장된 계획을 등록했습니다.`);}
  catch(error){toast(error.message);}finally{button.disabled=false;}
});
loadIntegrations().catch(()=>{});
