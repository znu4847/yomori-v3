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
# 인스턴스와 예시의 화면(HTML)에 붙이는 처음 화면으로 가는 고리. 화면 코드는 바꾸지 않는다
HOME_LINK = (
    b"<a href='/choose' data-yomori-home style='position:fixed;right:10px;bottom:10px;z-index:2147483647;"
    b"font:13px/1.4 sans-serif;background:rgba(20,20,30,.72);color:#fff;padding:5px 10px;border-radius:8px;"
    b"text-decoration:none'>\xec\xb2\x98\xec\x9d\x8c \xed\x99\x94\xeb\xa9\xb4</a>"
)
# 맨 위 띠(명세 "v3 개요" 공개 실습): 사용자 전체가 오늘 쓴 토큰 / 하루 몫, 정가 기준 가격, 다시 채워지는 때.
# 관문이 넘기는 화면(사용자, 예시)과 관문의 화면에 붙인다. 값은 /gw/usage에서 30초마다 받는다
USAGE_BAR = (
    "<div id='yomori-usage' role='status' style='position:fixed;top:0;left:0;right:0;height:24px;z-index:2147483646;"
    "display:flex;align-items:center;justify-content:center;padding:0 8px;font:12px/1.2 system-ui,sans-serif;"
    "background:#14141e;color:#e8e8f0;white-space:nowrap;overflow:hidden'>오늘 쓴 양을 받는 중</div>"
    "<style>#root{height:calc(100% - 24px)!important;margin-top:24px!important}</style>"
    "<script>(function(){var el=document.getElementById('yomori-usage');"
    "function f(n){return n>=1e6?(n/1e6).toFixed(1).replace(/\\.0$/,'')+'M':n>=1e3?Math.round(n/1e3)+'k':String(n)}"
    "function load(){fetch('/gw/usage',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(u){"
    "var price=u.price_usd==null?'\u2014':'$'+u.price_usd.toFixed(2)+(u.estimate?' (어림)':'');"
    "el.textContent='오늘 사용자 전체 '+f(u.users_today)+' / '+f(u.users_daily)+' 토큰 \u00b7 정가 '+price"
    "+(u.free?' \u00b7 무료 몫':'')+' \u00b7 '+u.resets_at+'에 다시 채워짐'+(u.waiting?' \u00b7 오늘 몫을 다 써서 기다리는 중':'')"
    "}).catch(function(){})}load();setInterval(load,30000)})();</script>"
)
STATE_COOKIE = "yomori_gw_state"
# 처음부터 시작: 발급한 id 코드. 이 쿠키가 그 브라우저를 그 사용자로 알아보게 한다. 관문은 코드의 해시만 둔다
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
    """id를 만드는 것과 코드를 넣어 보는 것의 한도(한 시간). IP마다, 그리고 모두 합쳐서. 관문의 메모리에만 둔다."""

    def __init__(self, settings: GatewaySettings) -> None:
        self.settings = settings
        self.lock = threading.Lock()
        self.ids: dict[str, deque[float]] = {}
        self.all_ids: deque[float] = deque()
        self.tries: dict[str, deque[float]] = {}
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

    def code_try(self, key: str, now: float) -> bool:
        with self.lock:
            window = self._window(self.tries, key, now)
            if len(window) >= self.settings.code_tries_per_ip_hour:
                return False
            self.tries[key] = window
            window.append(now)
            return True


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

