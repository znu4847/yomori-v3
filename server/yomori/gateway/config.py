"""관문의 설정. 모두 `YOMORI_GW_*` 환경 변수에서 읽는다. 설계는 `docs/login.md`.

관문은 사용자마다 따로 된 단어장 인스턴스(데이터 폴더, 서버 프로세스, 작업꾼)를 두고 그 앞에서 로그인과 프록시를 맡는다.
비밀값(Google 클라이언트 비밀)은 환경 변수가 아니라 파일(`google_env_file`, 권한 600)에서 읽고 어디에도 찍지 않는다.
"""
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class GatewaySettings:
    # 사용자 폴더(`users/u<id>/`)와 관문의 표(`gateway.sqlite3`)가 놓이는 곳. git 밖
    root: Path
    # 모든 인스턴스가 함께 읽는 사전(jmdict.sqlite3). 사용자 폴더에는 이 파일을 가리키는 링크만 둔다
    dictionary: Path
    # 인스턴스가 줄 화면(web/dist). 없으면 API만 준다
    web_dir: Path | None = None
    host: str = "127.0.0.1"
    port: int = 8800
    # 있으면 TCP 대신 이 유닉스 소켓에서 듣는다(Funnel 컨테이너는 이 소켓 하나만 본다)
    socket: Path | None = None
    # 공개 주소(예 https://yomori-demo.<tailnet>.ts.net). 있으면 공개 모드다: 개발용 로그인을 끄고,
    # 쿠키에 Secure를 붙이고, 쓰기 요청의 Origin이 이 주소여야 한다
    public_url: str | None = None
    # 개발용 로그인(이름만 넣으면 그 사용자). 공개 모드에서는 이 값과 상관없이 꺼진다
    dev_login: bool = False
    google_env_file: Path = Path("~/.config/yomori/google-oauth.env")
    # 인스턴스 서버가 쓸 127.0.0.1의 포트. 자리마다 MCP 등록 `<mcp_prefix><포트>`가 프로필 `yomori`에 있어야 한다
    ports: tuple[int, ...] = tuple(range(8811, 8821))
    mcp_prefix: str = "yomori-gw-"
    hermes_bin: str = "~/.local/bin/hermes"
    # 작업꾼이 내려간 뒤에도 그 작업꾼이 띄운 Hermes와 MCP 서버가 그 포트로 보낼 수 있는 시간(초).
    # 서버를 내리는 15 + Hermes 한 번의 제한 300 + 결과를 다시 보내는 6 × (10 + 보내기 하나의 제한 60)을 넉넉히 덮는다.
    # 이 동안 그 포트를 다른 사용자에게 주지 않는다
    fence_seconds: int = 900
    # 요청도 작업꾼도 없이 이만큼 지난 인스턴스는 내린다(초)
    idle_seconds: int = 900
    # 전체에서 한꺼번에 도는 작업꾼의 수. 1이면 모든 사용자가 한 줄에 선다
    max_workers: int = 1
    # 사용자 하나가 쓸 수 있는 토큰(넣기 전부의 합). 닿으면 새 노트를 받지 않고 작업꾼도 붙이지 않는다
    user_token_budget: int = 300_000
    # 모든 사용자의 토큰 합의 상한. 닿으면 모두 멈춘다
    total_token_cap: int = 3_000_000
    # 인스턴스에 주는 노트 하나의 상한(바이트, `YOMORI_NOTE_MAX_BYTES`). 카드 몇 장 분량이다
    note_max_bytes: int = 8 * 1024
    # 관문이 받는 요청 본문의 상한(바이트)
    max_body_bytes: int = 256 * 1024
    # 실습에서 고를 수 있는 넣기 방식. v2는 Hermes의 기본 프로필로 부르므로 뺀다(`docs/login.md`)
    allowed_modes: tuple[str, ...] = ("A", "B")
    writes_per_minute: int = 30
    notes_per_day: int = 5
    # 새 사용자를 이만큼까지만 받는다(실습 인원)
    max_users: int = 30
    session_days: int = 14
    python: str = sys.executable
    server_dir: Path = SERVER_DIR
    # 인스턴스와 작업꾼에 더 줄 환경(시험에서 HOME을 바꿀 때)
    extra_env: dict[str, str] = field(default_factory=dict)

    @property
    def public(self) -> bool:
        return bool(self.public_url)

    @property
    def dev_login_enabled(self) -> bool:
        return self.dev_login and not self.public

    @property
    def database(self) -> Path:
        return self.root / "gateway.sqlite3"

    @property
    def users_dir(self) -> Path:
        return self.root / "users"


def ports_value(text: str) -> tuple[int, ...]:
    """`8811-8820`이나 `8811,8812`."""
    text = text.strip()
    if "-" in text:
        low, high = (int(part) for part in text.split("-", 1))
        return tuple(range(low, high + 1))
    return tuple(int(part) for part in text.split(",") if part.strip())


def from_env(environ: dict[str, str] | None = None) -> GatewaySettings:
    env = os.environ if environ is None else environ
    root = Path(env.get("YOMORI_GW_ROOT", "~/dev/yomori-v3-data/gateway")).expanduser().resolve()

    def number(name: str, default: int) -> int:
        value = env.get(name, "").strip()
        return int(value) if value else default

    web = env.get("YOMORI_GW_WEB_DIR", "").strip()
    socket = env.get("YOMORI_GW_SOCKET", "").strip()
    ports = env.get("YOMORI_GW_PORTS", "").strip()
    return GatewaySettings(
        root=root,
        dictionary=Path(env.get("YOMORI_GW_DICTIONARY", root / "jmdict.sqlite3")).expanduser().resolve(),
        web_dir=Path(web).expanduser().resolve() if web else None,
        host=env.get("YOMORI_GW_HOST", "127.0.0.1"),
        port=number("YOMORI_GW_PORT", 8800),
        socket=Path(socket).expanduser() if socket else None,
        public_url=env.get("YOMORI_GW_PUBLIC_URL", "").strip().rstrip("/") or None,
        dev_login=env.get("YOMORI_GW_DEV_LOGIN", "") == "1",
        google_env_file=Path(env.get("YOMORI_GW_GOOGLE_ENV", "~/.config/yomori/google-oauth.env")).expanduser(),
        ports=ports_value(ports) if ports else tuple(range(8811, 8821)),
        hermes_bin=env.get("YOMORI_HERMES_BIN", "~/.local/bin/hermes"),
        idle_seconds=number("YOMORI_GW_IDLE_SECONDS", 900),
        max_workers=number("YOMORI_GW_MAX_WORKERS", 1),
        user_token_budget=number("YOMORI_GW_USER_TOKENS", 300_000),
        total_token_cap=number("YOMORI_GW_TOTAL_TOKENS", 3_000_000),
        note_max_bytes=number("YOMORI_GW_NOTE_MAX_BYTES", 8 * 1024),
        allowed_modes=tuple(m.strip() for m in env.get("YOMORI_GW_MODES", "A,B").split(",") if m.strip()),
        fence_seconds=number("YOMORI_GW_FENCE_SECONDS", 900),
        writes_per_minute=number("YOMORI_GW_WRITES_PER_MINUTE", 30),
        notes_per_day=number("YOMORI_GW_NOTES_PER_DAY", 5),
        max_users=number("YOMORI_GW_MAX_USERS", 30),
    )
