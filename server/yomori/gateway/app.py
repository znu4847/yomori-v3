"""관문: 로그인, 세션 쿠키, 사용자→인스턴스 프록시, 쓰기 한도. 설계는 `docs/login.md`.

요청 하나의 길: 세션 쿠키 → 사용자 → 넘기는 요청인가(`policy`) → 한도 → 그 사용자의 인스턴스(없으면 띄운다)
→ 127.0.0.1의 그 포트로 넘긴다. 어느 인스턴스로 갈지는 쿠키로만 정한다. 경로나 본문으로 다른 사용자를 고를 길이 없다.
"""
import hashlib
import html
import ipaddress
import json
import logging
import re
import secrets
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from yomori.gateway import policy
from yomori.gateway.config import GatewaySettings
from yomori.gateway.example import Example
from yomori.gateway.google import Flow, LoginFailed, read_client
from yomori.gateway.instances import Busy, Instances
from yomori.gateway.store import Full, Store

log = logging.getLogger("yomori.gateway")

COOKIE = "yomori_gw"
# 첫 화면에서 "단어장 예시"를 골랐다. 세션 쿠키보다 앞선다(처음 화면 `/choose`에서 지운다)
VIEW_COOKIE = "yomori_view"
# 데모(읽기 전용 단어장 예시)와 내 단어장. 명세 "v3 개요"의 "공개 실습" 갈래 고르기(2026-12-14)
SPACES = ("demo", "mine")
# 맨 위 띠(명세 "v3 개요" 공개 실습): 모든 방문자(관리자 빼고)가 오늘 함께 쓴 토큰 / 하루 몫, 정가 기준 가격, 다시 채워지는 때.
# 관문이 넘기는 화면(데모, 내 단어장)에 붙인다. 값은 /gw/usage에서 30초마다 받는다
USAGE_BAR = (
    "<div id='yomori-usage' role='status' style='position:fixed;top:0;left:0;right:0;height:24px;z-index:2147483646;"
    "display:flex;align-items:center;justify-content:center;padding:0 8px;font:12px/1.2 system-ui,sans-serif;"
    "background:#14141e;color:#e8e8f0;white-space:nowrap;overflow:hidden'>오늘 쓴 양을 받는 중</div>"
    # 앱의 틀(구체, 관리)은 position:fixed라 #root의 여백을 따르지 않는다. transform을 주면 #root가 그 기준이 되어 띠 밑에 놓인다
    "<style>#root{height:calc(100% - 24px)!important;margin-top:24px!important;transform:translate(0)}</style>"
    "<script>(function(){var el=document.getElementById('yomori-usage');"
    "function f(n){return n>=1e6?(n/1e6).toFixed(1).replace(/\\.0$/,'')+'M':n>=1e3?Math.round(n/1e3)+'k':String(n)}"
    "function load(){fetch('/gw/usage',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(u){"
    "var price=u.price_usd==null?'\u2014':'$'+u.price_usd.toFixed(2)+(u.estimate?' (어림)':'');"
    "var used=f(u.users_today)+' / '+f(u.users_daily)+' 토큰',wait=u.waiting?' \u00b7 오늘 몫을 다 써서 기다리는 중':'';"
    "el.textContent='모든 방문자가 오늘 함께 쓴 양 '+used+' \u00b7 정가 '+price"
    "+(u.free?' \u00b7 무료 몫':'')+' \u00b7 '+u.resets_at+'에 다시 채워짐'+wait;"
    # 좁은 화면에서 넘치면 짧게 적는다
    "if(el.scrollWidth>el.clientWidth)el.textContent='모든 방문자 오늘 '+used+' \u00b7 '+price+' \u00b7 '+u.resets_at+' 채움'+(u.waiting?' \u00b7 기다리는 중':'')"
    "}).catch(function(){})}load();setInterval(load,30000)})();</script>"
)
STATE_COOKIE = "yomori_gw_state"
# 내 단어장: 발급한 id 코드. 이 쿠키가 그 브라우저를 그 사용자로 알아보게 한다. 관문은 코드의 해시만 둔다
ID_COOKIE = "yomori_id"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 I, O, 0, 1은 뺀다
CODE_LENGTH = 20  # 32자 20개, 100비트
DEV_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")

# 넘기지 않는 머리글. 관문의 쿠키와 인증 머리글은 인스턴스에 가지 않는다
DROP_REQUEST = frozenset({
    "host", "cookie", "authorization", "proxy-authorization", "connection", "keep-alive", "transfer-encoding", "te",
    "upgrade", "content-length", "accept-encoding", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
    "x-real-ip", "forwarded",
})
DROP_RESPONSE = frozenset({
    "connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding", "set-cookie", "server",
    "date",
})


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