PAGE_STYLE = (
    "<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1.2rem;line-height:1.6;"
    "color:#1d1d24}h1{font-size:2rem;margin-bottom:.2rem}.choices{display:grid;gap:1rem;margin:2rem 0}"
    ".choice{border:1px solid #ccd;border-radius:12px;padding:1rem 1.2rem}.choice h2{margin:.1rem 0 .4rem;font-size:1.2rem}"
    "a.button,button{display:inline-block;font-size:1rem;padding:.55rem 1.1rem;border-radius:8px;border:0;"
    "background:#2f3a8f;color:#fff;text-decoration:none;cursor:pointer}button[disabled]{background:#99a;cursor:default}"
    ".notice{font-size:.9rem;color:#444;background:#f4f4f8;border-radius:8px;padding:.6rem .8rem}"
    ".small{font-size:.85rem;color:#666}.alert{color:#8a1c1c}code.code{font-size:1.1rem;background:#eef;padding:.1rem .4rem;"
    "border-radius:6px}a.secondary{background:#667}button.link{background:none;color:#555;padding:0;font-size:.85rem;"
    "text-decoration:underline}pre{font-size:.8rem;background:#f6f6f8;padding:.6rem;overflow:auto}form{margin:.5rem 0}"
    "input{font-size:1rem;padding:.4rem;width:16rem}body{padding-top:1rem}form.note{display:inline-block;margin:.3rem .3rem 0 0}"
    "form.note button.secondary{background:#667}section.guide{border:1px solid #ccd;border-radius:10px;padding:.2rem 1rem;margin:1rem 0;font-size:.92rem}</style>"
)


def page(title: str, body: list[str]) -> str:
    return "".join(["<!doctype html><html lang='ko'><head><meta charset='utf-8'>",
                    "<meta name='viewport' content='width=device-width,initial-scale=1'>",
                    f"<title>{html.escape(title)}</title>", PAGE_STYLE, "</head><body>", *body, USAGE_BAR,
                    "</body></html>"])


def limits_text(settings: GatewaySettings) -> str:
    return (f"토큰은 사람마다 나누지 않고 사용자 전체가 하루 {settings.users_daily_tokens:,}개를 함께 쓴다(맨 위 띠). "
            f"다 쓰면 다음 날 9시(한국 시각)에 이어서 돈다. 노트는 하루 {settings.notes_per_day}개, "
            f"하나에 {settings.note_max_bytes // 1024}KB까지다.")


def landing_page(settings: GatewaySettings, signed_in: bool, message: str = "", code: str | None = None) -> str:
    """공개 실습의 첫 화면: 두 갈래."""
    parts = ["<h1>yomori</h1>",
             "<p>손으로 옮겨 적은 일본어 한자 카드 노트를 넣으면, 에이전트가 사전과 단어장 도구를 스스로 골라 쓰며 "
             "오타를 찾고, 단어를 잇고, 예문을 붙이는 학습 단어장이다.</p>"]
    if message:
        parts.append(f"<p role='alert' class='alert'>{html.escape(message)}</p>")
    parts.append("<div class='choices'>")
    if settings.example_dir is not None:
        parts.append("<section class='choice'><h2>단어장 예시</h2><p>만든 사람이 노트를 넣어 만든 단어장을 읽기 전용으로 본다. "
                     "구체 메뉴의 \"관리\" &gt; 노트 넣기에서 넣기를 열면 에이전트가 부른 도구와 그 입력·출력을 볼 수 있다.</p>"
                     "<a class='button' href='/example'>단어장 예시 보기</a></section>")
    parts.append("<section class='choice'><h2>처음부터 시작</h2>")
    if settings.start_enabled and signed_in:
        parts.append("<p>이 브라우저에는 이미 내 단어장이 있다.</p>")
        if code:
            parts.append(f"<p>내 코드 <code class='code'>{html.escape(pretty_code(code))}</code></p>")
        parts.append("<p><a class='button' href='/continue'>내 단어장으로</a> "
                     "<a class='button secondary' href='/welcome'>연습 노트 고르기</a></p>"
                     "<form method='post' action='/forget'><button class='link'>이 브라우저에서 내 단어장 잊기</button></form>")
    elif settings.start_enabled:
        parts.append("<p>빈 단어장에서 직접 노트를 넣고 에이전트가 검사하고 잇고 예문을 붙이는 과정을 본다. "
                     "들어가면 id 코드를 하나 받아 이 브라우저의 쿠키에 둔다. 이메일 같은 개인 정보는 받지 않는다.</p>"
                     f"<p class='notice'><strong>시작 전에</strong> {html.escape(START_NOTICE)}</p>"
                     f"<p class='small'>{html.escape(limits_text(settings))}</p>"
                     "<form method='post' action='/start'><button>동의하고 시작</button></form>"
                     "<p class='small'><a href='/continue'>다른 브라우저에서 받은 코드로 이어서</a></p>")
    else:
        parts.append("<p>빈 단어장에서 직접 노트를 넣고 에이전트가 일하는 과정을 보는 실습이다.</p>"
                     "<button disabled>준비 중</button>")
    parts.append("</section></div>")
    parts.append("<p class='small'>오른쪽 아래의 \"처음 화면\"으로 이 화면에 돌아온다.</p>")
    return page("yomori", parts)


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


