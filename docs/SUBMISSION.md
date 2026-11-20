# ONCHAIN ANALYST 제출 기록

AI 코어 프로젝트 3회차. 광주 · 4반 · 이원희.

제출 파일은 저장소 루트의 **AI 코어프로젝트3_ONCHAIN ANALYST_광주_4반_이원희.zip**입니다. 요구사항 정의서, Agent 설계 문서, Tool 정의서, API 명세서, 검증 결과, 셀프 체크리스트, 구현 소스코드, README를 포함합니다. 각 위치는 [README 산출물 표](../README.md#산출물)에 있습니다.

## 제공된 체크리스트

사용자가 제공한 최종 엑셀 파일을 [셀프체크리스트_결과.xlsx](validation/self-check/셀프체크리스트_결과.xlsx)에 그대로 복사했습니다. 내용과 파일 바이트를 수정하지 않았습니다.

- 작성자: 이원희. 점검자: 이원희 / 팀원.
- 통과 31, 실패 0, 미확인 1. 미확인은 실제 Google Calendar 연동 항목입니다.
- 파일 SHA-256: `5095fd7e731842388343e07c731bb39d28a5453d86bad8bf479de70ff5e6d751`.

## 명칭과 화면 변경

프로젝트와 두 화면의 표시 이름, API 서비스 이름, 문서 제목을 ONCHAIN ANALYST로 통일했습니다. 기존 저장 키·검색 컬렉션 식별자는 데이터 호환성을 위해 유지합니다.

과거 검증 문서의 제품 표시명과 관련 경로 표기는 새 이름으로 정리했습니다. 검증 당시의 지표 값·시각·판정·거래 원본은 변경하지 않았습니다. 레이더와 대표 Agent 결과 캡처는 새 이름의 화면에서 다시 촬영했습니다. 기존 실행 결과 재열람과 단일 현물 화면 재확인이며, 새로운 전체 탐지 성능 평가가 아닙니다. 이전 버전의 오류 주입 등 개별 테스트 캡처는 당시 증빙으로 보존합니다.

명칭 변경 후 전체 167개 테스트와 프론트 문법 검사를 통과했습니다. 두 화면의 타이틀·로고와 모바일 문서 너비를 확인했고 브라우저 오류·경고는 없었습니다.

## 압축 및 보안 점검

`scripts/package_submission.py`가 커밋된 소스와 문서로 압축본을 만듭니다. 압축파일이 자신이나 이전 압축파일을 포함하지 않게 했습니다. 실제 설정된 API 키 값은 파일 본문과 엑셀 내부 XML까지 검사합니다.

`.env`, 실행 DB, 가상환경, 임시 파일, Google 인증 파일(`credentials.json`, `token.json`, `google-client*.json`, `google-token*.json`, `client_secret*.json`)은 제출물에서 제외합니다. 비밀 값이 없는 실행 설정 예시 `.env.example`만 포함합니다.

압축본 내부 `BUILD_INFO.json`에는 소스 커밋과 포함 파일의 해시가 들어 있습니다. 압축본 전체 해시는 같은 이름의 `.zip.sha256` 파일로 제공합니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/package_submission.py --check-only
.\.venv\Scripts\python.exe -X utf8 scripts/package_submission.py
```
