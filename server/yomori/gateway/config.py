"""관문의 설정. 모두 `YOMORI_GW_*` 환경 변수에서 읽는다. 설계는 `docs/login.md`.

관문은 사용자마다 따로 된 단어장 인스턴스(데이터 폴더, 서버 프로세스, 작업꾼)를 두고 그 앞에서 로그인과 프록시를 맡는다.
비밀값(Google 클라이언트 비밀)은 환경 변수가 아니라 파일(`google_env_file`, 권한 600)에서 읽고 어디에도 찍지 않는다.
"""
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from yomori.config import threshold_value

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
    # 사용자 하나가 쓸 수 있는 토큰(넣기 전부의 합). 0이면 두지 않는다. 공개 실습은 사람마다 두지 않고 사용자 전체의
    # 하루 몫(`users_daily_tokens`) 하나로 센다(명세 "v3 개요" 공개 실습, 2026-12-14). 한 사람이 몫을 다 쓸 수 있다
    user_token_budget: int = 0
    # 모든 사용자의 토큰 합의 상한(누적, 안전장치). 0이면 두지 않는다
    total_token_cap: int = 0
    # 하루 몫(명세 "v3 워크플로"의 "토큰"). OpenAI 데이터 공유 프로그램의 무료 몫(terra, luna 합쳐 하루 10M)을
    # 이 관문 밖(개인용 8790, 실험실)과 함께 쓴다. 날은 UTC 0시(한국 9시)에 바뀐다
    daily_tokens: int = 10_000_000
    # 그 가운데 사용자들(관리자 빼고)이 합쳐 쓸 수 있는 몫
    users_daily_tokens: int = 6_000_000
    # 하루 몫의 끝에 남겨 두는 여유. 도는 작업은 끝까지 가므로(카드 한 장 약 100k) 그만큼 먼저 멈춘다
    daily_reserve: int = 300_000
    # 같은 무료 몫을 쓰는 이 관문 밖의 단어장(개인용, 실험실). 읽기만 해서 오늘 쓴 토큰을 더한다
    shared_databases: tuple[Path, ...] = ()
    # 사용자 인스턴스의 작업이 쓸 수 있는 모델(무료 몫의 모델). 인스턴스의 `YOMORI_ALLOWED_MODELS`가 된다
    allowed_models: tuple[str, ...] = ("gpt-5.6-terra", "gpt-5.6-luna")
    # 관리자: 한도에서 빠지고, 모델을 골라 넣을 수 있다. 저장소가 아니라 설정 파일(`config_file`)에서 읽는다.
    # 이메일은 Google의 확인된 이메일과 견주기만 하고 저장하지 않는다. `admin_subs`는 `google:<sub>`, `dev:<이름>`
    admin_emails: frozenset[str] = field(default_factory=frozenset, repr=False)
    admin_subs: frozenset[str] = field(default_factory=frozenset, repr=False)
    # 공개 실습(명세 "v3 개요"의 "공개 실습"): 앱의 메뉴에서 "데모"와 "내 단어장"을 고른다.
    # 단어장 예시: 이 폴더(yomori.sqlite3, jmdict.sqlite3)를 읽기 전용 서버로 127.0.0.1:`example_port`에 띄워 보인다
    example_dir: Path | None = None
    example_port: int = 8809
    # 내 단어장: 켜면 처음 고를 때 id 코드를 발급해 시드 단어장을 준다(로그인 대신). 코드는 쿠키에만 `id_days`일 둔다(화면에 보이지 않는다)
    start_enabled: bool = False
    id_days: int = 180
    # 남용 막기: 한 IP가 한 시간에 만드는 id, 모두가 한 시간에 만드는 id
    ids_per_ip_hour: int = 3
    # id 코드 사용자의 자리(로그인 사용자의 `max_users`와 따로 센다). 차면 새 id를 만들지 않는다
    max_code_users: int = 100
    ids_per_hour: int = 30
    # 새로 넣기의 "샘플"(저장소 밖의 폴더, 설정으로만 준다): 이 폴더의 .md 노트, 출처 줄이 가리킬 안내 문서,
    # 맨 앞에 둘 노트(파일 이름에서 .md를 뺀 것). 넣는 형식과 방식은 붙여넣은 글과 같다(사람이 고르고 jev가 가린다)
    practice_notes: Path | None = None
    practice_guide: Path | None = None
    practice_first: str = ""
    # 검수 샘플(오류를 일부러 섞은 노트, 명세 "v3 노트 넣기"의 "샘플"). 노트가 있는 폴더(예 `.../어휘`)를 가리킨다.
    # 그 폴더의 `*.md`만 보인다. 정답표(`index.md`)와 안내는 그 위 폴더에 두고 내보내지 않는다
    practice_check_notes: Path | None = None
    # 새 사용자의 단어장을 빈 것 대신 이 시드 단어장(yomori.sqlite3)의 사본으로 시작한다(저장소 밖, 설정으로만)
    seed_database: Path | None = None
    # 모델별 정가 단가표(JSON, 100만 토큰당 달러: {"모델": {"input": .., "cached_input": .., "cache_write": .., "output": ..}}).
    # cached_input, cache_write는 없으면 input 값. 파일이 없거나 모르는 모델이면 가격은 "—"
    prices_file: Path | None = None
    # 켜면 작업꾼을 붙일 때 공용 `yomori` 프로필에 그 포트의 MCP 등록을 더하고, 인스턴스가 내려가면 지운다.
    # 등록은 포트 자리마다 하나라서 등록 수는 `ports`의 수(최대 `max_registrations`)를 넘지 않는다
    mcp_register: bool = False
    max_registrations: int = 10
    # 인스턴스에 주는 노트 하나의 상한(바이트, `YOMORI_NOTE_MAX_BYTES`). 카드 몇 장 분량이다
    note_max_bytes: int = 8 * 1024
    # 관문이 받는 요청 본문의 상한(바이트)
    max_body_bytes: int = 256 * 1024
    # 실습에서 고를 수 있는 넣기 방식(명세 "v3 개요" 공개 실습, 2026-12-14 znu): 단계별 · 도구 없음(v2), 단계별 · 사전 찾기(A),
    # 에이전트(agent, 서버가 형식을 정한 뒤 B나 C로 바꿔 적는다). B와 C를 직접 보내는 것은 받지 않는다(`docs/login.md`)
    allowed_modes: tuple[str, ...] = ("v2", "A", "agent")
    writes_per_minute: int = 30
    notes_per_day: int = 5
    # 새 사용자를 이만큼까지만 받는다(실습 인원)
    max_users: int = 30
    session_days: int = 14
    python: str = sys.executable
    server_dir: Path = SERVER_DIR
    # 형식 판별의 선(명세 "v3 워크플로"의 "형식 판별": 가장 큰 확률이 0.8을 넘으면 묻지 않고 정하고, "학습 노트 아님"이
    # 넘으면 거절한다). 사용자 서버의 `YOMORI_FORMAT_THRESHOLD`가 된다. None이면 넘기지 않아 늘 묻는다
    format_threshold: float | None = 0.8
    # MCP 등록 뒤 작업꾼을 띄우기까지. Hermes 데몬이 프로필 설정을 다시 읽어 그 등록의 도구를 실은 것을 데몬의 로그
    # (`hermes_log`의 "MCP server '<이름>' (stdio): registered N tool(s)")로 보거나, 그 줄이 없으면 이만큼 기다린다.
    # `YOMORI_GW_MCP_WAIT`(옛 이름 `YOMORI_GW_MCP_SETTLE`)
    mcp_wait_seconds: int = 70
    hermes_log: Path = Path("~/.hermes/profiles/yomori/logs/agent.log").expanduser()
    # 인스턴스와 작업꾼에 더 줄 환경(시험에서 HOME을 바꿀 때)
    extra_env: dict[str, str] = field(default_factory=dict)

    @property
    def public(self) -> bool:
        return bool(self.public_url)

    @property
    def landing(self) -> bool:
        """공개 실습의 첫 화면(두 갈래)을 보이는가."""
        return self.example_dir is not None or self.start_enabled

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


