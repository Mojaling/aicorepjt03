"""동일한 입출력을 사용하는 로컬/Google 캘린더 구현체."""
import hashlib
import json
from datetime import datetime, timezone
from threading import Lock
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, Field, model_validator

from app.domain import StrictModel
from app.schemas import Success, failure


SCOPES=["https://www.googleapis.com/auth/calendar.events","https://www.googleapis.com/auth/calendar.readonly"]


class CalendarWindow(StrictModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @model_validator(mode="after")
    def window(self):
        if not 0<(self.ends_at-self.starts_at).total_seconds()<=31*86400:
            raise ValueError("일정 조회는 0초 초과 31일 이하입니다.")
        return self


class RegisterPlan(StrictModel):
    plan_id: str=Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")


def plan_event(plan: dict) -> dict:
    return {"id":"cn"+hashlib.sha256(plan["id"].encode()).hexdigest()[:40],"plan_id":plan["id"],
            "title":plan["title"],"starts_at":datetime.fromisoformat(plan["starts_at"]).astimezone(timezone.utc).isoformat(),
            "ends_at":datetime.fromisoformat(plan["ends_at"]).astimezone(timezone.utc).isoformat(),
            "all_day":False,"blocking":True,"link":None}


class CalendarService:
    def __init__(self,store,settings,google_service=None):
        self.store,self.settings,self.google_service=store,settings,google_service
        self._lock=Lock()

    @property
    def provider(self):
        return "Google Calendar" if self.settings.calendar_backend=="google" else "Local Calendar"

    def status(self):
        return {"backend":self.settings.calendar_backend,"provider":self.provider,
                "configured":self.settings.calendar_backend=="local" or self.settings.google_token_path.is_file()}

    def _google(self):
        if self.google_service is not None: return self.google_service
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        if not self.settings.google_token_path.is_file():
            return None
        credentials=Credentials.from_authorized_user_file(str(self.settings.google_token_path),SCOPES)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
            self.settings.google_token_path.write_text(credentials.to_json(),encoding="utf-8")
        if not credentials.valid: return None
        # discovery HTTP clients are not shared across threads.
        return build("calendar","v3",credentials=credentials,cache_discovery=False)

    @staticmethod
    def _error(exc):
        status=getattr(getattr(exc,"resp",None),"status",None)
        if status in (401,403): return failure("CALENDAR_AUTH_ERROR","Google 캘린더 권한과 인증을 확인하세요.")
        if status==429: return failure("RATE_LIMITED","Google 캘린더 호출 한도에 도달했습니다.")
        return failure("CALENDAR_UNAVAILABLE","캘린더를 조회·등록하지 못했습니다. 원본 오류는 노출하지 않습니다.")

    def get_events(self,starts_at: datetime,ends_at: datetime):
        window=CalendarWindow(starts_at=starts_at,ends_at=ends_at)
        try:
            if self.settings.calendar_backend=="local":
                events=self.store.list_calendar_events(window.starts_at,window.ends_at)
            else:
                with self._lock:
                    service=self._google()
                    if service is None: return failure("CALENDAR_NOT_CONFIGURED","Google OAuth 연결이 필요합니다. scripts/connect_google_calendar.py를 실행하세요.")
                    calendar_id=self.settings.google_calendar_id
                    calendar=service.calendars().get(calendarId=calendar_id).execute()
                    tz=ZoneInfo(calendar.get("timeZone") or "UTC")
                    events=[]
                    page=None
                    seen_pages=set()
                    while True:
                        data=service.events().list(calendarId=calendar_id,timeMin=window.starts_at.isoformat(),timeMax=window.ends_at.isoformat(),
                                                   singleEvents=True,orderBy="startTime",maxResults=2500,pageToken=page).execute()
                        for item in data.get("items",[]):
                            if item.get("status")=="cancelled" or item.get("transparency")=="transparent": continue
                            start,end=item.get("start",{}),item.get("end",{})
                            if not start or not end: return failure("INVALID_RESPONSE","일정의 시작·종료 시각이 누락됐습니다.")
                            def date_value(value):
                                if value.get("dateTime"):
                                    parsed=datetime.fromisoformat(value["dateTime"].replace("Z","+00:00"))
                                    if parsed.utcoffset() is None: raise ValueError("missing timezone")
                                    return parsed.astimezone(timezone.utc).isoformat()
                                return datetime.fromisoformat(value["date"]).replace(tzinfo=tz).astimezone(timezone.utc).isoformat()
                            events.append({"id":item["id"],"plan_id":item.get("extendedProperties",{}).get("private",{}).get("chainnote_plan_id"),
                                           "title":item.get("summary") or "제목 비공개 일정","starts_at":date_value(start),"ends_at":date_value(end),
                                           "all_day":"date" in start,"blocking":True,"link":item.get("htmlLink")})
                        page=data.get("nextPageToken")
                        if not page: break
                        if page in seen_pages or len(seen_pages)>=20:
                            return failure("CALENDAR_INCOMPLETE","일정 조회가 반복되거나 페이지 상한에 도달했습니다. 빈 일정으로 판단하지 않습니다.")
                        seen_pages.add(page)
            return Success(data={"provider":self.provider,"starts_at":window.starts_at.isoformat(),"ends_at":window.ends_at.isoformat(),"events":events,"complete":True})
        except Exception as exc:
            return self._error(exc)

    def register_plan(self,plan_id: str):
        plan=self.store.get_plan(plan_id)
        if plan is None: return failure("NOT_FOUND","저장된 계획을 찾을 수 없습니다. 제목·시각을 모델로 만들지 않습니다.")
        expected=plan_event(plan)
        try:
            if self.settings.calendar_backend=="local":
                event=self.store.register_calendar_event(expected)
                if any(event[key]!=expected[key] for key in ("title","starts_at","ends_at")):
                    return failure("CALENDAR_PLAN_CHANGED","등록 후 계획이 변경됐습니다. 기존 일정을 확인하세요.")
            else:
                with self._lock:
                    service=self._google()
                    if service is None: return failure("CALENDAR_NOT_CONFIGURED","Google OAuth 연결을 먼저 완료하세요.")
                    body={"id":expected["id"],"summary":expected["title"],"start":{"dateTime":expected["starts_at"]},"end":{"dateTime":expected["ends_at"]},
                          "description":"공개 데이터 관찰을 위한 수동 점검 계획. 자동 감시·투자 조언이 아닙니다.",
                          "extendedProperties":{"private":{"chainnote_plan_id":plan_id}}}
                    try:
                        item=service.events().insert(calendarId=self.settings.google_calendar_id,body=body,sendUpdates="none").execute()
                    except Exception as exc:
                        if getattr(getattr(exc,"resp",None),"status",None)!=409: raise
                        item=service.events().get(calendarId=self.settings.google_calendar_id,eventId=expected["id"]).execute()
                        if (item.get("extendedProperties",{}).get("private",{}).get("chainnote_plan_id")!=plan_id or
                            item.get("summary")!=expected["title"] or
                            datetime.fromisoformat(item["start"]["dateTime"].replace("Z","+00:00"))!=datetime.fromisoformat(expected["starts_at"]) or
                            datetime.fromisoformat(item["end"]["dateTime"].replace("Z","+00:00"))!=datetime.fromisoformat(expected["ends_at"])):
                            return failure("CALENDAR_PLAN_CHANGED","기존 일정과 저장된 계획이 다릅니다. 기존 일정을 확인하세요.")
                    event={**expected,"link":item.get("htmlLink")}
            return Success(data={"provider":self.provider,"event":event})
        except Exception as exc:
            return self._error(exc)
