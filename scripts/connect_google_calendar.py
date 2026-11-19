"""사용자가 직접 실행하는 Google OAuth 연결. 비밀 파일은 data/에만 저장한다."""
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from google_auth_oauthlib.flow import InstalledAppFlow

from app.config import get_settings
from app.tools.calendar import SCOPES


def main():
    settings=get_settings()
    if not settings.google_credentials_path.is_file():
        raise SystemExit("Google Cloud의 데스크톱 OAuth 클라이언트 JSON을 data/google-client.json에 저장하세요. 내용은 채팅/Git에 올리지 마세요.")
    print("Google 로그인 창에서 캘린더 읽기·일정 등록 권한을 확인하세요. 비밀번호·인증 코드는 사용자 본인이 입력합니다.")
    flow=InstalledAppFlow.from_client_secrets_file(str(settings.google_credentials_path),SCOPES)
    credentials=flow.run_local_server(host="127.0.0.1",port=0,open_browser=True,authorization_prompt_message="브라우저에서 Google OAuth 동의를 완료하세요.",success_message="캘린더 연결을 완료했습니다. 이 창을 닫아도 됩니다.")
    settings.google_token_path.parent.mkdir(parents=True,exist_ok=True)
    settings.google_token_path.write_text(credentials.to_json(),encoding="utf-8")
    print("연결 토큰을 로컬에 저장했습니다. .env의 CALENDAR_BACKEND=google로 선택한 뒤 서버를 다시 시작하세요.")


if __name__=="__main__": main()
