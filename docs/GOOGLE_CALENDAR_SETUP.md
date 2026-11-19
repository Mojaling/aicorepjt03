# Google Calendar 실제 연결 준비

현재 로컬 캘린더의 등록·조회와 Google 어댑터의 모의 검증은 통과했다. 실제 Google 연동 완료를 표시하려면 아래 계정 연결과 조회·등록 확인이 필요하다. GMS 키로 Google Calendar를 인증할 수는 없다.

## OAuth 클라이언트 준비

1. [Google 공식 Python 시작 안내](https://developers.google.com/workspace/calendar/api/quickstart/python)를 참고해 Google Cloud 프로젝트에서 Calendar API를 활성화한다.
2. Google Auth platform에서 앱 표시 정보와 사용자 대상을 설정한다. 개인 계정은 External 테스트 사용자에 본인 계정을 추가하는 구성이 필요할 수 있다. 조직 계정의 정책은 해당 관리자 설정을 따른다.
3. Clients에서 Desktop app 유형의 OAuth 클라이언트를 만들고 JSON을 다운로드한다. 계정 로그인·약관·권한 동의는 본인이 확인하고 진행한다.
4. JSON을 프로젝트의 `data/google-client.json`에 저장한다. 다른 경로를 쓰면 `.env`의 `GOOGLE_CREDENTIALS_PATH`에 경로만 입력한다. JSON 내용·토큰·비밀번호를 채팅이나 Git에 올리지 않는다.

## 연결 실행

```powershell
cd C:\AI_Core03\aicorepjt03
.\.venv\Scripts\python.exe scripts/connect_google_calendar.py
```

브라우저에서 본인이 Google 계정에 로그인하고 앱이 요청하는 캘린더 조회·일정 등록 권한을 확인한다. 토큰은 Git에서 제외된 `data/google-token.json`에 저장된다. 연결 스크립트 자체는 일정을 생성하지 않는다.

`.env`에서 다음을 선택하고 서버를 다시 시작한다.

```dotenv
CALENDAR_BACKEND=google
GOOGLE_CREDENTIALS_PATH=data/google-client.json
GOOGLE_TOKEN_PATH=data/google-token.json
GOOGLE_CALENDAR_ID=primary
```

필요 권한은 `calendar.events`와 `calendar.readonly`다. 프로젝트는 선택한 캘린더의 일정 조회·본인 계획 등록만 사용하며 참석자 이메일·초대 발송 기능을 추가하지 않는다. 기존에 다른 scope로 만든 토큰은 새 연결이 필요할 수 있다.

## 실제 검증

1. 문서·일정 화면에서 등록 대상이 Google Calendar이고 사용 가능인지 확인한다. 설정됨 자체는 외부 호출 성공을 의미하지 않는다.
2. 지정한 기간을 조회하고 본인 캘린더의 실제 일정과 비교한다. 개인 일정 내용은 제출용 JSON·스크린샷에 공개하지 않는다.
3. 저장된 시연 계획의 제목·날짜·시각을 검토한 뒤 캘린더 등록을 누른다. Google Calendar에서 해당 일정이 생성됐는지 확인한다.
4. 같은 계획을 다시 등록해 중복 이벤트가 생기지 않는지 확인한다. 계획을 수정한 뒤 기존 등록과 달라지면 `CALENDAR_PLAN_CHANGED`로 안내된다.
5. 기존 일정과 겹치는 고정 기간의 관찰 계획에서 ‘기존 캘린더 일정과 충돌 확인’을 선택하고 미충족 결과를 확인한다.

위 확인 전에는 [자체 점검표](SELF_CHECKLIST.md)의 실제 Google 연동 항목을 완료로 바꾸지 않는다.

## 비용·공식 규격

[공식 한도 문서](https://developers.google.com/workspace/calendar/api/guides/quota)는 새 프로젝트에 분당 프로젝트 10,000회·사용자당 600회와 하루 프로젝트 1,000,000회의 청구 기준을 제시한다(확인일 2026-11-19). 프로젝트 생성 시점과 계정에 따른 실제 콘솔 한도를 확인하며 유료 한도 확대를 자동 요청하지 않는다. 이 프로젝트의 소규모 수동 검증은 한도보다 훨씬 적은 호출을 사용한다.

스키마 근거: [일정 조회](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), [일정 등록](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert). 인증 방법은 로컬 교육·테스트용이며 서버 공개 배포·다중 사용자 OAuth 운영 설정은 별도 범위다.
