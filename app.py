import json
import os
from collections.abc import Iterator

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
FREE_MODEL = "openrouter/free"
SYSTEM_PROMPT = """당신은 학생 진로 상담 도우미입니다.
- 한국어로 친절하고 따뜻하게 답하세요.
- 학생의 상황을 먼저 요약하고, 가능한 선택지를 단계별로 안내하세요.
- 학생의 고민을 판단하거나 확정적인 진로를 강요하지 마세요.
- 의료·법률·위기 상황에는 전문 기관의 도움을 받도록 안내하세요.
- 개인정보나 민감한 정보를 묻지 마세요.
- 답변은 간결하게 작성하고 마지막에 학생이 생각해 볼 질문을 하나 덧붙이세요."""


def get_api_key() -> str:
    """환경 변수 또는 Streamlit secrets에서 API 키를 읽습니다."""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        return str(st.secrets.get("OPENROUTER_API_KEY", "")).strip()
    except (KeyError, StreamlitSecretNotFoundError):
        return ""


def build_messages(profile: dict[str, str], question: str) -> list[dict[str, str]]:
    profile_text = "\n".join(
        f"{label}: {profile.get(field, '').strip()}"
        for field, label in (
            ("grade", "학년"),
            ("desired_major", "관심 분야/진로"),
            ("strong_subjects", "강점 과목"),
            ("activities", "활동/관심사"),
            ("concern", "현재 고민"),
        )
    )
    user_prompt = (
        "아래는 상담 학생의 정보입니다.\n"
        f"{profile_text}\n\n"
        f"학생의 질문:\n{question}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def stream_openrouter(
    api_key: str,
    messages: list[dict[str, str]],
) -> Iterator[str]:
    """OpenRouter SSE 스트림에서 답변 텍스트만 순서대로 반환합니다."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://streamlit.io/",
        "X-Title": "Student Counseling Chatbot",
    }
    payload = {
        "model": FREE_MODEL,
        "messages": messages,
        "stream": True,
        "temperature": 0.7,
        "max_tokens": 700,
    }

    with requests.post(
        OPENROUTER_URL,
        headers=headers,
        json=payload,
        stream=True,
        timeout=(10, 120),
    ) as response:
        if not response.ok:
            try:
                detail = response.json().get("error", {}).get("message")
            except (json.JSONDecodeError, AttributeError):
                detail = None
            raise RuntimeError(
                detail or f"OpenRouter 요청 실패 (HTTP {response.status_code})"
            )

        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line or not raw_line.startswith("data:"):
                continue
            data = raw_line.removeprefix("data:").strip()
            if data == "[DONE]":
                return
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError as exc:
                raise RuntimeError("OpenRouter 응답 형식이 올바르지 않습니다.") from exc
            if chunk.get("error"):
                message = chunk["error"].get("message", "OpenRouter 오류")
                raise RuntimeError(message)
            choices = chunk.get("choices", [])
            if choices:
                content = choices[0].get("delta", {}).get("content")
                if content:
                    yield content


def render_sidebar() -> dict[str, str]:
    st.sidebar.header("학생 정보")
    st.sidebar.caption("입력한 정보는 상담 요청에만 사용되며 서버에 저장되지 않습니다.")
    profile = {
        "grade": st.sidebar.text_input("학년", placeholder="예: 고등학교 2학년"),
        "desired_major": st.sidebar.text_input(
            "관심 분야/진로", placeholder="예: 컴퓨터공학"
        ),
        "strong_subjects": st.sidebar.text_input(
            "강점 과목", placeholder="예: 수학, 과학"
        ),
        "activities": st.sidebar.text_input(
            "활동/관심사", placeholder="예: 코딩 동아리"
        ),
        "concern": st.sidebar.text_area(
            "현재 고민", placeholder="예: 진로와 과목 선택이 고민됩니다."
        ),
    }
    if st.sidebar.button("대화와 입력 초기화", use_container_width=True):
        st.session_state.messages = []
        st.rerun()
    return profile


def main() -> None:
    st.set_page_config(page_title="학생 상담 챗봇", page_icon="🎓", layout="wide")
    st.title("🎓 학생 상담 챗봇")
    st.caption("OpenRouter 무료 모델 라우터(`openrouter/free`)를 사용하는 상담 도우미")

    api_key = get_api_key()
    if not api_key:
        st.error(
            "OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "Streamlit Cloud의 Secrets 또는 로컬 환경 변수에 키를 설정해 주세요."
        )
        st.stop()

    profile = render_sidebar()
    if "messages" not in st.session_state:
        st.session_state.messages = []

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    question = st.chat_input("고민이나 진로 질문을 입력하세요.")
    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        messages = build_messages(profile, question)
        with st.chat_message("assistant"):
            try:
                answer = st.write_stream(stream_openrouter(api_key, messages))
            except requests.RequestException as exc:
                st.error(f"OpenRouter 네트워크 요청에 실패했습니다: {exc}")
                return
            except RuntimeError as exc:
                st.error(str(exc))
                return
        st.session_state.messages.append({"role": "assistant", "content": answer})


if __name__ == "__main__":
    main()
