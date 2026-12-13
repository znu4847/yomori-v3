"""관문의 표: 사용자와 로그인 세션. 단어장(사용자마다의 `yomori.sqlite3`)과 따로 둔 작은 SQLite다.

- 사용자는 (공급자, 주체)로 하나다. Google이면 주체는 ID 토큰의 `sub`이다. 이메일과 이름은 저장하지 않는다
- 세션 쿠키의 값은 저장하지 않고 SHA-256만 둔다. 표가 새어도 그것으로 로그인하지 못한다
"""
import hashlib
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen REAL NOT NULL,
    -- 관리자인가. 설정 파일의 목록과 로그인할 때마다 다시 견준다(이메일은 저장하지 않는다)
    admin INTEGER NOT NULL DEFAULT 0,
    UNIQUE (provider, subject)
);
-- 포트 자리의 울타리: 그 사용자의 작업꾼(과 그것이 띄운 Hermes, MCP 서버)이 `fence`까지는 이 포트로 보낼 수 있다.
-- 그 전에는 다른 사용자에게 이 포트를 주지 않는다. 관문을 다시 띄워도 이어지도록 표에 둔다
CREATE TABLE IF NOT EXISTS port_lease (
    port INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    fence REAL NOT NULL
);
-- 관문이 띄운 서버와 작업꾼. 관문이 죽었다 뜨면 남은 것을 정리한다(시작 시각으로 같은 프로세스인지 본다)
CREATE TABLE IF NOT EXISTS process (
    pid INTEGER PRIMARY KEY,
    started TEXT,
    port INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
"""


class Full(Exception):
    """새 사용자를 더 받지 않는다(`max_users`)."""


@dataclass(frozen=True)
class User:
    id: int
    provider: str
    subject: str
    admin: bool = False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(SCHEMA)
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(user)")}
        if "admin" not in columns:
            self.connection.execute("ALTER TABLE user ADD COLUMN admin INTEGER NOT NULL DEFAULT 0")
        path.chmod(0o600)

    def close(self) -> None:
        self.connection.close()

    def user(self, provider: str, subject: str, max_users: int, admin: bool = False) -> User:
        """있으면 그 사용자, 없으면 새로 만든다. 새로 만들 자리가 없으면 `Full`(관리자는 늘 받는다).
        관리자인지는 로그인할 때마다 다시 적는다."""
        now = time.time()
        with self.lock:
            row = self.connection.execute(
                "SELECT id FROM user WHERE provider = ? AND subject = ?", (provider, subject),
            ).fetchone()
            if row is None:
                # 자리는 로그인 방식마다 센다(id 코드 사용자가 Google 사용자의 자리를 채우지 않는다)
                count = self.connection.execute("SELECT COUNT(*) FROM user WHERE provider = ?", (provider,)).fetchone()[0]
                if count >= max_users and not admin:
                    raise Full()
                cursor = self.connection.execute(
                    "INSERT INTO user (provider, subject, created_at, last_seen, admin) VALUES (?, ?, ?, ?, ?)",
                    (provider, subject, now, now, int(admin)),
                )
                return User(cursor.lastrowid, provider, subject, admin)
            self.connection.execute("UPDATE user SET last_seen = ?, admin = ? WHERE id = ?", (now, int(admin), row[0]))
            return User(row[0], provider, subject, admin)

    def find(self, provider: str, subject: str) -> User | None:
        """있는 사용자만 찾는다(만들지 않는다)."""
        with self.lock:
            row = self.connection.execute(
                "SELECT id, admin FROM user WHERE provider = ? AND subject = ?", (provider, subject),
            ).fetchone()
            if row is None:
                return None
            # 마지막으로 온 때(한 시간에 한 번만 적는다). 오래 오지 않은 id를 나중에 정리할 때 쓴다
            now = time.time()
            self.connection.execute("UPDATE user SET last_seen = ? WHERE id = ? AND last_seen < ?",
                                    (now, row[0], now - 3600))
        return User(row[0], provider, subject, bool(row[1]))

    def users(self) -> list[User]:
        with self.lock:
            rows = self.connection.execute("SELECT id, provider, subject, admin FROM user ORDER BY id").fetchall()
        return [User(user_id, provider, subject, bool(admin)) for user_id, provider, subject, admin in rows]

    def keep_admins(self, subjects: frozenset[str]) -> None:
        """관문이 뜰 때. 설정의 `admin_subs`에 없는 관리자 표시를 지운다(이메일로 관리자가 된 사람은 다시 로그인하면 돌아온다)."""
        with self.lock:
            for user_id, provider, subject in self.connection.execute(
                "SELECT id, provider, subject FROM user WHERE admin = 1"
            ).fetchall():
                if f"{provider}:{subject}" not in subjects:
                    self.connection.execute("UPDATE user SET admin = 0 WHERE id = ?", (user_id,))

    def open_session(self, user: User, days: int) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.lock:
            self.connection.execute("DELETE FROM session WHERE expires_at < ?", (now,))
            self.connection.execute(
                "INSERT INTO session (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token_hash(token), user.id, now, now + days * 86400),
            )
        return token

    def session_user(self, token: str | None) -> User | None:
        if not token:
            return None
        with self.lock:
            row = self.connection.execute(
                "SELECT user.id, user.provider, user.subject, user.admin FROM session JOIN user ON user.id = session.user_id "
                "WHERE session.token_hash = ? AND session.expires_at > ?",
                (token_hash(token), time.time()),
            ).fetchone()
        return User(row[0], row[1], row[2], bool(row[3])) if row else None

    def leases(self) -> dict[int, tuple[int, float]]:
        with self.lock:
            rows = self.connection.execute("SELECT port, user_id, fence FROM port_lease").fetchall()
        return {port: (user_id, fence) for port, user_id, fence in rows}

    def set_lease(self, port: int, user_id: int, fence: float) -> None:
        with self.lock:
            self.connection.execute(
                "INSERT INTO port_lease (port, user_id, fence) VALUES (?, ?, ?) "
                "ON CONFLICT (port) DO UPDATE SET user_id = excluded.user_id, fence = excluded.fence",
                (port, user_id, fence),
            )

    def add_process(self, pid: int, started: str | None, port: int, user_id: int, role: str) -> None:
        with self.lock:
            self.connection.execute(
                "INSERT OR REPLACE INTO process (pid, started, port, user_id, role) VALUES (?, ?, ?, ?, ?)",
                (pid, started, port, user_id, role),
            )

    def remove_process(self, pid: int) -> None:
        with self.lock:
            self.connection.execute("DELETE FROM process WHERE pid = ?", (pid,))

    def processes(self) -> list[tuple[int, str | None, int, int, str]]:
        with self.lock:
            return self.connection.execute("SELECT pid, started, port, user_id, role FROM process").fetchall()

    def close_session(self, token: str | None) -> None:
        if token:
            with self.lock:
                self.connection.execute("DELETE FROM session WHERE token_hash = ?", (token_hash(token),))
