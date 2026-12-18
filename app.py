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

        response.encoding = "utf-8"  # SSE is UTF-8, even without a charset header.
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


PROFILE_FIELDS = ("grade", "desired_major", "strong_subjects", "activities", "concern")


@st.cache_resource
def browser_store():
    return st.components.v2.component(
        "counsel_profile_storage",
        html="<span hidden></span>",
        js=r"""
export default function ({data, parentElement, setTriggerValue}) {
  if (!data || !data.requestId || parentElement.lastRequest === data.requestId) return;
  parentElement.lastRequest = data.requestId;
  const enc = new TextEncoder();
  const bytes = str => Uint8Array.from(atob(str), ch => ch.charCodeAt(0));
  const b64 = arr => {
    let s = '';
    for (const b of arr) s += String.fromCharCode(b);
    return btoa(s);
  };
  const send = result => setTriggerValue('result', {requestId: data.requestId, ...result});
  (async () => {
    const ns = 'student-counsel:v1:';
    const identity = enc.encode(JSON.stringify([data.sid, data.name]));
    let salt = localStorage.getItem(ns + 'salt');
    if (!salt && data.action === 'lookup') {send({status:'missing'});return;}
    if (!salt) {
      salt = b64(crypto.getRandomValues(new Uint8Array(24)));
      localStorage.setItem(ns + 'salt', salt);
    }
    const material = await crypto.subtle.importKey('raw', identity, 'PBKDF2', false, ['deriveBits']);
    const bits = new Uint8Array(await crypto.subtle.deriveBits(
      {name:'PBKDF2', hash:'SHA-256', salt:bytes(salt), iterations:300000}, material, 512
    ));
    const slot = ns + b64(bits.slice(0, 32));
    const key = await crypto.subtle.importKey('raw', bits.slice(32), 'AES-GCM', false, ['encrypt','decrypt']);
    if (data.action === 'save') {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const cipher = await crypto.subtle.encrypt({name:'AES-GCM', iv}, key, enc.encode(JSON.stringify(data.record)));
      localStorage.setItem(slot, JSON.stringify([b64(iv), b64(new Uint8Array(cipher))]));
      send({status:'saved'});
    } else if (data.action === 'lookup') {
      const raw = localStorage.getItem(slot);
      if (!raw) {send({status:'missing'});return;}
      const [iv, cipher] = JSON.parse(raw);
      const clear = await crypto.subtle.decrypt({name:'AES-GCM', iv:bytes(iv)}, key, bytes(cipher));
      send({status:'loaded', record:JSON.parse(new TextDecoder().decode(clear))});
    }
  })().catch(() => send({status:'failed'}));
}
""",
    )


def clear_student() -> None:
    state = st.session_state
    state.messages = []
    for field in PROFILE_FIELDS:
        state[field] = ""
    state.pop("storage_request", None)
    state.pop("storage_notice", None)


def reset_screen() -> None:
    clear_student()
    st.session_state.student_id = ""
    st.session_state.student_name = ""


def request_storage(action: str) -> None:
    state = st.session_state
    sid = state.get("student_id", "").strip()
    name = state.get("student_name", "").strip()
    if not sid or not name:
        state.storage_notice = ("warning", "학번과 이름을 모두 입력해 주세요.")
        return
    req = {"requestId": os.urandom(16).hex(), "sid": sid, "name": name, "action": action}
    if action == "save":
        req["record"] = {
            "profile": {field: state.get(field, "") for field in PROFILE_FIELDS},
            "messages": list(state.get("messages", [])),
        }
    state.storage_request = req
    state.pop("storage_notice", None)


