import json
import os
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib import error, parse, request

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('COUNSEL_DATA_DIR', BASE)
PROFILE = os.path.join(DATA, 'student_profile.json')
HISTORY = os.path.join(DATA, 'counsel_history.json')
PORT = int(os.environ.get('COUNSEL_PORT', '8000'))
DEFAULT_PROFILE = dict.fromkeys(('studentId', 'name', 'desiredMajor', 'strongSubjects', 'activityKeywords', 'concern'), '')
FILES = {'/': ('counsel_bot.html', 'text/html'), '/counsel_cloud.js': ('counsel_cloud.js', 'text/javascript')}
FILE_LOCK = Lock()
MODEL_LOCK = Lock()


def load(path, default):
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    fd, temp_path = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, body, kind, status=200):
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def reply(self, data, status=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode('utf-8'), 'application/json', status)

    def log_request(self, code='-', size='-'):
        self.log_message('%s %s %s', self.command, parse.urlsplit(self.path).path, code)

    def body(self):
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 64_000:
            raise ValueError('Invalid request size')
        data = json.loads(self.rfile.read(size).decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError('JSON object required')
        return data

    def do_GET(self):
        url = parse.urlsplit(self.path)
        try:
            if url.path in FILES:
                file_name, kind = FILES[url.path]
                with open(os.path.join(BASE, file_name), 'rb') as f:
                    self.send_bytes(f.read(), kind)
            elif url.path == '/api/profile':
                query = parse.parse_qs(url.query, keep_blank_values=True)
                sid = query.get('studentId', [''])[0].strip()
                name = query.get('name', [''])[0].strip()
                stored = load(PROFILE, DEFAULT_PROFILE) if sid and name else {}
                match = isinstance(stored, dict) and stored.get('studentId') == sid and stored.get('name') == name
                self.reply(stored if match else {})
            elif url.path == '/api/history':
                query = parse.parse_qs(url.query, keep_blank_values=True)
                sid = query.get('studentId', [''])[0].strip()
                name = query.get('name', [''])[0].strip()
                history = load(HISTORY, []) if sid and name else []
                self.reply([x for x in history if isinstance(x, dict) and x.get('studentId') == sid and x.get('name') == name])
            else:
                self.reply({'error': '찾을 수 없습니다.'}, 404)
        except FileNotFoundError:
            self.reply({'error': '앱 파일을 찾을 수 없습니다.'}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (OSError, ValueError):
            self.reply({'error': '파일을 읽을 수 없습니다.'}, 500)

    def do_POST(self):
        try:
            if self.headers.get('Origin') not in (None, f'http://127.0.0.1:{PORT}', f'http://localhost:{PORT}'):
                self.reply({'error': '허용되지 않은 요청입니다.'}, 403)
                return
            data = self.body()
            if self.path == '/api/profile':
                with FILE_LOCK:
                    save(PROFILE, data)
                self.reply({'ok': True})
            elif self.path == '/api/counsel':
                self.counsel(data)
            else:
                self.reply({'error': '찾을 수 없습니다.'}, 404)
        except (ValueError, TypeError):
            self.reply({'error': '입력 내용을 확인해 주세요.'}, 400)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except OSError:
            self.reply({'error': '로컬 파일에 저장할 수 없습니다.'}, 500)

    def counsel(self, data):
        sid, name, question = (data.get(key) for key in ('studentId', 'name', 'question'))
        if not all(isinstance(value, str) and value.strip() for value in (sid, name, question)):
            self.reply({'error': '학번, 이름, 질문을 입력해 주세요.'}, 400)
            return
        sid, name, question = sid.strip(), name.strip(), question.strip()
        if len(question) > 4000 or len(sid) > 40 or len(name) > 80:
            self.reply({'error': '학번, 이름 또는 질문이 너무 깁니다.'}, 400)
            return
        if not MODEL_LOCK.acquire(blocking=False):
            self.reply({'error': '다른 답변을 작성 중입니다. 완료 후 다시 시도해 주세요.'}, 429)
            return
        streaming = data.get('stream') is True
        cloud = data.get('storage') == 'cloud'
        started = False

        def event(info):
            self.wfile.write((json.dumps(info, ensure_ascii=False) + '\n').encode('utf-8'))
            self.wfile.flush()

        def failure(message, code=502):
            if started:
                event({'type': 'error', 'error': message})
            else:
                self.reply({'error': message}, code)

        try:
            profile = data.get('profile')
            if not isinstance(profile, dict):
                saved = load(PROFILE, DEFAULT_PROFILE)
                profile = saved if (not cloud and saved.get('studentId') == sid and saved.get('name') == name) else {}
            context = {key: str(profile.get(key, ''))[:600] for key in ('desiredMajor', 'strongSubjects', 'activityKeywords', 'concern')}
            prompt = '학생 프로필:\n' + json.dumps(context, ensure_ascii=False) + '\n\n질문:\n' + question
            payload = json.dumps({
                'model': 'qwen3.5:4b', 'stream': True, 'think': False,
                'options': {'num_predict': 650},
                'messages': [
                    {'role': 'system', 'content': '학생 진로 상담 도우미입니다. 한국어로 친절하고 간결하게 답하세요.'},
                    {'role': 'user', 'content': prompt},
                ],
            }, ensure_ascii=False).encode('utf-8')
            req = request.Request('http://127.0.0.1:11434/api/chat', data=payload, headers={'Content-Type': 'application/json'})
            parts = []
            finished = False
            with request.urlopen(req, timeout=120) as model:
                if streaming:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    self.close_connection = True
                    started = True
                for line in model:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if row.get('error'):
                        raise ValueError('Ollama returned an error')
                    delta = row.get('message', {}).get('content', '')
                    if delta:
                        parts.append(delta)
                        if streaming:
                            event({'type': 'delta', 'text': delta, 'progress': min(97, 4 + len(parts) * 93 // 420)})
                    if row.get('done'):
                        finished = True
                        break
            answer = ''.join(parts).strip()
            if not finished or not answer:
                failure('완성된 답변을 받지 못했습니다. 질문을 다시 보내 주세요.')
                return
            entry = {'timestamp': time.time(), 'studentId': sid, 'name': name, 'question': question, 'answer': answer}
            if not cloud:
                try:
                    with FILE_LOCK:
                        history = load(HISTORY, [])
                        history.append(entry)
                        save(HISTORY, history)
                except (OSError, ValueError, AttributeError):
                    entry['warning'] = '답변은 받았지만 로컬 기록 파일에 저장하지 못했습니다.'
            if streaming:
                event({'type': 'done', 'progress': 100, 'entry': entry})
            else:
                self.reply(entry)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except TimeoutError:
            failure('답변 시간이 초과됐습니다. 질문을 짧게 바꿔 다시 시도해 주세요.', 504)
        except error.HTTPError:
            failure('Ollama 요청이 실패했습니다. qwen3.5:4b 모델이 설치되어 있는지 확인해 주세요.')
        except error.URLError:
            failure('Ollama에 연결할 수 없습니다. Ollama가 실행 중인지 확인해 주세요.')
        except (OSError, ValueError, TypeError, AttributeError):
            failure('답변을 받는 중 문제가 발생했습니다. 다시 시도해 주세요.')
        finally:
            MODEL_LOCK.release()


if __name__ == '__main__':
    # Streamlit Cloud starts this file as a script; local Python runs the HTTP server.
    try:
        from streamlit.runtime import exists as streamlit_running
    except ImportError:
        def streamlit_running():
            return False

    if streamlit_running():
        from app import main
        main()
    else:
        print(f'학생 상담 봇: http://127.0.0.1:{PORT}/', flush=True)
        ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
