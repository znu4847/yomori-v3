"""Google로 로그인(OpenID Connect, 승인 코드 흐름 + PKCE).

클라이언트 정보는 파일(`GatewaySettings.google_env_file`, 권한 600)의 두 줄이다. 없으면 Google 로그인은 꺼진다.

    GOOGLE_CLIENT_ID=....apps.googleusercontent.com
    GOOGLE_CLIENT_SECRET=...

ID 토큰은 관문이 TLS로 Google의 토큰 주소에서 직접 받는다. OIDC Core 3.1.3.7에 따라 이때는 서명 대신 TLS로 발급자를
믿고, `iss`, `aud`, `exp`, `nonce`를 본다. 사용자는 `sub`로 정한다. 이메일은 관리자 목록과 견주는 데만 쓰고 저장하지 않는다
(범위 `openid email`).
"""
import base64
import hashlib
import json
import secrets
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
CALLBACK_PATH = "/auth/google/callback"
# 로그인을 시작하고 돌아올 때까지 기다리는 초
PENDING_SECONDS = 600
# 기억해 두는 시작한 로그인의 수. 넘으면 오래된 것부터 버린다(로그인 없이 부를 수 있는 주소라 메모리를 묶는다)
PENDING_MAX = 2000


class LoginFailed(Exception):
    pass


@dataclass(frozen=True)
class Client:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str = ""


def read_client(path: Path, public_url: str | None) -> Client | None:
    """파일이 없거나, 다른 사용자가 읽을 수 있거나, 공개 주소가 없으면 None(Google 로그인 꺼짐)."""
    path = path.expanduser()
    if not public_url or not path.is_file():
        return None
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return None
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip('"').strip("'")
    client_id, secret = values.get("GOOGLE_CLIENT_ID"), values.get("GOOGLE_CLIENT_SECRET")
    if not client_id or not secret:
        return None
    return Client(client_id, secret, public_url + CALLBACK_PATH)


@dataclass
class Pending:
    nonce: str
    verifier: str
    created: float


class Flow:
    """로그인을 시작할 때 만든 state를 기억했다가 돌아올 때 한 번만 쓴다."""

    def __init__(self, client: Client, exchange: Callable[[Client, str, str], dict] | None = None) -> None:
        self.client = client
        self.exchange = exchange or exchange_code
        self.pending: dict[str, Pending] = {}
        self.lock = threading.Lock()

    def start(self) -> tuple[str, str]:
        """(Google로 보낼 주소, state). state는 쿠키에도 실어 같은 브라우저에서 돌아왔는지 본다."""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        now = time.time()
        with self.lock:
            for old in [key for key, item in self.pending.items() if now - item.created > PENDING_SECONDS]:
                del self.pending[old]
            while len(self.pending) >= PENDING_MAX:
                del self.pending[next(iter(self.pending))]
            self.pending[state] = Pending(nonce, verifier, now)
        query = urlencode({
            "client_id": self.client.client_id, "redirect_uri": self.client.redirect_uri, "response_type": "code",
            "scope": "openid email", "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
        })
        return f"{AUTHORIZE_URL}?{query}", state

    def finish(self, state: str | None, cookie_state: str | None, code: str | None) -> tuple[str, str | None]:
        """돌아온 요청을 확인하고 (Google의 `sub`, 확인된 이메일 또는 None)을 돌려준다. 이메일은 저장하지 않는다."""
        if not state or not code or not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
            raise LoginFailed("state가 맞지 않습니다")
        with self.lock:
            pending = self.pending.pop(state, None)
        if pending is None or time.time() - pending.created > PENDING_SECONDS:
            raise LoginFailed("로그인을 다시 시작해 주십시오")
        answer = self.exchange(self.client, code, pending.verifier)
        claims = id_claims(answer.get("id_token"))
        check_claims(claims, self.client.client_id, pending.nonce, time.time())
        email = claims.get("email") if claims.get("email_verified") is True else None
        return claims["sub"], email.lower() if isinstance(email, str) else None


def id_claims(token: object) -> dict:
    if not isinstance(token, str) or token.count(".") != 2:
        raise LoginFailed("ID 토큰이 없습니다")
    payload = token.split(".")[1]
    try:
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError as exc:
        raise LoginFailed("ID 토큰을 읽지 못했습니다") from exc


def check_claims(claims: dict, client_id: str, nonce: str, now: float) -> None:
    if claims.get("iss") not in ISSUERS:
        raise LoginFailed("발급자가 Google이 아닙니다")
    audience = claims.get("aud")
    if audience != client_id and not (isinstance(audience, list) and client_id in audience):
        raise LoginFailed("다른 클라이언트의 토큰입니다")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now:
        raise LoginFailed("토큰이 만료되었습니다")
    if not isinstance(claims.get("nonce"), str) or not secrets.compare_digest(claims["nonce"].encode(), nonce.encode()):
        raise LoginFailed("nonce가 맞지 않습니다")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise LoginFailed("sub가 없습니다")


def exchange_code(client: Client, code: str, verifier: str) -> dict:
    body = urlencode({
        "code": code, "client_id": client.client_id, "client_secret": client.client_secret,
        "redirect_uri": client.redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier,
    }).encode()
    request = Request(TOKEN_URL, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except Exception as exc:
        # 응답에는 비밀이 없지만 오류의 글은 남기지 않는다
        raise LoginFailed("Google의 토큰 주소에서 받지 못했습니다") from exc
