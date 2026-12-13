import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str
    port: int
    notes_dir: Path
    token_limit: int = 10_000_000
    token_pause_at: int = 5_000_000
    # 임시 한자의 음훈을 상용한자표와 에이전트로 채우는가(35). 원래 규칙은 채우지 않는 것이고,
    # znu가 2026-12-05에 시험을 앞두고 임시로 풀었다. 끄면 새로 올리지도 넣지도 않는다.
    provisional_readings: bool = True
    # v3 방식 C의 단어 에이전트(`word_agent`) 하나가 맡는 단어의 수. 잰 값은 docs/experiment.md에 있다.
    word_agent_batch: int = 5
    # v3 노트 넣기: 판별기(jev)의 확률이 이 선을 넘어야 그 형식으로 읽는다. 선을 재기 전이라 기본값이 없다.
    # 비어 있으면 늘 사람에게 묻고, "학습 노트가 아님"으로도 거절하지 않는다(명세 "v3 워크플로"의 "형식 판별").
    format_threshold: float | None = None
    # v3 노트 넣기: 화면에서 넣는 노트(파일, 붙여넣은 글) 하나의 상한(UTF-8 바이트). 넘으면 판별기에 보내기 전에 거절한다.
    # 실제 노트는 큰 것이 14KB쯤이고 노트 폴더 전체가 200KB쯤이다. 그 둘을 넉넉히 넘는 256KB다
    note_max_bytes: int = 256 * 1024
    # 공개 데모(명세 "v3 개요"의 "공개 데모"): 켜면 /api 아래의 GET·HEAD 아닌 요청을 403 `read_only`로 막고,
    # 노트 넣기의 줄도 돌리지 않는다. 기본은 꺼짐이다
    read_only: bool = False
    # 관문 아래의 사용자 인스턴스(`docs/login.md`): 비어 있지 않으면 작업꾼에게 이 목록의 모델로만 작업을 내준다.
    # 넣기에 정한 모델이나 종류의 기본 모델이 목록 밖이면 목록의 기본(`gpt-5.6-luna`가 있으면 그것)으로 바꾸고, 공급자는 기본값으로 둔다
    allowed_models: tuple[str, ...] = ()

    @property
    def database_path(self) -> Path:
        return self.data_dir / "yomori.sqlite3"

    @property
    def dictionary_path(self) -> Path:
        return self.data_dir / "jmdict.sqlite3"

    @property
    def dictionary_source_dir(self) -> Path:
        return self.data_dir / "jmdict"


def threshold_value(text: str) -> float | None:
    """`YOMORI_FORMAT_THRESHOLD`. 비었으면 None, 0과 1 사이의 수가 아니면 무엇이 틀렸는지 알린다."""
    if not text.strip():
        return None
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value <= 1:
        raise ValueError(f"YOMORI_FORMAT_THRESHOLD는 0과 1 사이의 수다(받은 값: {text!r})")
    return value


def positive(text: str, name: str, default: int) -> int:
    if not text.strip():
        return default
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value <= 0:
        raise ValueError(f"{name}는 1 이상의 정수다(받은 값: {text!r})")
    return value


def read_only_env() -> bool:
    """`YOMORI_READ_ONLY`. "1"일 때만 켠다."""
    return os.environ.get("YOMORI_READ_ONLY", "") == "1"


def get_settings() -> Settings:
    data_dir = Path(os.environ.get("YOMORI_DATA_DIR", DEFAULT_DATA_DIR)).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=data_dir,
        host=os.environ.get("YOMORI_HOST", "127.0.0.1"),
        port=int(os.environ.get("YOMORI_PORT", "8710")),
        notes_dir=Path(os.environ.get("YOMORI_NOTES_DIR", data_dir / "notes" / "N1")).expanduser().resolve(),
        token_limit=int(os.environ.get("YOMORI_TOKEN_LIMIT", "10000000")),
        token_pause_at=int(os.environ.get("YOMORI_TOKEN_PAUSE_AT", "5000000")),
        provisional_readings=os.environ.get("YOMORI_PROVISIONAL_READINGS", "1") != "0",
        word_agent_batch=positive(os.environ.get("YOMORI_WORD_AGENT_BATCH", ""), "YOMORI_WORD_AGENT_BATCH", 5),
        format_threshold=threshold_value(os.environ.get("YOMORI_FORMAT_THRESHOLD", "")),
        note_max_bytes=positive(os.environ.get("YOMORI_NOTE_MAX_BYTES", ""), "YOMORI_NOTE_MAX_BYTES", 256 * 1024),
        read_only=read_only_env(),
        allowed_models=tuple(
            name.strip() for name in os.environ.get("YOMORI_ALLOWED_MODELS", "").split(",") if name.strip()
        ),
    )
