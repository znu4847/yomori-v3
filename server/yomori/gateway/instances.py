"""사용자마다 따로 된 단어장 인스턴스: 데이터 폴더, 서버 프로세스(127.0.0.1의 자기 포트), 필요할 때만 붙는 작업꾼.

실험실(`tools/experiment lab new`)의 넣기마다 따로 두던 장치를 사용자마다로 옮긴 것이다. 격리는 프로세스와 데이터베이스로 얻는다.
사용자 사이에 함께 쓰는 것은 읽기 전용 사전 파일과 Hermes 프로필 `yomori`(그 MCP 등록)뿐이다(`docs/login.md`의 "남는 위험").

- 인스턴스는 그 사용자의 요청이 오면 띄우고, 요청도 작업꾼도 없이 `idle_seconds`가 지나면 내린다
- 포트는 `ports`의 자리 가운데 하나를 빌린다. 자리마다 MCP 등록 `<mcp_prefix><포트>`가 있고 작업꾼은 그 등록을 쓴다.
  작업꾼과 그것이 띄운 Hermes(따로 된 세션이라 작업꾼을 죽여도 남는다)는 작업꾼이 내려간 뒤에도 `fence_seconds` 동안
  그 포트로 보낼 수 있다. 그래서 포트마다 울타리(마지막 작업꾼 활동 + `fence_seconds`)를 표에 두고, 울타리가 지나기 전에는
  그 포트를 다른 사용자에게 주지 않는다. 관문을 다시 띄워도 울타리는 이어진다
- 작업꾼은 전체에서 `max_workers`개까지 돈다. 기다린 차례대로 붙인다
"""
import json
import logging
import os
import signal
import socket
import sqlite3
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from yomori.gateway.config import GatewaySettings
from yomori.gateway.registry import Registry
from yomori.gateway.store import Store

log = logging.getLogger("yomori.gateway")

# 작업꾼이 내려간 뒤 같은 인스턴스에 다시 붙이기까지 기다리는 초(받을 작업이 아직 없을 때 헛돌지 않게)
WORKER_COOLDOWN = 20
READY_SECONDS = 30


class Busy(Exception):
    """빌려줄 포트가 없다. 잠시 뒤에 다시."""


@dataclass
class Instance:
    user_id: int
    port: int
    folder: Path
    server: subprocess.Popen
    last_used: float
    worker: subprocess.Popen | None = None
    worker_ended: float = -1e18
    waiting_since: float | None = None
    # 하루 몫에 닿아 작업꾼에 SIGTERM을 보냈다(한 번만 보낸다)
    stopping: bool = False
    # 이 인스턴스로 가는 중인 요청의 수. 0이 아니면 내리지도 포트를 넘기지도 않는다
    inflight: int = 0
    # 관리자의 인스턴스: 하루 몫과 예산에서 빠지고 모델을 고를 수 있다
    admin: bool = False

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def worker_running(self) -> bool:
        return self.worker is not None and self.worker.poll() is None


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def get_status(instance: Instance) -> dict | None:
    try:
        with urlopen(instance.url + "/api/status", timeout=3) as response:
            return json.loads(response.read())
    except Exception:
        return None