def receive_storage(result) -> None:
    state = st.session_state
    req = state.get("storage_request")
    if not req or not isinstance(result, dict) or result.get("requestId") != req["requestId"]:
        return
    del state.storage_request
    status = result.get("status")
    if status == "saved":
        state.storage_notice = ("success", "프로필과 상담 기록을 이 브라우저에 저장했습니다.")
    elif status == "missing":
        state.storage_notice = ("info", "이 브라우저에 해당 학번과 이름으로 저장된 기록이 없습니다.")
    elif status == "loaded":
        record = result.get("record") or {}
        profile = record.get("profile", {})
        messages = record.get("messages", [])
        if not isinstance(profile, dict) or not isinstance(messages, list):
            state.storage_notice = ("error", "저장된 기록 형식이 올바르지 않습니다.")
            return
        for field in PROFILE_FIELDS:
            value = profile.get(field, "")
            state[field] = value if isinstance(value, str) else ""
        state.messages = [
            {"role": m["role"], "content": m["content"]} for m in messages
            if isinstance(m, dict) and m.get("role") in ("user", "assistant")
            and isinstance(m.get("content"), str)
        ]
        state.storage_notice = ("success", "프로필과 상담 기록을 불러왔습니다.")
    else:
        state.storage_notice = ("error", "저장소에 접근하지 못했습니다. 브라우저의 사이트 데이터 허용 여부와 용량을 확인하세요.")


def render_sidebar() -> dict[str, str]:
    state = st.session_state
    with st.sidebar:
        st.header("학생 정보")
        supported = hasattr(st.components, "v2")
        if supported:
            event = browser_store()(
                key="profile_storage", data=state.get("storage_request", {}),
                on_result_change=lambda: None,
            )
            if event.result:
                receive_storage(event.result)
        else:
            st.error("조회와 저장에는 Streamlit 1.51 이상이 필요합니다.")
        waiting = "storage_request" in state
        st.text_input("학번", key="student_id", placeholder="예: 30101", max_chars=40,
                      on_change=clear_student, disabled=waiting, autocomplete="off")
        st.text_input("이름", key="student_name", placeholder="학생 이름", max_chars=80,
                      on_change=clear_student, disabled=waiting, autocomplete="off")
        left, right = st.columns(2)
        left.button("조회", on_click=request_storage, args=("lookup",),
                    disabled=waiting or not supported, use_container_width=True)
        right.button("저장", on_click=request_storage, args=("save",), type="primary",
                     disabled=waiting or not supported, use_container_width=True)
        if waiting:
            st.caption("처리 중입니다…")
        elif "storage_notice" in state:
            kind, text = state.storage_notice
            getattr(st, kind)(text)
        st.caption("프로필과 대화는 저장 버튼을 눌러야 이 브라우저에 남습니다. 공용 PC에서는 저장하지 마세요.")
        fields = [
            ("grade", "학년", "예: 고등학교 2학년"),
            ("desired_major", "관심 분야/진로", "예: 컴퓨터공학"),
            ("strong_subjects", "강점 과목", "예: 수학, 과학"),
            ("activities", "활동/관심사", "예: 코딩 동아리"),
            ("concern", "현재 고민", "예: 진로와 과목 선택이 고민됩니다."),
        ]
        profile = {}
        for field, label, hint in fields:
            widget = st.text_area if field == "concern" else st.text_input
            profile[field] = widget(label, key=field, placeholder=hint, disabled=waiting)
        st.button("대화와 입력 초기화", on_click=reset_screen, use_container_width=True)
    return profile


def main() -> None:
    st.set_page_config(page_title="학생 상담 챗봇", page_icon="🎓", layout="wide")
    st.title("🎓 학생 상담 챗봇")
    st.caption("OpenRouter 무료 모델 라우터(`openrouter/free`)를 사용하는 상담 도우미")

    profile = render_sidebar()
    api_key = get_api_key()
    if not api_key:
        st.error(
            "OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "Streamlit Cloud의 Secrets 또는 로컬 환경 변수에 키를 설정해 주세요."
        )
        st.stop()

    if "messages" not in st.session_state:
        st.session_state.messages = []

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    question = st.chat_input("고민이나 진로 질문을 입력하세요.", disabled="storage_request" in st.session_state)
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