def welcome_page(settings: GatewaySettings, code: str, message: str = "") -> str:
    """id를 받은 뒤: 코드와 연습 노트 고르기."""
    parts = ["<h1>내 단어장</h1>"]
    if message:
        parts.append(f"<p role='alert' class='alert'>{html.escape(message)}</p>")
    parts.append(f"<p>내 코드 <code class='code'>{html.escape(pretty_code(code))}</code></p>"
                 "<p class='small'>이 브라우저는 쿠키로 이 단어장을 기억한다. 다른 브라우저에서 이어서 쓰려면 이 코드를 적어 두고 "
                 "첫 화면의 \"코드로 이어서\"에 넣는다. 코드를 아는 사람은 이 단어장을 보고 쓸 수 있으니 남에게 보이지 않는다. "
                 "코드를 잃으면 되찾을 길이 없다.</p>")
    if settings.seed_database is not None:
        parts.append("<p class='small'>새 단어장은 비어 있지 않고 기본 한자 몇 자와 그 쉬운 단어로 시작한다. "
                     "연습 노트를 넣으면 그 한자에 새 단어가 붙는 것이 보인다.</p>")
    notes = practice_notes(settings)
    if notes:
        parts.append("<h2>연습 노트로 시작</h2><p>노트 하나를 골라 넣는다. "
                     f"방식 {html.escape(settings.practice_mode)}(에이전트가 도구를 골라 쓴다)로 돌고, 넣은 뒤 관리 화면에서 "
                     "에이전트가 부르는 도구와 그 입력·출력을 본다.</p>")
        guide = settings.practice_guide
        if guide is not None and guide.is_file():
            parts.append(f"<section class='guide'>{render_markdown(guide.read_text(encoding='utf-8'))}</section>")
        for index, path in enumerate(notes):
            first = path.stem == settings.practice_first
            parts.append(f"<form method='post' action='/start/sample' class='note'><input type='hidden' name='sample' "
                         f"value='{index}'><input type='hidden' name='request_key' value='{secrets.token_hex(8)}'><button{'' if first else ' class=secondary'}>{html.escape(path.stem)} 넣기</button>"
                         f"{' <strong>먼저 이것부터</strong>' if first else ''}</form>"
                         f"<details><summary class='small'>{html.escape(path.name)} 내용</summary>"
                         f"<pre>{html.escape(path.read_text(encoding='utf-8'))}</pre></details>")
    parts.append("<h2>직접 넣기</h2><p>관리 화면의 노트 넣기에 노트를 붙여 넣는다.</p>"
                 "<p><a class='button' href='/continue?to=admin'>관리 화면으로</a> "
                 "<a class='button secondary' href='/continue'>내 단어장(구체)으로</a></p>"
                 f"<p class='small'>{html.escape(limits_text(settings))}</p>")
    return page("내 단어장", parts)


def continue_page(message: str = "") -> str:
    parts = ["<h1>코드로 이어서</h1>"]
    if message:
        parts.append(f"<p role='alert' class='alert'>{html.escape(message)}</p>")
    parts.append("<form method='post' action='/continue'><label>id 코드 "
                 "<input name='code' autocomplete='off' spellcheck='false' placeholder='XXXXX-XXXXX-XXXXX-XXXXX' required>"
                 "</label> <button>이어서</button></form><p class='small'><a href='/choose'>처음 화면</a></p>")
    return page("코드로 이어서", parts)