def read_env_file(path: Path) -> dict[str, str]:
    """`이름=값` 줄. 없으면 빈 것. 값은 찍지 않는다."""
    path = path.expanduser()
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def words(text: str) -> list[str]:
    return [part.strip() for part in text.replace(",", " ").split() if part.strip()]


def from_env(environ: dict[str, str] | None = None) -> GatewaySettings:
    """서버 설정 파일(`YOMORI_GW_CONFIG`, 기본 `~/.config/yomori/gateway.env`)의 값 위에 환경 변수를 얹는다."""
    env = dict(os.environ if environ is None else environ)
    config_file = Path(env.get("YOMORI_GW_CONFIG", "~/.config/yomori/gateway.env")).expanduser()
    env = {**read_env_file(config_file), **env}
    models = tuple(words(env.get("YOMORI_GW_MODELS", "gpt-5.6-terra,gpt-5.6-luna")))
    if not models:
        # 비우면 사용자의 모델이 풀린다. 막는 쪽으로
        raise ValueError("YOMORI_GW_MODELS가 비었다")
    root = Path(env.get("YOMORI_GW_ROOT", "~/dev/yomori-v3-data/gateway")).expanduser().resolve()

    def number(name: str, default: int) -> int:
        value = env.get(name, "").strip()
        return int(value) if value else default

    def path_or_none(name: str) -> Path | None:
        value = env.get(name, "").strip()
        return Path(value).expanduser().resolve() if value else None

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
        example_dir=Path(env["YOMORI_GW_EXAMPLE_DIR"]).expanduser().resolve() if env.get("YOMORI_GW_EXAMPLE_DIR") else None,
        example_port=number("YOMORI_GW_EXAMPLE_PORT", 8809),
        start_enabled=env.get("YOMORI_GW_START", "") == "1",
        max_workers=number("YOMORI_GW_MAX_WORKERS", 1),
        user_token_budget=number("YOMORI_GW_USER_TOKENS", 0),
        total_token_cap=number("YOMORI_GW_TOTAL_TOKENS", 0),
        note_max_bytes=number("YOMORI_GW_NOTE_MAX_BYTES", 8 * 1024),
        daily_tokens=number("YOMORI_GW_DAILY_TOKENS", 10_000_000),
        users_daily_tokens=number("YOMORI_GW_USERS_DAILY", number("YOMORI_GW_USERS_DAILY_TOKENS", 6_000_000)),
        daily_reserve=number("YOMORI_GW_DAILY_RESERVE", 300_000),
        shared_databases=tuple(Path(path).expanduser() for path in env.get("YOMORI_GW_SHARED_DATABASES", "").split(":")
                               if path.strip()),
        allowed_models=models,
        admin_emails=frozenset(word.lower() for word in words(env.get("YOMORI_ADMIN_EMAILS", ""))),
        admin_subs=frozenset(words(env.get("YOMORI_ADMIN_SUBS", ""))),
        allowed_modes=tuple(m.strip() for m in env.get("YOMORI_GW_MODES", "v2,A,agent").split(",") if m.strip()),
        fence_seconds=number("YOMORI_GW_FENCE_SECONDS", 900),
        writes_per_minute=number("YOMORI_GW_WRITES_PER_MINUTE", 30),
        notes_per_day=number("YOMORI_GW_NOTES_PER_DAY", 5),
        max_users=number("YOMORI_GW_MAX_USERS", 30),
        ids_per_ip_hour=number("YOMORI_GW_IDS_PER_IP_HOUR", 3),
        max_code_users=number("YOMORI_GW_MAX_CODE_USERS", 100),
        ids_per_hour=number("YOMORI_GW_IDS_PER_HOUR", 30),
        mcp_register=env.get("YOMORI_GW_MCP_REGISTER", "") == "1",
        practice_notes=path_or_none("YOMORI_GW_PRACTICE_NOTES"),
        practice_guide=path_or_none("YOMORI_GW_PRACTICE_GUIDE"),
        practice_first=env.get("YOMORI_GW_PRACTICE_FIRST", "").strip(),
        practice_check_notes=path_or_none("YOMORI_GW_PRACTICE_CHECK_NOTES"),
        seed_database=path_or_none("YOMORI_GW_SEED"),
        prices_file=Path(env.get("YOMORI_GW_PRICES", "~/.config/yomori/prices.json")).expanduser(),
        format_threshold=threshold_value(env.get("YOMORI_GW_FORMAT_THRESHOLD", "0.8")),
        mcp_wait_seconds=number("YOMORI_GW_MCP_WAIT", number("YOMORI_GW_MCP_SETTLE", 70)),
        hermes_log=Path(env.get("YOMORI_GW_HERMES_LOG", "~/.hermes/profiles/yomori/logs/agent.log")).expanduser(),
    )
