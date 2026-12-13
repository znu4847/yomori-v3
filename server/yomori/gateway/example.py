"""단어장 예시: znu가 작업한 단어장(공개 데모의 데이터)을 읽기 전용 서버로 띄운다.

관문이 뜰 때 띄우고 죽으면 다시 띄운다. `YOMORI_READ_ONLY=1`이라 서버가 /api의 쓰기를 모두 403으로 막고 넣기의 줄도 돌리지 않는다.
관문도 이 서버로는 읽기(GET, HEAD)만 넘긴다. 사용자 인스턴스의 포트 자리와 따로다(`example_port`).
"""
import logging
import subprocess
import threading
import time

from yomori.gateway.config import GatewaySettings
from yomori.gateway.instances import READY_SECONDS, Instance, clean_env, get_status, port_open, proc_start, terminate
from yomori.gateway.store import Store

log = logging.getLogger("yomori.gateway")

FAIL_BACKOFF_SECONDS = 60.0


class Example:
    def __init__(self, settings: GatewaySettings, store: Store) -> None:
        self.settings = settings
        self.store = store
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        # 띄우기에 실패하면 이 시각까지는 다시 띄우지 않고 바로 거절한다(요청마다 30초씩 기다리게 두지 않는다)
        self.failed_until = 0.0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.settings.example_port}"

    def env(self) -> dict[str, str]:
        folder = self.settings.example_dir
        env = clean_env(self.settings.extra_env)
        env.update({
            "YOMORI_DATA_DIR": str(folder), "YOMORI_NOTES_DIR": str(folder / "notes"),
            "YOMORI_HOST": "127.0.0.1", "YOMORI_PORT": str(self.settings.example_port), "YOMORI_READ_ONLY": "1",
        })
        if self.settings.web_dir is not None:
            env["YOMORI_WEB_DIR"] = str(self.settings.web_dir)
        return env

    def ensure(self) -> str:
        """떠 있는 예시 서버의 주소. 없으면 띄운다."""
        with self.lock:
            if self.process is not None:
                if self.process.poll() is None:
                    return self.url
                self.store.remove_process(self.process.pid)
                self.process = None
            if time.monotonic() < self.failed_until:
                raise RuntimeError("단어장 예시 서버가 조금 전에 뜨지 못했다")
            try:
                return self._start()
            except (RuntimeError, OSError):
                self.failed_until = time.monotonic() + FAIL_BACKOFF_SECONDS
                raise

    def _start(self) -> str:
        # 관문이 다시 뜰 때 recover가 내린 예전 예시 서버가 포트를 놓기를 잠시 기다린다
        deadline = time.monotonic() + 5
        while port_open(self.settings.example_port) and time.monotonic() < deadline:
            time.sleep(0.2)
        if port_open(self.settings.example_port):
            raise RuntimeError(f"예시 서버의 포트 {self.settings.example_port}를 이미 누가 쓴다")
        if not (self.settings.example_dir / "yomori.sqlite3").is_file():
            raise RuntimeError(f"예시 폴더에 단어장이 없다: {self.settings.example_dir}")
        folder = self.settings.example_dir
        log_path = self.settings.root / "example.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as log_file:
            process = subprocess.Popen(
                [self.settings.python, "-m", "yomori"], cwd=self.settings.server_dir, env=self.env(),
                stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
            )
        self.store.add_process(process.pid, proc_start(process.pid), self.settings.example_port, 0, "example")
        probe = Instance(0, self.settings.example_port, folder, process, time.monotonic())
        deadline = time.monotonic() + READY_SECONDS
        while time.monotonic() < deadline and process.poll() is None:
            if get_status(probe) is not None:
                self.process = process
                log.info("단어장 예시를 %s에 띄웠다", self.settings.example_port)
                return self.url
            time.sleep(0.2)
        terminate(process)
        self.store.remove_process(process.pid)
        raise RuntimeError(f"단어장 예시 서버가 뜨지 않았다. {log_path}")

    def stop(self) -> None:
        with self.lock:
            if self.process is not None:
                terminate(self.process)
                self.store.remove_process(self.process.pid)
                self.process = None
