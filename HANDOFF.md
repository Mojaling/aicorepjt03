# 작업 인계 - 2026-11-19

## 현재 상태

- Ethereum 관찰 플래너 구현 완료: 자연어 Agent, 세 데이터 제공자, 제약 판단·재계획, Memory, 계획 CRUD, 독립 로깅, 반응형 화면.
- GMS의 `gpt-4.1-mini` 연결·Tool 선택 확인. 실제 키는 `.env`에만 있으며 Git 제외.
- 최초 새 `.venv` 필수 기능 45개 통과, 심화 확장 후 최신 전체 72개와 `pip check` 통과. 대표 모의 시나리오 6개, 구조 비교 9회.
- 실제 자연어 요청: 5분·25회가 상한을 넘어 허용한 10분·13회로 재계획 1회, LLM 2회, 세 제공자 오류 없음.
- 후속 요청의 종료 시각만 변경해 19회 계획 생성 확인. 사용법 질문은 외부 Tool 0회.
- 11월 19일 새 환경에서도 실제 GMS·세 제공자 호출을 재확인: 재계획 1회·13회·LLM 2회·Tool 실패 0건.
- 화면 글자 크기와 모바일 연결 상태 표시를 개선하고 데스크톱·모바일에서 저장·수정·로그를 재검증. 시연 계획 2개와 실행 이력이 로컬 SQLite에 남아 있음.
- 비교 이력은 같은 토큰·풀과 목표 시각을 검증하며 실제 비교 간격을 응답에 기록. 잘못된 모델 도구 인자는 조회 전에 차단.
- 검증용 서버는 종료했으므로 다음 실행 때 아래 명령으로 시작.

## 다시 실행

```powershell
cd C:\AI_Core03\aicorepjt03
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

화면: http://127.0.0.1:8000/ · Swagger: http://127.0.0.1:8000/docs

현재 PC에는 검증한 `.venv`가 있다. 새 환경에서는 README의 venv·설치 절차를 따른다.

## 확인할 파일

- `README.md`: 실행·전체 기능·문서 링크
- `docs/REQUIREMENTS.md`: 필수 요구사항 대응표
- `docs/AGENT_DESIGN.md`: 그래프·Memory·로깅
- `docs/TOOLS.md`: 외부 API 정의·한도·약관 참조
- `docs/API.md`: 백엔드 명세
- `docs/VERIFICATION.md`: 테스트·실제 호출·화면 검증
- `docs/DEMO.md`: 강사 보고 문구·3분 시연·예상 질문
- `docs/validation/`: 테스트 출력, 실제 실행·후속 요청·사용법 로그
- `docs/screenshots/`: 데스크톱·모바일 증거 화면

## 범위와 남은 확인

- 관찰 계획은 수동 점검용이다. 자동 감시·알림·거래는 실행하지 않는다. 캘린더 등록은 별도 버튼/Tool로 명시적으로 수행한다.
- 비교 이력이 부족하거나 실제 컨트랙트 권한을 검증하지 못한 항목은 판정 불가다. 계획 조건 충족이 토큰 안전 판정을 뜻하지 않는다.
- 데이터 API는 무료 한도, LLM은 과제용 GMS 크레딧을 사용한다.
- F3020·F3021 구현·검증, 실제 GMS Worker 계획 변경·이상 진단 확인. F3022의 Chroma/GMS RAG와 F3023의 로컬 캘린더는 실제 검증했다.
- 남은 자료: 기존 2회차 DB 경로/모델/컬렉션, Google OAuth 클라이언트와 본인 계정 연결, 공식 3일차 셀프 체크리스트. 비동기 질문을 보냈으며 아직 답변이 없다. `docs/SELF_CHECKLIST.md`에서 미완료로 표시했다.
- 기본 참고 문서 색인은 `.venv\Scripts\python.exe -X utf8 scripts/index_knowledge.py`. 2회차 자료를 이식했다고 주장하지 않는다.
- 다음 작업은 Google 연결 안내(`docs/GOOGLE_CALENDAR_SETUP.md`)와 받은 2회차 경로 확인이다. 입력 없이 전체 완료로 표시하지 않는다.
- 클라우드 배포는 범위에 포함하지 않는다. Git 제출 상태는 최종 응답 및 `git status`·`git log`로 확인한다.
