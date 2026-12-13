"""공용 `yomori` 프로필의 MCP 등록을 인스턴스와 함께 더하고 지운다.

등록은 포트 자리마다 하나(`<mcp_prefix><포트>`, `YOMORI_SERVER=http://127.0.0.1:<포트>`)다. 작업꾼을 붙이기 전에 더하고,
그 포트에 인스턴스가 없으면 지운다. 그래서 등록 수는 포트 자리 수를 넘지 않는다. 관문이 죽어 남은 등록은 다음에 뜰 때 지운다.
Hermes의 다른 설정과 게이트웨이는 건드리지 않는다(`hermes -p yomori mcp add/remove/list`만 부른다).
"""
import logging
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from yomori.gateway.config import GatewaySettings

log = logging.getLogger("yomori.gateway")

PROFILE = "yomori"
TIMEOUT = 120
# 데몬의 로그는 끝의 이만큼만 읽는다
LOG_TAIL = 512 * 1024


class Registry:
    def __init__(self, settings: GatewaySettings, run=subprocess.run) -> None:
        self.settings = settings
        self.run = run
        self.lock = threading.Lock()
        self.registered: set[int] = set()
        # 막 더해 아직 Hermes 데몬이 도구를 싣지 않았을 수 있는 등록: 포트 → 더한 때(벽시계)
        self.added_at: dict[int, float] = {}

    @property
    def enabled(self) -> bool:
        return self.settings.mcp_register

    def name(self, port: int) -> str:
        return f"{self.settings.mcp_prefix}{int(port)}"

    def hermes(self, *args: str, answer: str = "") -> subprocess.CompletedProcess:
        command = [str(Path(self.settings.hermes_bin).expanduser()), "-p", PROFILE, "mcp", *args]
        return self.run(command, input=answer, capture_output=True, text=True, timeout=TIMEOUT,
                        cwd=self.settings.server_dir)

    def ensure(self, port: int) -> bool:
        """그 포트의 등록이 있게 한다. 되면 True."""
        if not self.enabled:
            return True
        if port not in self.settings.ports:
            return False
        with self.lock:
            if port in self.registered:
                return True
            if len(self.registered) >= self.settings.max_registrations:
                log.warning("MCP 등록이 상한(%s)에 닿았다", self.settings.max_registrations)
                return False
            try:
                done = self.hermes(
                    "add", self.name(port), "--command", self.settings.python,
                    "--env", f"YOMORI_SERVER=http://127.0.0.1:{int(port)}", "--args", "-m", "yomori.mcp", answer="Y\n",
                )
            except (OSError, subprocess.SubprocessError):
                log.exception("MCP 등록 %s를 더하지 못했다", self.name(port))
                return False
            # `mcp add`는 실패해도 0으로 끝나고, 도구를 찾지 못하면 꺼진(disabled) 등록을 남길 수 있다. 목록에서 켜진 것을 확인한다
            if done.returncode != 0 or not self.enabled_in_list(port):
                log.warning("MCP 등록 %s를 더하지 못했다(%s)", self.name(port), done.returncode)
                try:
                    self.hermes("remove", self.name(port))
                except (OSError, subprocess.SubprocessError):
                    pass
                return False
            self.registered.add(port)
            self.added_at[port] = time.time()
            log.info("MCP 등록 %s를 더했다", self.name(port))
            return True

    def ready(self, port: int, now: float | None = None) -> bool:
        """그 등록의 도구를 작업꾼이 쓸 수 있는가. 이미 있던 등록은 바로 True.

        `mcp add`는 프로필 설정만 바꾸고, 도구는 Hermes 데몬이 설정을 다시 읽을 때(1분쯤마다) 실린다. 데몬은 그때
        로그에 "MCP server '<이름>' (stdio): registered N tool(s)"를 남긴다. 더한 뒤의 그 줄을 보면 True,
        못 보아도 `mcp_wait_seconds`가 지나면 True다."""
        if not self.enabled:
            return True
        with self.lock:
            added = self.added_at.get(port)
        if added is None:
            return True
        now = time.time() if now is None else now
        if now - added >= self.settings.mcp_wait_seconds or self.loaded_since(port, added):
            with self.lock:
                self.added_at.pop(port, None)
            log.info("MCP 등록 %s의 도구가 실렸다(%.0f초)", self.name(port), now - added)
            return True
        return False

    def loaded_since(self, port: int, since: float) -> bool:
        """Hermes 데몬의 로그 끝에 `since` 뒤로 이 등록의 도구를 실은 줄이 있는가. 로그는 읽기만 한다."""
        path = self.settings.hermes_log
        try:
            with path.open("rb") as handle:
                handle.seek(0, 2)
                handle.seek(max(0, handle.tell() - LOG_TAIL))
                tail = handle.read().decode("utf-8", "replace")
        except OSError:
            return False
        pattern = rf"^(\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d)\S* .*MCP server '{re.escape(self.name(port))}' \(\w+\): registered \d+ tool"
        for stamp in re.findall(pattern, tail, re.M):
            try:
                # 데몬의 로그 시각은 이 기계의 지역 시각이다
                if datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp() >= int(since):
                    return True
            except ValueError:
                continue
        return False

    def enabled_in_list(self, port: int) -> bool:
        listed = self.hermes("list").stdout
        pattern = rf"(?<![\w-]){re.escape(self.name(port))}(?![\w-]).*"
        return any("enabled" in line and "disabled" not in line for line in re.findall(pattern, listed))

    def remove(self, port: int) -> None:
        if not self.enabled:
            return
        with self.lock:
            try:
                self.hermes("remove", self.name(port))
            except (OSError, subprocess.SubprocessError):
                log.exception("MCP 등록 %s를 지우지 못했다", self.name(port))
                return
            self.registered.discard(port)
            self.added_at.pop(port, None)
            log.info("MCP 등록 %s를 지웠다", self.name(port))

    def keep_only(self, ports: set[int]) -> None:
        """인스턴스가 없는 포트의 등록을 지운다."""
        for port in sorted(self.registered - ports):
            self.remove(port)

    def clear_leftovers(self) -> None:
        """관문이 뜰 때. 앞 관문이 지우지 못한 이 관문의 등록(포트 자리의 이름)을 지운다."""
        if not self.enabled:
            return
        try:
            listed = self.hermes("list").stdout
        except (OSError, subprocess.SubprocessError):
            log.exception("MCP 등록을 읽지 못했다")
            return
        prefix = re.escape(self.settings.mcp_prefix)
        for match in sorted(set(re.findall(rf"(?<![\w-]){prefix}(\d+)(?![\w-])", listed))):
            if int(match) in self.settings.ports:
                self.registered.add(int(match))
                self.remove(int(match))

    def clear(self) -> None:
        with self.lock:
            ports = sorted(self.registered)
        for port in ports:
            self.remove(port)
