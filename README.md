# 학생 상담 챗봇

OpenRouter의 무료 모델 라우터(`openrouter/free`)를 사용하는 Streamlit 학생 상담 챗봇입니다.

## 로컬 실행

1. Python 3.10 이상을 설치합니다.
2. 의존성을 설치합니다.

   ```bash
   pip install -r requirements.txt
   ```

3. OpenRouter API 키를 환경 변수로 설정합니다.

   ```bash
   # Windows PowerShell
   $env:OPENROUTER_API_KEY = "sk-or-v1-..."

   # macOS/Linux
   export OPENROUTER_API_KEY="sk-or-v1-..."
   ```

4. 앱을 실행합니다.

   ```bash
   streamlit run app.py
   ```

## GitHub 배포

1. 이 저장소를 GitHub에 푸시합니다.
2. GitHub 저장소의 **Settings > Secrets and variables**에는 API 키를 넣지 않습니다. API 키는 Streamlit Cloud의 Secrets에만 저장합니다.
3. 개인 키가 포함된 `.env`, `.streamlit/secrets.toml`은 `.gitignore`에 의해 제외됩니다.

## Streamlit Community Cloud 배포

1. [Streamlit Community Cloud](https://share.streamlit.io/)에 로그인합니다.
2. GitHub 저장소와 `main` 브랜치를 선택합니다.
3. Main file path를 `app.py`로 지정합니다.
4. 앱의 **Settings > Secrets**에 다음 값을 등록합니다.

   ```toml
   OPENROUTER_API_KEY = "sk-or-v1-..."
   ```

5. 앱을 배포합니다.

OpenRouter 키는 서버 측 Secret으로만 관리하세요. 브라우저 코드나 GitHub 저장소에 키를 넣지 마세요.

## 주의

- 무료 모델은 사용량 제한이나 품질 변화가 있을 수 있습니다.
- 상담 결과는 참고용이며, 긴급하거나 전문적인 문제는 적절한 전문가 또는 기관에 상담해야 합니다.
- 학생 정보는 현재 브라우저 세션의 대화에만 사용되며 영구 저장하지 않습니다.