def mode_filter(allowed: tuple[str, ...]) -> bytes:
    """관리 화면의 넣기 방식 단추 가운데 관문이 받지 않는 것을 숨긴다(화면 코드를 바꾸지 않고). 관문도 그 방식은 403이다."""
    names = json.dumps(list(allowed))
    return (f"<script>(function(){{var ok={names};function hide(){{document.querySelectorAll('.admin-modes button')"
            ".forEach(function(b){if(ok.indexOf(b.textContent.trim())<0)b.style.display='none'})}"
            "new MutationObserver(hide).observe(document.documentElement,{childList:true,subtree:true});hide()})();</script>"
            ).encode()


def with_home_link(content: bytes, content_type: str, extra: bytes = b"") -> bytes:
    """화면의 HTML에 처음 화면으로 가는 고리를 붙인다."""
    if not content_type.startswith("text/html"):
        return content
    index = content.rfind(b"</body>")
    if index < 0:
        return content
    return content[:index] + USAGE_BAR.encode() + HOME_LINK + extra + content[index:]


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

    @app.get("/example")
    def choose_example():
        if example is None:
            return error(404, "not_found", "그런 주소가 없다")
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(VIEW_COOKIE, "example", max_age=30 * 86400, httponly=True, secure=settings.public,
                            samesite="lax", path="/")
        return response

    @app.get("/gw/usage")
    async def usage():
        return await run_in_threadpool(instances.usage)

    @app.get("/choose", response_class=HTMLResponse)
    def choose(request: Request):
        if not settings.landing:
            return RedirectResponse("/login", status_code=303)
        user = session_user(request)
        response = HTMLResponse(landing_page(settings, user is not None, code=own_code(request, user)))
        response.delete_cookie(VIEW_COOKIE, path="/")
        return response

    def small_form(request: Request) -> JSONResponse | None:
        """로그인 전에도 받는 짧은 폼(코드, 연습 노트 번호). 크면 읽지 않는다."""
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > 4096:
            return error(413, "too_large", "보낸 것이 너무 크다")
        return None

    def own_code(request: Request, user) -> str | None:
        """id 코드로 들어온 사용자면 쿠키의 코드."""
        if user is None or user.provider != "code":
            return None
        return request.cookies.get(ID_COOKIE)

    @app.post("/start")
    async def start(request: Request):
        if not settings.start_enabled:
            return error(404, "not_found", "없는 주소다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if session_user(request) is not None:
            return RedirectResponse("/welcome", status_code=303)
        blocked = starts.new_id(client_key(request), time.monotonic())
        if blocked is not None:
            message = ("이 곳에서 새 단어장을 너무 많이 만들었다. 한 시간 뒤에 다시 한다" if blocked == "ip"
                       else "지금은 새 단어장을 만드는 사람이 많다. 잠시 뒤에 다시 한다")
            return HTMLResponse(landing_page(settings, False, message), status_code=429)
        code = new_code()
        try:
            await run_in_threadpool(store.user, "code", code_subject(code), settings.max_code_users)
        except Full:
            return HTMLResponse(landing_page(settings, False, "실습 자리가 다 찼다"), status_code=503)
        response = RedirectResponse("/welcome", status_code=303)
        set_id(response, code)
        response.delete_cookie(VIEW_COOKIE, path="/")
        return response

    @app.get("/welcome", response_class=HTMLResponse)
    def welcome(request: Request):
        code = own_code(request, session_user(request))
        if code is None:
            return RedirectResponse("/", status_code=303)
        response = HTMLResponse(welcome_page(settings, code))
        response.delete_cookie(VIEW_COOKIE, path="/")
        return response

    @app.post("/start/sample")
    async def start_sample(request: Request):
        user = session_user(request)
        code = own_code(request, user)
        if code is None:
            return error(401, "login_required", "처음부터 시작을 먼저 누른다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if not limits.write(user.id, time.monotonic()):
            return error(429, "too_many_writes", "잠시 뒤에 다시 한다")
        if (refused := small_form(request)) is not None:
            return refused
        form = await request.form(max_fields=4, max_part_size=1024)
        sample = str(form.get("sample", ""))
        # 인스턴스의 키는 100자까지다. 앞에 "practice-"를 붙이므로 그만큼 줄인다
        request_key = str(form.get("request_key", ""))[:100 - len("practice-")]
        notes = practice_notes(settings)
        if not sample.isdigit() or int(sample) >= len(notes):
            return error(400, "bad_sample", "없는 연습 노트다")
        chosen = notes[int(sample)]
        text = chosen.read_bytes()
        refused = await check_start(request, "/api/imports/note", b"", user.id, mode=settings.practice_mode)
        if refused is not None:
            return HTMLResponse(welcome_page(settings, code, json.loads(refused.body)["message"]),
                                status_code=refused.status_code)
        try:
            instance = await run_in_threadpool(instances.ensure, user.id, user.admin)
        except Busy:
            return HTMLResponse(welcome_page(settings, code, "단어장 자리가 다 찼다. 잠시 뒤에 다시 한다"), status_code=503)
        except Exception:
            log.exception("u%s의 인스턴스를 띄우지 못했다", user.id)
            return HTMLResponse(welcome_page(settings, code, "단어장을 띄우지 못했다. 잠시 뒤에 다시 한다"), status_code=503)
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
            return HTMLResponse(welcome_page(settings, code, "단어장 서버에 닿지 못했다"), status_code=502)
        finally:
            instances.release(instance)
        if answer.status_code >= 400:
            try:
                body = answer.json()
                message = (body.get("message") if isinstance(body, dict) else None) or "넣지 못했다"
            except ValueError:
                message = "넣지 못했다"
            return HTMLResponse(welcome_page(settings, code, message), status_code=answer.status_code)
        return RedirectResponse("/?view=admin", status_code=303)

    @app.get("/continue", response_class=HTMLResponse)
    def continue_get(request: Request, to: str | None = None):
        if session_user(request) is None:
            return HTMLResponse(continue_page()) if settings.start_enabled else RedirectResponse("/", status_code=303)
        response = RedirectResponse("/?view=admin" if to == "admin" else "/", status_code=303)
        response.delete_cookie(VIEW_COOKIE, path="/")
        return response

    @app.post("/continue")
    async def continue_post(request: Request):
        if not settings.start_enabled:
            return error(404, "not_found", "없는 주소다")
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        if not starts.code_try(client_key(request), time.monotonic()):
            return HTMLResponse(continue_page("코드를 너무 많이 넣어 보았다. 한 시간 뒤에 다시 한다"), status_code=429)
        if (refused := small_form(request)) is not None:
            return refused
        code = str((await request.form(max_fields=4, max_part_size=1024)).get("code", ""))
        subject = code_subject(code)
        user = await run_in_threadpool(store.find, "code", subject) if subject else None
        if user is None:
            return HTMLResponse(continue_page("맞는 코드가 없다"), status_code=404)
        response = RedirectResponse("/", status_code=303)
        set_id(response, code)
        response.delete_cookie(VIEW_COOKIE, path="/")
        return response

    @app.post("/forget")
    def forget(request: Request):
        if not origin_ok(request):
            return error(403, "bad_origin", "다른 곳에서 온 요청이다")
        response = RedirectResponse("/choose", status_code=303)
        response.delete_cookie(ID_COOKIE, path="/")
        return response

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
        if user is None:
            if settings.landing and full == "/" and method in policy.READ_METHODS:
                return HTMLResponse(landing_page(settings, False))
            if not api and method in policy.READ_METHODS:
                return RedirectResponse("/" if settings.landing else "/login", status_code=303)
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
            content = with_home_link(content, answer.headers.get("content-type", ""),
                                     b"" if base == example_url else mode_filter(settings.allowed_modes))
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