def clean_env(extra: dict[str, str]) -> dict[str, str]:
    """관문의 환경에서 `YOMORI_*`와 비밀이 될 만한 것을 뺀다. 인스턴스에 실험실의 피어나 관문의 설정이 새지 않게."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("YOMORI_", "GOOGLE_")) and key != "JEV_API_KEY"}
    env.update(extra)
    return env


class Instances:
    def __init__(self, settings: GatewaySettings, store: Store | None = None) -> None:
        self.settings = settings
        self.store = store or Store(settings.database)
        self.lock = threading.Lock()  # instances와 포트를 고를 때
        self.user_locks: dict[int, threading.Lock] = {}
        self.instances: dict[int, Instance] = {}
        self.reserved: set[int] = set()  # 띄우는 중인 포트
        self._total: tuple[float, int] = (0.0, 0)
        self._daily: tuple[float, dict] = (-1e18, {})
        self._last_wake = -1e18
        self._usage: tuple[float, dict] = (-1e18, {})
        # 띠를 셈하는 것은 한 번에 하나(나머지는 그 결과를 기다린다)
        self._usage_lock = threading.Lock()
        self.registry = Registry(settings)

    # 폴더

    def folder(self, user_id: int) -> Path:
        return self.settings.users_dir / f"u{int(user_id)}"

    def prepare(self, user_id: int, admin: bool = False) -> Path:
        """빈 단어장(마이그레이션), 노트 폴더, 공유 사전을 가리키는 링크. 이미 있으면 마이그레이션만 한다."""
        folder = self.folder(user_id)
        (folder / "notes").mkdir(parents=True, exist_ok=True)
        (folder / "logs").mkdir(exist_ok=True)
        (folder / "tmp").mkdir(exist_ok=True)
        folder.chmod(0o700)
        database = folder / "yomori.sqlite3"
        if self.settings.seed_database is not None and not database.exists():
            copy_seed(self.settings.seed_database, database)
        link = folder / "jmdict.sqlite3"
        if not link.is_symlink() and not link.exists():
            link.symlink_to(self.settings.dictionary)
        subprocess.run(
            [self.settings.python, "-m", "alembic", "upgrade", "head"], cwd=self.settings.server_dir,
            env=self.server_env(folder, 0, admin), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        return folder

    def server_env(self, folder: Path, port: int, admin: bool = False) -> dict[str, str]:
        s = self.settings
        env = clean_env(s.extra_env)
        env.update({
            "YOMORI_DATA_DIR": str(folder), "YOMORI_NOTES_DIR": str(folder / "notes"),
            "YOMORI_HOST": "127.0.0.1", "YOMORI_PORT": str(port),
            "YOMORI_NOTE_MAX_BYTES": str(s.note_max_bytes),
        })
        if s.format_threshold is not None:
            env["YOMORI_FORMAT_THRESHOLD"] = str(s.format_threshold)
        if admin:
            # 관리자의 단어장은 개인용과 같은 기본 한도다(관문의 하루 몫에서 빠진다)
            env.update({"YOMORI_TOKEN_LIMIT": str(s.daily_tokens), "YOMORI_TOKEN_PAUSE_AT": str(s.daily_tokens)})
        else:
            if not s.allowed_models:
                raise ValueError("사용자 인스턴스의 모델 허용 목록이 비었다")
            env.update({
                # 서버의 하루치 멈춤 선: 사용자의 예산이 있으면 그것, 없으면 사용자 전체의 하루 몫. 하루 몫은 관문이
                # 작업꾼을 붙이기 전에 사용자 전체의 합으로 본다
                "YOMORI_TOKEN_LIMIT": str(s.user_token_budget or s.users_daily_tokens),
                "YOMORI_TOKEN_PAUSE_AT": str(s.user_token_budget or s.users_daily_tokens),
                # 서버가 작업꾼에게 이 모델로만 작업을 내준다(무료 몫의 모델)
                "YOMORI_ALLOWED_MODELS": ",".join(s.allowed_models),
            })
        if s.web_dir is not None:
            env["YOMORI_WEB_DIR"] = str(s.web_dir)
        # `YOMORI_*`는 위에서 빠지므로 관문의 단가표(넣기 화면의 가격)를 따로 넘긴다. 형식 판별 기준은 위에서 넘겼다
        if s.prices_file is not None and s.prices_file.is_file():
            env["YOMORI_PRICES"] = str(s.prices_file)
        return env

    def worker_env(self, instance: Instance) -> dict[str, str]:
        s = self.settings
        env = clean_env(s.extra_env)
        env.update({
            "YOMORI_HOST": "127.0.0.1", "YOMORI_PORT": str(instance.port),
            "YOMORI_HERMES_BIN": str(Path(s.hermes_bin).expanduser()), "YOMORI_HERMES_TIMEOUT": "300",
            # 이 포트를 가리키는 등록. 이 자리를 빌린 사용자의 서버에만 닿는다
            "YOMORI_MCP_SERVER": f"{s.mcp_prefix}{instance.port}",
            # 작업꾼이 Hermes를 부르는 임시 폴더를 사용자 폴더 안에 둔다. Hermes 세션의 cwd로 누구의 것인지 안다(맨 위 띠의 가격)
            "TMPDIR": str(instance.folder / "tmp"),
        })
        # Hermes 응답 스트림의 유휴 기준(작업꾼이 Hermes에 넘긴다)과, `YOMORI_*`는 위에서 빠지므로 이 둘만 넘긴다.
        # 운영자가 관문에 정한 작업꾼의 luna 자리 모델(명세 "v3 개요" 공개 실습: gpt-6-luna). terra 자리(`YOMORI_HERMES_HEAVY_MODEL`)는 넘기지 않는다
        for name in ("YOMORI_HERMES_STREAM_IDLE", "YOMORI_HERMES_MODEL"):
            if os.environ.get(name):
                env[name] = os.environ[name]
        return env

    # 토큰

    def tokens_used(self, user_id: int, strict: bool = False) -> int:
        """`strict`면 읽지 못했을 때 예산을 넘은 것으로 친다(넣기를 막는 쪽으로)."""
        database = self.folder(user_id) / "yomori.sqlite3"
        if not database.is_file():
            return 0
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
            try:
                return int(connection.execute("SELECT COALESCE(SUM(tokens), 0) FROM token_use").fetchone()[0])
            finally:
                connection.close()
        except sqlite3.Error:
            return 1 << 62 if strict else 0

    def tokens_today(self, database: Path, since: str) -> int:
        """그 단어장이 `since`(UTC, `YYYY-MM-DD HH:MM:SS`) 뒤에 쓴 토큰. 읽지 못하면 하루 몫을 넘은 것으로 친다."""
        if not database.is_file():
            return 0
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
            try:
                return int(connection.execute(
                    "SELECT COALESCE(SUM(tokens), 0) FROM token_use WHERE used_at >= ?", (since,),
                ).fetchone()[0])
            finally:
                connection.close()
        except sqlite3.Error:
            return 1 << 62

    def daily(self, admins: frozenset[int] = frozenset(), max_age: float = 15) -> dict:
        """오늘(UTC 0시부터) 쓴 토큰: 사용자들(관리자 빼고), 그 밖(관리자, 이 관문 밖의 단어장)과 멈출지(`reason`)."""
        stamp, cached = self._daily
        if time.monotonic() - stamp < max_age and cached.get("admins") == admins:
            return cached
        since = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        users_dir = self.settings.users_dir
        ids = [int(p.name[1:]) for p in users_dir.glob("u*") if p.name[1:].isdigit()] if users_dir.is_dir() else []
        users = others = 0
        broken: set[int] = set()
        for user_id in ids:
            used = self.tokens_today(self.folder(user_id) / "yomori.sqlite3", since)
            if used >= 1 << 62:
                # 읽지 못한 단어장(마이그레이션 중 등)은 그 사용자만 멈춘다. 모두를 멈추지 않는다
                broken.add(user_id)
            elif user_id in admins:
                others += used
            else:
                users += used
        others += sum(self.tokens_today(path, since) for path in self.settings.shared_databases)
        s = self.settings
        reason = None
        if users >= s.users_daily_tokens - s.daily_reserve:
            reason = "users_daily"
        elif users + others >= s.daily_tokens - s.daily_reserve:
            reason = "daily"
        state = {"users": users, "others": others, "reason": reason, "since": since, "admins": admins,
                 "broken": frozenset(broken)}
        self._daily = (time.monotonic(), state)
        return state

    def usage(self, max_age: float = 15) -> dict:
        """맨 위 띠: 사용자 전체(관리자 빼고)가 오늘 쓴 토큰, 하루 몫, 정가 기준 가격.

        가격은 Hermes 세션 DB(`state.db`)의 입력·캐시 읽기·캐시 쓰기·출력 토큰으로 센다. 사용자 작업꾼의 임시 폴더(TMPDIR)가
        사용자 폴더 안이라 세션의 cwd로 누구의 세션인지 안다. 모델의 단가를 모르면 가격은 None. 세션에서 찾은 양이
        장부(token_use)의 합보다 많이 적으면 어림(`estimate`)으로 표시한다."""
        with self._usage_lock:
            stamp, cached = self._usage
            if time.monotonic() - stamp < max_age:
                return cached
            return self._count_usage()

    def _count_usage(self) -> dict:
        """`self._usage_lock`을 쥐고 부른다."""
        admins = self.admin_ids()
        daily = self.daily(admins)
        since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        prefix = str(self.settings.users_dir) + os.sep
        models: dict[str, list[int]] = {}
        for database in hermes_state_databases():
            try:
                connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
                try:
                    rows = connection.execute(
                        "SELECT cwd, model, input_tokens, cache_read_tokens, cache_write_tokens, output_tokens"
                        " FROM sessions WHERE started_at >= ? AND cwd LIKE ?", (since, prefix.replace("%", "") + "%"),
                    ).fetchall()
                finally:
                    connection.close()
            except sqlite3.Error:
                continue
            for cwd, model, fresh, cached_in, written, output in rows:
                if not cwd.startswith(prefix):
                    continue
                owner = cwd[len(prefix):].split(os.sep, 1)[0]
                if not owner[1:].isdigit() or int(owner[1:]) in admins:
                    continue
                total = models.setdefault(model or "", [0, 0, 0, 0])
                # 입력, 캐시 읽기, 캐시 쓰기, 출력(추론이 들어 있다)
                total[0] += fresh or 0
                total[1] += cached_in or 0
                total[2] += written or 0
                total[3] += output or 0
        prices = read_prices(self.settings.prices_file)
        price: float | None = 0.0
        for model, (fresh, cached_in, written, output) in models.items():
            unit = prices.get(model)
            if unit is None:
                price = None
                break
            # 캐시 쓰기의 값이 없으면 입력 값으로 본다
            price += (fresh * unit["input"] + cached_in * unit.get("cached_input", unit["input"])
                      + written * unit.get("cache_write", unit["input"]) + output * unit["output"]) / 1_000_000
        counted = sum(sum(value) for value in models.values())
        state = {
            "users_today": daily["users"], "users_daily": self.settings.users_daily_tokens,
            "price_usd": None if price is None else round(price, 4),
            "estimate": counted < 0.9 * daily["users"],
            "free": all(model in self.settings.allowed_models for model in models),
            "waiting": daily["reason"] is not None, "resets_at": "09:00",
        }
        self._usage = (time.monotonic(), state)
        return state

    def admin_ids(self) -> frozenset[int]:
        return frozenset(user.id for user in self.store.users() if user.admin)

    def total_tokens(self, max_age: float = 15) -> int:
        stamp, total = self._total
        if time.monotonic() - stamp < max_age:
            return total
        users = self.settings.users_dir
        ids = [int(path.name[1:]) for path in users.glob("u*") if path.name[1:].isdigit()] if users.is_dir() else []
        total = sum(self.tokens_used(user_id, strict=True) for user_id in ids)
        self._total = (time.monotonic(), total)
        return total

    def over_budget(self, user_id: int) -> str | None:
        """넘었으면 까닭(`user_budget`, `total_cap`)."""
        budget, cap = self.settings.user_token_budget, self.settings.total_token_cap
        if budget and self.tokens_used(user_id, strict=True) >= budget:
            return "user_budget"
        if cap and self.total_tokens() >= cap:
            return "total_cap"
        return None

    # 띄우고 내리기

    def user_lock(self, user_id: int) -> threading.Lock:
        with self.lock:
            return self.user_locks.setdefault(user_id, threading.Lock())

    def ensure(self, user_id: int, admin: bool = False) -> Instance:
        """그 사용자의 인스턴스. 없으면 띄운다(몇 초). 돌려준 인스턴스는 `release`할 때까지 내리지 않는다.

        서버만 죽고 작업꾼이 남았으면 같은 포트(그 사용자의 자리)에 서버를 다시 띄운다. 포트를 바꾸지 않는다."""
        with self.user_lock(user_id):
            with self.lock:
                instance = self.instances.get(user_id)
                if instance is not None and instance.server.poll() is None:
                    if instance.admin == admin or instance.worker_running() or instance.inflight:
                        instance.last_used = time.monotonic()
                        instance.inflight += 1
                        return instance
                    # 관리자인지가 바뀌었다(설정을 바꾸고 다시 로그인했다). 서버의 환경이 다르므로 같은 포트에 다시 띄운다
                    terminate(instance.server)
                    self.store.remove_process(instance.server.pid)
                if instance is not None:
                    # 같은 포트에 다시 띄우는 동안 이 인스턴스를 내리지도 포트를 넘기지도 않는다
                    port = instance.port
                    instance.inflight += 1
                    self.reserved.add(port)
                else:
                    port = self._claim_port(user_id)
            try:
                started = self._start(user_id, port, keep=instance, admin=admin)
            except BaseException:
                if instance is not None:
                    with self.lock:
                        instance.inflight -= 1
                raise
            finally:
                with self.lock:
                    self.reserved.discard(port)
            return started

    def release(self, instance: Instance) -> None:
        with self.lock:
            instance.inflight -= 1
            instance.last_used = time.monotonic()

    def _fenced_for(self, port: int, user_id: int, leases: dict[int, tuple[int, float]], wall: float) -> bool:
        """다른 사용자의 울타리가 아직 지나지 않은 포트."""
        lease = leases.get(port)
        return lease is not None and lease[0] != user_id and lease[1] > wall

    def _claim_port(self, user_id: int) -> int:
        """`self.lock`을 쥐고 부른다. 그 사용자가 쓰던 자리를 먼저, 다음으로 울타리가 없거나 지난 빈 자리."""
        wall = time.time()
        leases = self.store.leases()
        used = {instance.port for instance in self.instances.values()} | self.reserved
        own = [port for port, (owner, _fence) in leases.items() if owner == user_id]
        for port in [*own, *self.settings.ports]:
            if (port in self.settings.ports and port not in used and not self._fenced_for(port, user_id, leases, wall)
                    and not port_open(port)):
                return self._take(port, user_id)
        # 빈 자리가 없으면 쉬는 인스턴스 가운데 가장 오래 쉰 것을 내린다. 요청이 가는 중이거나, 작업꾼이 돌거나,
        # 할 일이 남았거나, 작업꾼의 울타리가 남은 것은 내리지 않는다
        idle = sorted(
            (i for i in self.instances.values()
             if i.inflight == 0 and not i.worker_running() and i.waiting_since is None
             and i.port not in self.reserved and not self._fenced_for(i.port, user_id, leases, wall)),
            key=lambda i: i.last_used,
        )
        if not idle:
            raise Busy()
        victim = idle[0]
        self._stop(victim)
        return self._take(victim.port, user_id)

    def _take(self, port: int, user_id: int) -> int:
        """`self.lock`을 쥐고 부른다. 이 자리를 이 사용자의 것으로 적는다(울타리는 작업꾼을 붙일 때 세운다)."""
        self.reserved.add(port)
        lease = self.store.leases().get(port)
        if lease is None or lease[0] != user_id:
            self.store.set_lease(port, user_id, 0.0)
        return port

    def _start(self, user_id: int, port: int, keep: Instance | None = None, admin: bool = False) -> Instance:
        folder = self.prepare(user_id, admin)
        # 누가 이미 이 포트에서 듣고 있으면 띄우지 않는다. 그 서버가 대신 답해 남의 단어장에 붙는 것을 막는다
        if port_open(port):
            raise Busy()
        log_file = (folder / "logs" / "server.log").open("ab")
        try:
            server = subprocess.Popen(
                [self.settings.python, "-m", "yomori"], cwd=self.settings.server_dir,
                env=self.server_env(folder, port, admin), stdout=log_file, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
        finally:
            log_file.close()
        self.store.add_process(server.pid, proc_start(server.pid), port, user_id, "server")
        instance = keep if keep is not None else Instance(user_id, port, folder, server, time.monotonic(), admin=admin)
        candidate = Instance(user_id, port, folder, server, time.monotonic())
        deadline = time.monotonic() + READY_SECONDS
        while time.monotonic() < deadline:
            if server.poll() is not None:
                break
            if get_status(candidate) is not None:
                # 뜬 것이 방금 띄운 프로세스인지: 그 프로세스가 살아 있고 포트를 쥐고 있다
                if server.poll() is not None:
                    break
                with self.lock:
                    instance.server, instance.last_used, instance.admin = server, time.monotonic(), admin
                    if keep is None:
                        instance.inflight += 1
                    self.instances[user_id] = instance
                log.info("인스턴스 u%s를 %s에 띄웠다", user_id, port)
                return instance
            time.sleep(0.2)
        terminate(server)
        self.store.remove_process(server.pid)
        raise RuntimeError(f"u{user_id}의 서버가 뜨지 않았다. {folder / 'logs' / 'server.log'}")

    def _drop(self, instance: Instance) -> None:
        if self.instances.get(instance.user_id) is instance:
            del self.instances[instance.user_id]

    def _stop(self, instance: Instance) -> None:
        """`self.lock`을 쥐고 부른다. 작업꾼이 돌면 부르지 않는다."""
        self._drop(instance)
        terminate(instance.server)
        self.store.remove_process(instance.server.pid)
        log.info("인스턴스 u%s(%s)를 내렸다", instance.user_id, instance.port)

    def touch(self, user_id: int) -> None:
        with self.lock:
            if (instance := self.instances.get(user_id)) is not None:
                instance.last_used = time.monotonic()

    # 작업꾼과 정리. 관문의 스레드가 몇 초마다 부른다

    def running_workers(self) -> int:
        return sum(1 for instance in self.instances.values() if instance.worker_running())

    def fence(self, instance: Instance, wall: float | None = None) -> None:
        """이 포트에 이 사용자의 작업꾼 활동이 지금부터 `fence_seconds` 동안 남을 수 있다."""
        wall = time.time() if wall is None else wall
        self.store.set_lease(instance.port, instance.user_id, wall + self.settings.fence_seconds)

    def start_worker(self, instance: Instance) -> None:
        # 울타리를 먼저 세운다. 작업꾼이 뜬 뒤에 관문이 죽어도 이 포트는 남에게 가지 않는다
        self.fence(instance)
        log_file = (instance.folder / "logs" / "worker.log").open("ab")
        try:
            instance.worker = subprocess.Popen(
                [self.settings.python, "-m", "yomori.worker", "--until-empty"], cwd=self.settings.server_dir,
                env=self.worker_env(instance), stdout=log_file, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
        finally:
            log_file.close()
        self.store.add_process(instance.worker.pid, proc_start(instance.worker.pid), instance.port, instance.user_id,
                               "worker")
        instance.waiting_since, instance.stopping = None, False
        log.info("u%s에 작업꾼을 붙였다(MCP %s%s)", instance.user_id, self.settings.mcp_prefix, instance.port)

    def pump(self, now: float | None = None, status=get_status, wall: float | None = None) -> None:
        """할 일이 있는 인스턴스에 작업꾼을 붙이고, 한가한 인스턴스를 내린다."""
        now = time.monotonic() if now is None else now
        wall = time.time() if wall is None else wall
        with self.lock:
            instances = list(self.instances.values())
        # 하루 몫(관리자 빼고 모든 사용자의 합). 닿으면 사용자의 작업꾼을 내리고(하던 작업은 끝낸다) 9시(UTC 0시)까지 붙이지 않는다.
        # 남은 작업은 각자의 큐에 그대로 있다가 날이 바뀌면 이어서 돈다
        daily = self.daily(self.admin_ids())
        stopped_for_today = daily["reason"] is not None
        broken = daily.get("broken", frozenset())
        for instance in instances:
            held = (stopped_for_today or instance.user_id in broken) and not instance.admin
            if held and instance.worker_running() and not instance.stopping:
                instance.worker.terminate()
                instance.stopping = True
            if instance.worker is not None and instance.worker.poll() is not None:
                self.store.remove_process(instance.worker.pid)
                instance.worker, instance.worker_ended = None, now
                self.fence(instance, wall)
            if instance.worker_running():
                self.fence(instance, wall)
                instance.last_used = now
                if instance.server.poll() is not None:
                    # 서버가 죽었다. 작업꾼은 받을 곳이 없어 헛돈다. 하던 호출을 끝내고 내려가게 한다(포트는 울타리로 남는다)
                    instance.worker.terminate()
                continue
            if instance.server.poll() is not None:
                self.store.remove_process(instance.server.pid)
                with self.lock:
                    self._drop(instance)
                continue
            state = status(instance)
            queued = bool(state and state.get("queue_length") and not state.get("paused"))
            allowed = instance.admin or (not held and self.over_budget(instance.user_id) is None)
            if queued and allowed:
                if instance.waiting_since is None:
                    instance.waiting_since = now
                instance.last_used = now
            else:
                instance.waiting_since = None
        # 기다린 차례대로. 붙이기 직전에 그 인스턴스가 아직 이 사용자의 것이고 서버가 살아 있는지 다시 본다
        waiting = sorted((i for i in instances if i.waiting_since is not None), key=lambda i: i.waiting_since)
        for instance in waiting:
            if now - instance.worker_ended < WORKER_COOLDOWN:
                continue
            with self.lock:
                if self.running_workers() >= self.settings.max_workers:
                    break
            # 작업꾼이 쓸 MCP 등록(공용 프로필). 자리가 날 때만 더한다. 되지 않으면 붙이지 않고 다음에 다시 해 본다
            if not self.registry.ensure(instance.port):
                continue
            # 막 더한 등록은 Hermes 데몬이 도구를 실을 때까지 기다린다(그 전의 작업은 도구 없이 돌아 실패한다)
            if not self.registry.ready(instance.port):
                continue
            with self.lock:
                if self.running_workers() >= self.settings.max_workers:
                    break
                if self.instances.get(instance.user_id) is not instance or instance.server.poll() is not None:
                    continue
                self.start_worker(instance)
        with self.lock:
            for instance in list(self.instances.values()):
                if (not instance.worker_running() and instance.waiting_since is None and instance.inflight == 0
                        and now - instance.last_used > self.settings.idle_seconds):
                    self._stop(instance)
        if not stopped_for_today:
            self.wake_queued(now, broken)
        # 내려간 인스턴스의 MCP 등록을 지운다
        with self.lock:
            live = {instance.port for instance in self.instances.values()}
        self.registry.keep_only(live)

    def wake_queued(self, now: float, broken: frozenset[int] = frozenset()) -> None:
        """할 일이 남았는데 인스턴스가 내려가 있는 사용자(하루 몫을 기다리다 내려갔거나 관문이 다시 떴다)를 깨운다.
        사용자가 다시 오지 않아도 9시가 지나면 남은 작업이 이어서 돈다. 1분에 한 번만 훑는다."""
        if now - self._last_wake < 60:
            return
        self._last_wake = now
        users_dir = self.settings.users_dir
        if not users_dir.is_dir():
            return
        admins = self.admin_ids()
        for path in sorted(users_dir.glob("u*")):
            if not path.name[1:].isdigit():
                continue
            user_id = int(path.name[1:])
            with self.lock:
                if user_id in self.instances:
                    continue
            if user_id in broken or not queued_in(path / "yomori.sqlite3"):
                continue
            if user_id not in admins and self.over_budget(user_id) is not None:
                continue
            try:
                instance = self.ensure(user_id, user_id in admins)
            except Exception:
                log.info("u%s를 깨우지 못했다(자리가 없거나 뜨지 않았다). 다음에 다시", user_id)
                continue
            self.release(instance)

    def shutdown(self) -> None:
        with self.lock:
            instances = list(self.instances.values())
            self.instances.clear()
        for instance in instances:
            if instance.worker_running():
                # 하던 Hermes 호출은 끝내고 내려간다(작업꾼의 SIGTERM). 기다리지 않는다. 울타리가 이 포트를 지킨다
                self.fence(instance)
                instance.worker.terminate()
            terminate(instance.server)
            self.store.remove_process(instance.server.pid)
        self.registry.clear()

    def recover(self) -> None:
        """관문이 뜰 때. 앞 관문이 띄우고 정리하지 못한 서버와 작업꾼(관문이 죽은 경우)에 SIGTERM을 보내고 그 포트에 울타리를 세운다.
        프로세스 번호는 시작 시각까지 맞을 때만 그 프로세스로 본다(번호가 다른 프로세스에 다시 쓰였을 수 있다)."""
        wall = time.time()
        for pid, started, port, user_id, role in self.store.processes():
            if started is not None and proc_start(pid) == started:
                try:
                    os.kill(pid, signal.SIGTERM)
                    log.info("앞 관문이 남긴 %s(pid %s, u%s, %s)에 SIGTERM을 보냈다", role, pid, user_id, port)
                except OSError:
                    pass
                self.store.set_lease(port, user_id, wall + self.settings.fence_seconds)
            self.store.remove_process(pid)


SEED_RUN_NOTE = "시드 단어장.md"


def copy_seed(seed: Path, target: Path) -> None:
    """시드 단어장의 사본(SQLite backup). 시드를 만들 때 쓴 토큰 기록은 지운다(사용자의 하루 몫에 들지 않게)."""
    partial = target.with_name(target.name + ".seeding")
    source = sqlite3.connect(f"file:{seed}?mode=ro", uri=True, timeout=10)
    try:
        copy = sqlite3.connect(partial)
        try:
            source.backup(copy)
            copy.execute("DELETE FROM token_use")
            # 시드를 만든 넣기의 기록은 남겨 보인다(에이전트가 한 일을 볼 수 있다). 사용자가 넣은 것과 헷갈리지 않게 이름을 바꾼다.
            # 그 기록의 토큰 수(run.tokens)는 그대로이지만 하루 몫은 token_use로만 세므로 들지 않는다
            # 붙여넣은 글은 화면에 이름 없이 "붙여넣은 글"로 보이므로 파일로 넣은 것처럼 이름을 단다
            copy.execute("UPDATE run SET note = ?, source = 'file'", (SEED_RUN_NOTE,))
            copy.commit()
        finally:
            copy.close()
    finally:
        source.close()
    partial.replace(target)


def hermes_state_databases() -> list[Path]:
    """Hermes의 세션 DB: 기본 프로필과 프로필마다."""
    home = Path(os.environ.get("HERMES_HOME") or "~/.hermes").expanduser()
    return [path for path in [home / "state.db", *sorted(home.glob("profiles/*/state.db"))] if path.is_file()]


def read_prices(path: Path | None) -> dict[str, dict[str, float]]:
    """정가 단가표. 없거나 읽지 못하면 빈 표(가격을 모른다). 인스턴스 서버의 단가표(`YOMORI_PRICES`, 모델이
    `models` 밑에 있다)와 같은 파일을 읽는다. 모델이 맨 위에 있는 예전 모양도 읽는다."""
    if path is None or not path.is_file():
        return {}
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(table.get("models"), dict):
            table = table["models"]
        return {str(model): {key: float(value) for key, value in unit.items() if type(value) in (int, float)}
                for model, unit in table.items()
                if not str(model).startswith("_") and isinstance(unit, dict) and "input" in unit and "output" in unit}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def queued_in(database: Path) -> bool:
    """그 단어장에 남은 작업(대기, 진행 중)이 있는가. 읽지 못하면 없다고 본다."""
    if not database.is_file():
        return False
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
        try:
            return connection.execute(
                "SELECT EXISTS (SELECT 1 FROM task WHERE status IN ('대기', '진행 중'))",
            ).fetchone()[0] == 1
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def proc_start(pid: int) -> str | None:
    """`/proc/<pid>/stat`의 시작 시각(부팅 뒤 틱). 없으면 None."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return stat.rsplit(")", 1)[1].split()[19]


def terminate(process: subprocess.Popen, seconds: float = 10) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(seconds)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(5)