class Limits:
    """사용자마다 1분의 쓰기 수와 하루의 노트 수. 관문의 메모리에만 둔다(다시 띄우면 처음부터 센다)."""

    def __init__(self, settings: GatewaySettings) -> None:
        self.settings = settings
        self.lock = threading.Lock()
        self.writes: dict[int, deque[float]] = {}
        self.notes: dict[int, tuple[date, int]] = {}

    def write(self, user_id: int, now: float) -> bool:
        with self.lock:
            window = self.writes.setdefault(user_id, deque())
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= self.settings.writes_per_minute:
                return False
            window.append(now)
            return True

    def note(self, user_id: int, today: date) -> bool:
        with self.lock:
            day, count = self.notes.get(user_id, (today, 0))
            if day != today:
                count = 0
            if count >= self.settings.notes_per_day:
                return False
            self.notes[user_id] = (today, count + 1)
            return True


def new_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(raw[i:i + 5] for i in range(0, CODE_LENGTH, 5))


def code_subject(code: str | None) -> str | None:
    """코드를 사용자 표의 subject(해시)로. 모양이 맞지 않으면 None."""
    normalized = re.sub(r"[\s-]", "", (code or "").upper())
    if len(normalized) != CODE_LENGTH or any(c not in CODE_ALPHABET for c in normalized):
        return None
    return hashlib.sha256(normalized.encode()).hexdigest()


def pretty_code(code: str) -> str:
    normalized = re.sub(r"[\s-]", "", code.upper())
    return "-".join(normalized[i:i + 5] for i in range(0, len(normalized), 5))


