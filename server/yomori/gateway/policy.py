"""관문이 인스턴스로 넘기는 요청. 넘기는 것만 적는다(나머지는 403).

- 작업꾼과 MCP 도구의 주소(`/api/agent/tasks/*`의 쓰기, `/api/tools/*`)는 관문을 지나지 않는다. 작업꾼과 MCP 서버는
  호스트에서 인스턴스의 127.0.0.1 포트로 바로 부른다
- 실험실(`/api/lab/*`)과 모델·공급자를 고르는 넣기(`POST /api/imports`, `/api/imports/upload`)는 넘기지 않는다.
  실습의 넣기는 화면의 노트 넣기(`/api/imports/note`)뿐이고 모델은 작업꾼의 기본값이다
- 판정(`/api/experiment/judgments`)과 노트 고침의 동기화(`/api/fixes/applied`)도 실습의 몫이 아니라 넘기지 않는다
"""
import re

READ_METHODS = frozenset({"GET", "HEAD"})

# 단어 상세의 "단어장에 넣기". 넣기를 새로 시작하므로 STARTS에도 든다
OUTSIDE_IMPORT = r"/api/words/\d{1,12}/outside/\d{1,12}/import"

WRITES = [re.compile(pattern) for pattern in (
    r"/api/imports/note",
    r"/api/imports/note/[A-Za-z0-9_-]{1,100}/format",
    r"/api/imports/\d{1,12}/cancel",
    r"/api/kanji/[^/]{1,8}/confirm",
    r"/api/words/\d{1,12}/confirm",
    r"/api/fixes/\d{1,12}/apply",
    r"/api/fixes/\d{1,12}/confirm",
    # 넣기에서 확정하기(명세 "v3 노트 넣기"): 관련어와 예문의 맞음
    r"/api/relations/\d{1,12}/confirm",
    r"/api/examples/\d{1,12}/confirm",
    # 단어 상세의 "단어장에 넣기"(명세 "화면/v3 단어 상세"): 단어장에 없는 말 하나를 노트 한 줄로 넣는다
    OUTSIDE_IMPORT,
)]

# 넣기에서 확정하기의 지우기. 내 단어장에서만 넘는다(데모는 읽기 말고는 모두 막는다)
DELETES = [re.compile(pattern) for pattern in (
    r"/api/relations/\d{1,12}",
    r"/api/examples/\d{1,12}",
)]

# 넣기를 새로 시작하는(토큰을 쓰게 하는) 주소. 예산과 하루 수를 본다
STARTS = [re.compile(r"/api/imports/note"), re.compile(r"/api/imports/note/[A-Za-z0-9_-]{1,100}/format"),
          re.compile(OUTSIDE_IMPORT)]
NOTE = re.compile(r"/api/imports/note")

READ_DENIED = ("/api/lab", "/api/tools", "/api/agent/tasks/claim")

# 관리자만: 모델과 공급자를 골라 넣기(유료 몫의 모델을 시험할 때), 판정
ADMIN_WRITES = [re.compile(pattern) for pattern in (
    r"/api/imports", r"/api/imports/upload", r"/api/experiment/judgments",
)]


def safe_path(path: str) -> bool:
    """`..`, `.`, 빈 마디, 역슬래시가 없는 경로만. 관문이 본 경로와 인스턴스가 받는 경로가 같게."""
    if not path.startswith("/") or "\\" in path or "\x00" in path:
        return False
    parts = path.split("/")[1:]
    return all(part not in (".", "..") for part in parts) and "" not in parts[:-1]


def under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def allowed(method: str, path: str, admin: bool = False) -> bool:
    if not safe_path(path):
        return False
    api = under(path, "/api")
    if method in READ_METHODS:
        return not any(under(path, prefix) for prefix in READ_DENIED)
    if api and method == "DELETE":
        return any(pattern.fullmatch(path) for pattern in DELETES)
    if not api or method != "POST":
        return False
    return any(pattern.fullmatch(path) for pattern in WRITES + (ADMIN_WRITES if admin else []))


def starts_import(method: str, path: str) -> bool:
    return method == "POST" and any(pattern.fullmatch(path) for pattern in STARTS)


def is_note(method: str, path: str) -> bool:
    return method == "POST" and NOTE.fullmatch(path) is not None


def is_outside_import(method: str, path: str) -> bool:
    """단어 상세의 "단어장에 넣기". 노트 한 줄을 정해진 방식(A, 워크플로 + 에이전트)으로 넣는 넣기의 시작이다."""
    return method == "POST" and re.fullmatch(OUTSIDE_IMPORT, path) is not None