def ip_key(text: str) -> str:
    """IP 한도의 열쇠. IPv6는 한 사람이 쉽게 바꾸는 아래 64비트를 뺀 /64로 센다."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return text[:64]
    if address.version == 6:
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


class Starts:
    """id를 만드는 것의 한도(한 시간). IP마다, 그리고 모두 합쳐서. 관문의 메모리에만 둔다."""

    def __init__(self, settings: GatewaySettings) -> None:
        self.settings = settings
        self.lock = threading.Lock()
        self.ids: dict[str, deque[float]] = {}
        self.all_ids: deque[float] = deque()
        self.swept = 0.0

    def _window(self, windows: dict[str, deque[float]], key: str, now: float) -> deque[float]:
        """그 열쇠의 지난 한 시간. 열쇠를 새로 만들지 않는다(빈 deque를 돌려준다). 오래된 열쇠는 1분에 한 번 지운다."""
        if now - self.swept > 60:
            self.swept = now
            for old in [k for k, w in windows.items() if not w or now - w[-1] > 3600]:
                del windows[old]
        window = windows.get(key, deque())
        while window and now - window[0] > 3600:
            window.popleft()
        return window

    def new_id(self, key: str, now: float) -> str | None:
        """만들어도 되면 None, 아니면 까닭("ip", "all")."""
        with self.lock:
            while self.all_ids and now - self.all_ids[0] > 3600:
                self.all_ids.popleft()
            window = self._window(self.ids, key, now)
            if len(window) >= self.settings.ids_per_ip_hour:
                return "ip"
            if len(self.all_ids) >= self.settings.ids_per_hour:
                return "all"
            self.ids[key] = window
            window.append(now)
            self.all_ids.append(now)
            return None


# 명세 "v3 워크플로"의 "토큰": 무료 몫의 조건은 API 입력과 출력을 OpenAI와 공유하는 것이다. 로그인할 때 알린다
DATA_SHARING_NOTICE = (
    "이 실습의 에이전트는 OpenAI의 데이터 공유 프로그램으로 받는 무료 몫으로 돈다. "
    "넣은 노트와 에이전트가 모델과 주고받는 내용(API 입력과 출력)은 OpenAI에 공유되고 모델 학습에 쓰일 수 있다. "
    "남에게 보이면 안 되는 내용은 넣지 않는다. 로그인하면 이에 동의한 것으로 본다."
)


# 명세 "v3 개요"의 "공개 실습": 노트가 OpenAI(학습에 쓰일 수 있음)와 jev로 간다는 것을 시작 전에 보인다
START_NOTICE = (
    "넣은 노트는 형식을 가리려고 판별 서비스(jev, typesafe.ai)에 보내고, 에이전트가 모델과 주고받는 내용(API 입력과 출력)은 "
    "OpenAI의 데이터 공유 프로그램으로 OpenAI에 공유되어 모델 학습에 쓰일 수 있다. 이메일 같은 개인 정보는 받지 않는다. "
    "남에게 보이면 안 되는 내용은 넣지 않는다."
)

def limits_text(settings: GatewaySettings) -> str:
    return (f"토큰은 사람마다 나누지 않고 사용자 전체가 하루 {settings.users_daily_tokens:,}개를 함께 쓴다(맨 위 띠). "
            f"다 쓰면 다음 날 9시(한국 시각)에 이어서 돈다. 노트는 하루 {settings.notes_per_day}개, "
            f"하나에 {settings.note_max_bytes // 1024}KB까지다.")


def inline_markdown(text: str) -> str:
    text = html.escape(text)

    def link(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        if url.startswith(("https://", "http://")):
            return f"<a href='{url}' target='_blank' rel='noopener noreferrer'>{label}</a>"
        return label  # 폴더 안의 다른 파일을 가리키는 고리는 글로만

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def render_markdown(text: str) -> str:
    """안내 문서를 보이는 만큼만: 제목, 목록, 문단, 굵게, 고리, 코드."""
    out: list[str] = []
    in_list = False
    for line in text.splitlines():
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline_markdown(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        heading = re.match(r"(#{1,6})\s+(.*)", line)
        if heading:
            level = min(len(heading.group(1)) + 1, 6)
            out.append(f"<h{level}>{inline_markdown(heading.group(2))}</h{level}>")
        elif line.strip():
            out.append(f"<p>{inline_markdown(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


def practice_notes(settings: GatewaySettings) -> list[Path]:
    """고를 수 있는 연습 노트. `practice_first`를 맨 앞에."""
    folder = settings.practice_notes
    if folder is None or not folder.is_dir():
        return []
    notes = sorted(path for path in folder.glob("*.md") if path.is_file())
    first = [path for path in notes if path.stem == settings.practice_first]
    return first + [path for path in notes if path not in first]


# 관리 화면의 넣기 방식 단추에 보이는 글. 화면이 코드(B)를 보이든 이름(카드 에이전트)을 보이든 알아본다
MODE_LABELS = {
    "v2": ("v2", "단계별 · 도구 없음"),
    "A": ("A", "단계별 · 사전 찾기"),
    "agent": ("agent", "에이전트"),
    "B": ("B", "카드 에이전트"),
    "C": ("C", "단어 에이전트"),
}


def mode_filter(allowed: tuple[str, ...]) -> bytes:
    """관리 화면의 넣기 방식 단추 가운데 관문이 받지 않는 것을 숨긴다(화면 코드를 바꾸지 않고). 관문도 그 방식은 403이다.
    모르는 글의 단추는 그대로 둔다(숨겨서 고를 것이 없어지지 않게)."""
    refused = sorted({label for mode, labels in MODE_LABELS.items() if mode not in allowed for label in labels})
    names = json.dumps(refused, ensure_ascii=False)
    return (f"<script>(function(){{var no={names};function hide(){{document.querySelectorAll('.admin-modes button')"
            ".forEach(function(b){if(no.indexOf(b.textContent.trim())>=0)b.style.display='none'})}"
            "new MutationObserver(hide).observe(document.documentElement,{childList:true,subtree:true});hide()})();</script>"
            ).encode()


def space_script(space: str) -> bytes:
    """앱이 지금 어느 쪽(데모, 내 단어장)인지. 앱은 이것으로 화면 기억(localStorage)을 쪽마다 따로 둔다.
    값은 관문이 정한 두 낱말뿐이다."""
    assert space in SPACES
    return f"<script>window.yomoriSpace={json.dumps(space)}</script>".encode()


def with_gateway_parts(content: bytes, content_type: str, head: bytes = b"", tail: bytes = b"") -> bytes:
    """관문이 넘기는 화면의 HTML에 관문의 것을 붙인다. 화면 코드는 바꾸지 않는다.
    `head`는 앱의 스크립트보다 먼저 읽히게 `</head>` 앞에, 맨 위 띠와 `tail`은 `</body>` 앞에 둔다."""
    if not content_type.startswith("text/html"):
        return content
    end = content.rfind(b"</body>")
    if end < 0:
        return content
    start = content.find(b"</head>")
    if not 0 <= start < end:
        # <head>가 없으면 띠와 함께 둔다(앱은 모듈 스크립트라 문서를 다 읽은 뒤에 돈다)
        tail, head = head + tail, b""
    content = content[:end] + USAGE_BAR.encode() + tail + content[end:]
    if head:
        content = content[:start] + head + content[start:]
    return content


def login_page(settings: GatewaySettings, google: bool, message: str = "") -> str:
    parts = ["<!doctype html><html lang='ko'><head><meta charset='utf-8'>",
             "<meta name='viewport' content='width=device-width,initial-scale=1'><title>yomori 로그인</title>",
             "<style>body{font-family:sans-serif;max-width:28rem;margin:4rem auto;padding:0 1rem}"
             "button,input{font-size:1rem;padding:.5rem}form{margin:1rem 0}</style></head><body>",
             "<h1>yomori</h1><p>로그인하면 빈 단어장에서 시작한다. 넣은 노트와 기록은 다시 들어와도 이어진다.</p>",
             f"<p id='data-sharing'><strong>알림</strong> {html.escape(DATA_SHARING_NOTICE)}</p>"]
    if message:
        parts.append(f"<p role='alert'>{html.escape(message)}</p>")
    if google:
        parts.append("<form method='get' action='/auth/google/start'><button>Google로 로그인</button></form>")
    if settings.dev_login_enabled:
        parts.append("<form method='post' action='/auth/dev'><label>개발용 로그인(이름) "
                     "<input name='name' pattern='[a-z0-9][a-z0-9-]{0,31}' required></label> <button>들어가기</button></form>")
    if not google and not settings.dev_login_enabled:
        parts.append("<p>지금은 로그인을 받지 않는다.</p>")
    parts.append("</body></html>")
    return "".join(parts)


def create_gateway(
    settings: GatewaySettings, *, google_exchange=None, pump_seconds: float = 5.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    store = Store(settings.database)
    instances = Instances(settings, store)
    example = Example(settings, store) if settings.example_dir is not None else None
    client_info = read_client(settings.google_env_file, settings.public_url)
    flow = Flow(client_info, google_exchange) if client_info else None
    limits = Limits(settings)
    starts = Starts(settings)
    store.keep_admins(settings.admin_subs)
    origins = ({settings.public_url} if settings.public else
               {f"http://127.0.0.1:{settings.port}", f"http://localhost:{settings.port}"})

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()
        await run_in_threadpool(instances.recover)
        await run_in_threadpool(instances.registry.clear_leftovers)

        def pump() -> None:
            while not stop.wait(pump_seconds):
                try:
                    instances.pump()
                except Exception:
                    log.exception("작업꾼과 정리를 돌리다 오류가 났다")

        if example is not None:
            try:
                await run_in_threadpool(example.ensure)
            except (RuntimeError, OSError):
                log.exception("단어장 예시를 띄우지 못했다. 요청이 오면 다시 해 본다")

        thread = threading.Thread(target=pump, name="gateway-pump", daemon=True)
        thread.start()
        app.state.http = httpx.AsyncClient(transport=transport, timeout=120, follow_redirects=False)
        try:
            yield
        finally:
            stop.set()
            thread.join(10)
            await app.state.http.aclose()
            await run_in_threadpool(instances.shutdown)
            if example is not None:
                await run_in_threadpool(example.stop)
            store.close()

    app = FastAPI(title="yomori gateway", lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.store, app.state.instances, app.state.limits = store, instances, limits
    app.state.example = example

    def session_user(request: Request):
        user = store.session_user(request.cookies.get(COOKIE))
        # 개발용 로그인으로 만든 세션은 공개 모드에서 받지 않는다
        if user is not None and user.provider == "dev" and not settings.dev_login_enabled:
            user = None
        if user is None and settings.start_enabled:
            subject = code_subject(request.cookies.get(ID_COOKIE))
            if subject is not None:
                user = store.find("code", subject)
        return user

    def set_id(response: Response, code: str) -> None:
        response.set_cookie(ID_COOKIE, pretty_code(code), max_age=settings.id_days * 86400, httponly=True,
                            secure=settings.public, samesite="lax", path="/")

    warned = threading.Event()

    def client_key(request: Request) -> str:
        """IP 한도의 열쇠. 소켓 뒤(Funnel)에서는 tailscaled가 붙인 X-Forwarded-For의 마지막 값이다
        (tailscaled가 붙이는 것이 마지막이라 보낸 사람이 꾸밀 수 없다)."""
        if settings.socket is not None:
            last = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
            if last:
                return ip_key(last)
            if not warned.is_set():
                warned.set()
                log.warning("X-Forwarded-For가 없다. IP 한도를 모두가 함께 쓴다")
            return "unknown"
        return request.client.host if request.client else "unknown"

    def set_session(response: Response, user) -> None:
        token = store.open_session(user, settings.session_days)
        response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                            secure=settings.public, samesite="lax", path="/")

    def origin_ok(request: Request) -> bool:
        origin = request.headers.get("origin")
        if origin is None:
            # 브라우저는 POST에 Origin을 싣는다. 공개 모드에서는 없으면 막는다(개발에서는 curl과 시험을 위해 받는다)
            return not settings.public
        return origin in origins

    def set_space(response: Response, space: str) -> None:
        """마지막에 고른 쪽. id 쿠키와 같이 오래 둔다."""
        response.set_cookie(VIEW_COOKIE, "example" if space == "demo" else "mine", max_age=settings.id_days * 86400,
                            httponly=True, secure=settings.public, samesite="lax", path="/")

    def space_of(request: Request, user) -> str:
        """데모로 갈지. 데모를 골랐거나, 아직 내 단어장이 없으면(처음 온 사람) 데모다."""
        if request.cookies.get(VIEW_COOKIE) == "example" or user is None:
            return "demo"
        return "mine"

    def practice_ready() -> bool:
        return settings.landing and example is not None

    @app.get("/example")
    def choose_example():
        """데모로 들어가는 짧은 주소(예전 첫 화면의 고리)."""
        if example is None:
            return error(404, "not_found", "그런 주소가 없다")
        response = RedirectResponse("/", status_code=303)
        set_space(response, "demo")
        return response

    @app.get("/gw/usage")
    async def usage():
        return await run_in_threadpool(instances.usage)

    @app.get("/gw/space")
    def space(request: Request):
        """앱의 메뉴에 "데모 / 내 단어장"을 두는 데 쓰는 것. 공개 실습이 아니면(관리자의 8790, 로그인 관문) 없다."""
        if not practice_ready():
            return error(404, "not_found", "그런 주소가 없다")
        user = session_user(request)
        return {"space": space_of(request, user), "has_mine": user is not None, "start": settings.start_enabled}

    @app.post("/gw/space")
    async def choose_space(request: Request):
        if not practice_ready():
            return error(404, "not_found", "그런 주소가 없다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if (refused := small_body(request)) is not None:
            return refused
        try:
            chosen = (await request.json()).get("space")
        except (ValueError, AttributeError):
            chosen = None
        if chosen not in SPACES:
            return error(400, "bad_space", "데모나 내 단어장 가운데 하나다")
        if chosen == "mine" and session_user(request) is None:
            return error(409, "no_mine", "내 단어장을 먼저 시작한다")
        response = JSONResponse({"space": chosen})
        set_space(response, chosen)
        return response

    @app.get("/gw/practice")
    def practice(request: Request):
        """시작 전에 보일 안내(노트가 가는 곳, 한도)와 실습 노트 안내(확인해 볼 것, 출처, 이용 조건), 고를 수 있는 연습 노트."""
        if not settings.start_enabled:
            return error(404, "not_found", "그런 주소가 없다")
        guide = settings.practice_guide
        notes = [{"index": index, "name": path.stem, "first": path.stem == settings.practice_first,
                  "text": path.read_text(encoding="utf-8")}
                 for index, path in enumerate(practice_notes(settings))]
        return {
            "notice": START_NOTICE, "limits": limits_text(settings), "seed": settings.seed_database is not None,
            "guide_html": render_markdown(guide.read_text(encoding="utf-8")) if guide is not None and guide.is_file() else "",
            "mode": settings.practice_mode, "notes": notes,
        }

    # 예전의 따로 된 화면은 앱으로 넘긴다(고르기는 앱의 메뉴에서 한다)
    for old in ("/choose", "/welcome", "/continue"):
        app.add_api_route(old, lambda: RedirectResponse("/", status_code=303), methods=["GET"])

    def small_body(request: Request) -> JSONResponse | None:
        """로그인 전에도 받는 짧은 본문(쪽, 연습 노트 번호). 크면 읽지 않는다."""
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > 4096:
            return error(413, "too_large", "보낸 것이 너무 크다")
        return None

    @app.post("/start")
    async def start(request: Request):
        """내 단어장을 처음 고르면: id를 발급해 쿠키에 둔다. 앱이 안내를 보이고 "시작"을 받은 뒤 부른다."""
        if not settings.start_enabled:
            return error(404, "not_found", "없는 주소다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if session_user(request) is not None:
            response = JSONResponse({"space": "mine"})
            set_space(response, "mine")
            return response
        blocked = starts.new_id(client_key(request), time.monotonic())
        if blocked is not None:
            return error(429, "too_many_ids", "이 곳에서 새 단어장을 너무 많이 만들었다. 한 시간 뒤에 다시 한다" if blocked == "ip"
                         else "지금은 새 단어장을 만드는 사람이 많다. 잠시 뒤에 다시 한다")
        code = new_code()
        try:
            await run_in_threadpool(store.user, "code", code_subject(code), settings.max_code_users)
        except Full:
            return error(503, "full", "실습 자리가 다 찼다")
        response = JSONResponse({"space": "mine"}, status_code=201)
        set_id(response, code)
        set_space(response, "mine")
        return response

    @app.post("/start/sample")
    async def start_sample(request: Request):
        """연습 노트 하나를 내 단어장에 넣는다(앱의 "연습 노트" 창에서)."""
        user = session_user(request)
        if user is None:
            return error(401, "login_required", "내 단어장을 먼저 시작한다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if not limits.write(user.id, time.monotonic()):
            return error(429, "too_many_writes", "잠시 뒤에 다시 한다")
        if (refused := small_body(request)) is not None:
            return refused
        try:
            body = await request.json()
            sample, request_key = body.get("sample"), str(body.get("request_key") or "")
        except (ValueError, AttributeError):
            sample, request_key = None, ""
        # 인스턴스의 키는 100자까지다. 앞에 "practice-"를 붙이므로 그만큼 줄인다
        request_key = request_key[:100 - len("practice-")]
        notes = practice_notes(settings)
        if not isinstance(sample, int) or isinstance(sample, bool) or not 0 <= sample < len(notes):
            return error(400, "bad_sample", "없는 연습 노트다")
        chosen = notes[sample]
        text = chosen.read_bytes()
        refused = await check_start(request, "/api/imports/note", b"", user.id, mode=settings.practice_mode)
        if refused is not None:
            return refused
        try:
            instance = await run_in_threadpool(instances.ensure, user.id, user.admin)
        except Busy:
            return error(503, "busy", "단어장 자리가 다 찼다. 잠시 뒤에 다시 한다")
        except Exception:
            log.exception("u%s의 인스턴스를 띄우지 못했다", user.id)
            return error(503, "start_failed", "단어장을 띄우지 못했다. 잠시 뒤에 다시 한다")
        try:
            # 같은 단추를 두 번 눌러도 넣기는 하나(인스턴스가 같은 키에 처음 것을 돌려준다)
            fields = {"mode": settings.practice_mode}
            if request_key:
                fields["request_key"] = f"practice-{request_key}"
            # 파일로 보내야 넣기 목록에 노트 이름(예 "JLPT N2 01.md")이 보인다. 붙여넣은 글은 이름이 없다
            answer = await app.state.http.post(instance.url + "/api/imports/note", data=fields,
                                               files={"file": (chosen.name, text, "text/markdown")})
            asked = answer.json() if answer.status_code == 200 else {}
            if isinstance(asked, dict) and asked.get("status") == "ask" and isinstance(asked.get("draft"), str):
                # 판별기가 정하지 못하면 형식을 묻는다. 연습 노트의 형식은 정해져 있어(`practice_format`) 사람이 고르는 것과
                # 같게 정해 준다
                answer = await app.state.http.post(
                    instance.url + f"/api/imports/note/{quote(asked['draft'], safe='')}/format",
                    json={"format": settings.practice_format, "mode": settings.practice_mode},
                )
        except (httpx.HTTPError, ValueError):
            return error(502, "instance_unreachable", "단어장 서버에 닿지 못했다")
        finally:
            instances.release(instance)
        try:
            body = answer.json()
        except ValueError:
            body = {}
        if answer.status_code >= 400:
            message = (body.get("message") if isinstance(body, dict) else None) or "넣지 못했다"
            return error(answer.status_code, "not_imported", message)
        return JSONResponse({"id": body.get("id") if isinstance(body, dict) else None}, status_code=201)

    @app.get("/login", response_class=HTMLResponse)
    def login(request: Request):
        if session_user(request) is not None:
            return RedirectResponse("/", status_code=303)
        return HTMLResponse(login_page(settings, flow is not None))

    @app.post("/auth/dev")
    async def dev_login(request: Request):
        if not settings.dev_login_enabled:
            return error(404, "not_found", "그런 주소가 없다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        form = await request.form()
        name = form.get("name")
        if not isinstance(name, str) or not DEV_NAME.fullmatch(name):
            return HTMLResponse(login_page(settings, flow is not None, "이름은 영소문자, 숫자, -로 32자까지"), 400)
        try:
            user = store.user("dev", name, settings.max_users, admin=f"dev:{name}" in settings.admin_subs)
        except Full:
            return HTMLResponse(login_page(settings, flow is not None, "실습 인원이 다 찼다"), 403)
        response = RedirectResponse("/", status_code=303)
        set_session(response, user)
        return response

    @app.get("/auth/google/start")
    def google_start():
        if flow is None:
            return error(404, "not_found", "Google 로그인이 꺼져 있다")
        url, state = flow.start()
        response = RedirectResponse(url, status_code=303)
        response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=settings.public,
                            samesite="lax", path="/auth/google")
        return response

    @app.get("/auth/google/callback")
    async def google_callback(request: Request, state: str | None = None, code: str | None = None):
        if flow is None:
            return error(404, "not_found", "Google 로그인이 꺼져 있다")
        try:
            subject, email = await run_in_threadpool(flow.finish, state, request.cookies.get(STATE_COOKIE), code)
            admin = f"google:{subject}" in settings.admin_subs or (email is not None and email in settings.admin_emails)
            user = store.user("google", subject, settings.max_users, admin=admin)
        except LoginFailed as exc:
            return HTMLResponse(login_page(settings, True, f"로그인하지 못했다: {exc}"), 400)
        except Full:
            return HTMLResponse(login_page(settings, True, "실습 인원이 다 찼다"), 403)
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(STATE_COOKIE, path="/auth/google")
        set_session(response, user)
        return response

    @app.post("/auth/logout")
    def logout(request: Request):
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        store.close_session(request.cookies.get(COOKIE))
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.get("/auth/me")
    async def me(request: Request):
        user = session_user(request)
        if user is None:
            return error(401, "login_required", "로그인한다")
        used = await run_in_threadpool(instances.tokens_used, user.id)
        daily = await run_in_threadpool(instances.daily, instances.admin_ids())
        answer = {"user": user.id, "provider": user.provider, "admin": user.admin, "tokens_used": used,
                  "token_budget": settings.user_token_budget,
                  # 하루 몫에 닿았으면 작업은 9시(UTC 0시)까지 기다렸다가 이어서 돈다
                  "waiting_for_reset": daily["reason"] is not None and not user.admin, "resets_at": "09:00",
                  "data_sharing": DATA_SHARING_NOTICE}
        if user.admin:
            # 관리자가 설정 파일의 YOMORI_ADMIN_SUBS에 옮겨 적을 수 있게(관문을 다시 띄워도 관리자로 남는다)
            answer["subject"] = f"{user.provider}:{user.subject}"
        return answer

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def forward(request: Request, path: str):
        full = "/" + path
        method = request.method
        api = policy.under(full, "/api")
        if example is not None and request.cookies.get(VIEW_COOKIE) == "example":
            return await forward_example(request, full)
        user = session_user(request)
        # 처음 온 사람(내 단어장이 없다)은 데모로 바로 들어간다
        if user is None and practice_ready():
            return await forward_example(request, full)
        if user is None:
            if not api and method in policy.READ_METHODS:
                return RedirectResponse("/login", status_code=303)
            return error(401, "login_required", "로그인한다")
        if not policy.allowed(method, full, user.admin):
            return error(403, "forbidden", "실습에서는 쓸 수 없는 주소다")
        body = b""
        if method not in policy.READ_METHODS:
            if not origin_ok(request):
                return error(403, "bad_origin", "다른 곳에서 온 요청이다")
            if not user.admin and not limits.write(user.id, time.monotonic()):
                return error(429, "too_many_writes", "잠시 뒤에 다시 한다")
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > settings.max_body_bytes:
                return error(413, "too_large", "보낸 것이 너무 크다")
            # 길이를 알리지 않고(chunked) 보내도 상한을 넘으면 거기서 멈춘다
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > settings.max_body_bytes:
                    return error(413, "too_large", "보낸 것이 너무 크다")
                chunks.append(chunk)
            body = b"".join(chunks)
            # 아래에서 폼을 다시 읽을 수 있게(starlette는 읽어 둔 본문을 다시 쓴다)
            request._body = body
            if policy.starts_import(method, full) and not user.admin:
                refused = await check_start(request, full, body, user.id)
                if refused is not None:
                    return refused
        try:
            instance = await run_in_threadpool(instances.ensure, user.id, user.admin)
        except Busy:
            return error(503, "busy", "단어장 자리가 다 찼다. 잠시 뒤에 다시 한다")
        try:
            return await relay(request, instance.url, full, body)
        finally:
            instances.release(instance)

    async def forward_example(request: Request, full: str) -> Response:
        """단어장 예시: 읽기만 넘긴다(서버도 읽기 전용이다)."""
        if request.method not in policy.READ_METHODS or not policy.allowed(request.method, full):
            return error(403, "read_only", "단어장 예시는 읽기만 할 수 있어요")
        try:
            base = await run_in_threadpool(example.ensure)
        except (RuntimeError, OSError):
            return error(502, "example_unreachable", "단어장 예시 서버에 닿지 못했다")
        return await relay(request, base, full, b"")

    example_url = example.url if example is not None else None

    async def relay(request: Request, base: str, full: str, body: bytes) -> Response:
        url = base + quote(full, safe="/") + (f"?{request.url.query}" if request.url.query else "")
        headers = {name: value for name, value in request.headers.items() if name.lower() not in DROP_REQUEST}
        if settings.landing and "text/html" in request.headers.get("accept", ""):
            # 화면(HTML)은 쪽마다 관문이 다르게 고친다. 브라우저가 다른 쪽에서 받아 둔 것을 304로 다시 쓰지 않게 한다
            headers = {name: value for name, value in headers.items()
                       if name.lower() not in ("if-none-match", "if-modified-since")}
        try:
            answer = await app.state.http.request(request.method, url, content=body, headers=headers)
        except httpx.HTTPError:
            return error(502, "instance_unreachable", "단어장 서버에 닿지 못했다")
        kept = {name: value for name, value in answer.headers.items() if name.lower() not in DROP_RESPONSE}
        # 인스턴스가 127.0.0.1의 절대 주소로 돌려보내면 관문의 경로로 바꾼다(안쪽 주소를 밖에 보이지 않는다)
        for name in [name for name in kept if name.lower() == "location"]:
            if kept[name].startswith(base):
                kept[name] = kept[name][len(base):] or "/"
            elif kept[name].startswith("http://127.0.0.1") or kept[name].startswith("http://localhost"):
                del kept[name]
        content = answer.content
        # 온전한 HTML 응답에만 붙인다(Range의 206, HEAD에는 붙이지 않는다)
        if settings.landing and answer.status_code == 200 and request.method == "GET":
            demo = base == example_url
            changed = with_gateway_parts(content, answer.headers.get("content-type", ""),
                                         head=space_script("demo" if demo else "mine"),
                                         tail=b"" if demo else mode_filter(settings.allowed_modes))
            if changed is not content:
                # 데모와 내 단어장은 같은 index.html(같은 ETag)을 낸다. 고친 화면은 받아 두지 않게 한다
                kept = {name: value for name, value in kept.items() if name.lower() not in ("etag", "last-modified")}
                kept["cache-control"] = "no-store"
            content = changed
        return Response(content, status_code=answer.status_code, headers=kept)

    async def check_start(
        request: Request, full: str, body: bytes, user_id: int, mode: str | None = None,
    ) -> JSONResponse | None:
        reason = await run_in_threadpool(instances.over_budget, user_id)
        if reason == "user_budget":
            return error(429, "budget", "이 계정의 실습 토큰을 다 썼다")
        if reason == "total_cap":
            return error(429, "budget", "실습 전체의 토큰 상한에 닿았다. 다음 회차를 기다린다")
        if mode is not None:
            pass
        elif policy.is_note(request.method, full):
            mode = (await request.form()).get("mode") or "v2"
        else:
            try:
                parsed = json.loads(body or b"null")
            except ValueError:
                parsed = None
            mode = parsed.get("mode") if isinstance(parsed, dict) else None
        if mode is not None and mode not in settings.allowed_modes:
            allowed = ", ".join(settings.allowed_modes)
            return error(403, "mode_not_allowed", f"실습에서 고를 수 있는 방식은 {allowed}다")
        if policy.is_note(request.method, full) and not limits.note(user_id, date.today()):
            return error(429, "too_many_notes", f"노트는 하루 {settings.notes_per_day}개까지 넣는다")
        return None

    return app


def app_from_env() -> FastAPI:
    from yomori.gateway.config import from_env

    return create_gateway(from_env())

