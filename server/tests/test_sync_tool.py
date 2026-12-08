"""Mac의 명령(`tools/yomori-sync`)이 지키는 것. 지어낸 노트 폴더로 본다. 서버 쪽은 ssh 대신 같은 기기에서 돈다."""
import ast
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unicodedata import normalize

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "yomori-sync"


def load_tool():
    loader = SourceFileLoader("yomori_sync", str(TOOL))
    module = module_from_spec(spec_from_loader("yomori_sync", loader))
    loader.exec_module(module)
    return module


tool = load_tool()
CARD = "## 案 책상 안\n0001\n### 음독\n勘案 かんなん 감안\n提案 ていあん 재안\n### 음\nあん\n"


class FakeRemote:
    """서버 쪽을 흉내 낸다. 무엇을 불렀는지 적어 둔다."""

    def __init__(self, items, listed=None):
        self.items, self.calls, self.received = items, [], None
        self.listed = ["0001~0008.md", "옛 파일.md", normalize("NFD", "어휘/생각.md")] if listed is None else listed

    def http(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/api/fixes/pending":
            return 200, {"items": self.items}
        if path == "/api/fixes/applied":
            applied = sum(row["applied"] for row in body["results"])
            return 200, {"applied": applied, "failed": len(body["results"]) - applied, "skipped": 0}
        if path == "/api/imports":
            return 200, {"id": 7, "created": 0, "updated": 0, "skipped": 3, "queued_tasks": 0}
        return 200, {"report": {"tasks": {"check_words": 0}}}

    def list(self):
        return self.listed

    def receive(self, data, allowed):
        self.received, self.allowed = data, allowed
        return {"written": 1, "unchanged": 0, "deleted": []}

    def reported(self):
        return [body["results"] for method, path, body in self.calls if path == "/api/fixes/applied"]


def fix(fix_id, *rows, label="勘案 かんあん", field="읽기"):
    lines = [{"file": file, "line": line, "before": before, "after": after} for file, line, before, after in rows]
    return {"id": fix_id, "label": label, "field": field, "from": "かんなん", "to": "かんあん",
            "note_status": "대기", "lines": lines}


def run(vault, tmp_path, items, answer="y\n", dry_run=False, remote=None, extra=()):
    remote = remote or FakeRemote(items)
    args = tool.parse(["--vault", str(vault), "--local", "--backup-dir", str(tmp_path / "backup")]
                      + (["--dry-run"] if dry_run else []) + list(extra))
    shown, asked = [], []

    def ask(question):
        asked.append(question)
        return answer

    code = tool.sync(args, remote, ask, shown.append)
    return code, remote, "\n".join(shown), asked


def snapshot(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


@pytest.fixture
def vault(tmp_path):
    folder = tmp_path / "Study" / "N1"
    (folder / "어휘").mkdir(parents=True)
    (folder / "0001~0008.md").write_bytes(CARD.encode())
    (folder / "0009~0016.md").write_bytes("## 勘 헤아릴 감\n0009\n### 음독\n勘案 かんなん 감안, 고려\n".encode())
    (folder / "어휘" / "생각.md").write_bytes("勘案 かんなん 헤아림\n".encode())
    (folder / ".obsidian").mkdir()
    (folder / ".obsidian" / "app.json").write_text("{}")
    return folder


def test_only_the_approved_line_changes_and_a_backup_is_kept(vault, tmp_path):
    before = snapshot(vault)
    item = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    code, remote, shown, asked = run(vault, tmp_path, [item])
    assert code == 0 and len(asked) == 1 and "1줄" in asked[0]
    after = snapshot(vault)
    # 그 파일의 그 줄만 바뀐다. 다른 파일과 그 파일의 다른 줄은 바이트까지 같다.
    assert after["0001~0008.md"] == CARD.replace("かんなん", "かんあん").encode()
    assert {name for name in after if after[name] != before[name]} == {"0001~0008.md"}
    # 백업은 옵시디언 폴더 밖에 있고 고치기 전의 파일과 같다.
    backups = snapshot(tmp_path / "backup")
    assert [Path(name).name for name in backups] == ["0001~0008.md"]
    assert list(backups.values()) == [before["0001~0008.md"]]
    assert remote.reported() == [[{"id": 1, "applied": True}]]
    assert "- 勘案 かんなん 감안" in shown and "+ 勘案 かんあん 감안" in shown
    # 임시 파일이 남지 않는다.
    assert not [path for path in vault.rglob("*yomori-sync*")]
    # 보내고 넣는 일은 고친 뒤에 한다. 점으로 시작하는 것은 보내지 않는다.
    assert [path for _, path, _ in remote.calls] == [
        "/api/fixes/pending", "/api/fixes/applied", "/api/imports", "/api/imports/7",
    ]
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(remote.received)) as tar:
        sent = {member.name: tar.extractfile(member).read() for member in tar}
    assert sent == {name: data for name, data in after.items() if not name.startswith(".")}


@pytest.mark.parametrize("contents, before, after, expected", [
    # 줄바꿈이 CRLF인 파일. 줄바꿈의 꼴을 그대로 둔다.
    (b"## \xe6\xa1\x88 x\r\n0001\r\n\xe5\x8b\x98\xe6\xa1\x88 a b\r\nlast\r\n", "勘案 a b", "勘案 c b",
     b"## \xe6\xa1\x88 x\r\n0001\r\n\xe5\x8b\x98\xe6\xa1\x88 c b\r\nlast\r\n"),
    # 끝에 줄바꿈이 없는 마지막 줄
    ("앞\n勘案 a b".encode(), "勘案 a b", "勘案 c b", "앞\n勘案 c b".encode()),
    # BOM이 있는 파일의 첫 줄
    (b"\xef\xbb\xbf" + "勘案 a b\n뒤\n".encode(), "勘案 a b", "勘案 c b", b"\xef\xbb\xbf" + "勘案 c b\n뒤\n".encode()),
    # 줄 끝의 공백, 탭, 전각 공백은 서버가 준 줄에 그대로 들어 있다
    ("  勘案\ta　b  \n\n\n".encode(), "  勘案\ta　b  ", "  勘案\tc　b  ", "  勘案\tc　b  \n\n\n".encode()),
    # CRLF와 LF가 섞인 파일
    ("x\r\n勘案 a b\ny\r\n".encode(), "勘案 a b", "勘案 c b", "x\r\n勘案 c b\ny\r\n".encode()),
])
def test_line_endings_and_everything_else_stay_byte_for_byte(vault, tmp_path, contents, before, after, expected):
    (vault / "0017~0024.md").write_bytes(contents)
    code, remote, _, _ = run(vault, tmp_path, [fix(1, ("0017~0024.md", 1, before, after))])
    assert code == 0 and (vault / "0017~0024.md").read_bytes() == expected
    assert remote.reported() == [[{"id": 1, "applied": True}]]


def test_a_line_changed_by_hand_is_left_alone(vault, tmp_path):
    # 승인한 뒤에 노트의 그 줄을 손으로 바꿨다(뜻을 더했다).
    (vault / "0001~0008.md").write_bytes(CARD.replace("かんなん 감안", "かんなん 감안, 고려").encode())
    before = snapshot(vault)
    item = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    code, remote, shown, asked = run(vault, tmp_path, [item])
    assert code == 1 and asked == []
    assert snapshot(vault) == before and not (tmp_path / "backup").exists()
    (result,), = remote.reported()
    assert (result["id"], result["applied"]) == (1, False) and "줄이 승인할 때와 다르다" in result["reason"]
    assert "적용 못 함" in shown
    # 적용하지 못해도 노트를 보내고 넣는 일은 한다.
    assert remote.received is not None


def test_a_fix_is_all_or_nothing_across_files_and_same_lines(vault, tmp_path):
    before = snapshot(vault)
    both = fix(
        1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"),
        ("어휘/생각.md", 1, "勘案 かんなん 헤아리다", "勘案 かんあん 헤아리다"),
    )
    code, remote, _, _ = run(vault, tmp_path, [both])
    # 한 파일의 줄이 다르면 그 고침은 다른 파일에도 적용하지 않는다.
    assert code == 1 and snapshot(vault) == before
    # 같은 글의 줄이 승인할 때보다 많아도 적용하지 않는다.
    (vault / "0001~0008.md").write_bytes(CARD.replace("### 음\n", "### 훈\n勘案 かんなん 감안\n### 음\n").encode())
    before = snapshot(vault)
    code, remote, _, _ = run(vault, tmp_path, [fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))])
    assert code == 1 and snapshot(vault) == before
    assert "같은 줄 2개, 승인할 때 1개" in remote.reported()[0][0]["reason"]
    # 승인할 때 둘이었으면 둘 다 고친다.
    two = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"),
              ("0001~0008.md", 7, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    code, remote, _, asked = run(vault, tmp_path, [two])
    assert code == 0 and "2줄" in asked[0]
    assert (vault / "0001~0008.md").read_text(encoding="utf-8").count("勘案 かんあん 감안") == 2


def test_fixes_apply_in_order_and_later_ones_see_earlier_ones(vault, tmp_path):
    first = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    second = fix(2, ("0001~0008.md", 4, "勘案 かんあん 감안", "勘案 かんあん 헤아림"), field="뜻")
    lost = fix(3, ("0001~0008.md", 5, "提案 ていあん 제안", "提案 ていあん 안"), field="뜻")
    code, remote, _, asked = run(vault, tmp_path, [first, second, lost])
    assert code == 1 and "2줄" not in asked[0]
    assert (vault / "0001~0008.md").read_text(encoding="utf-8") == CARD.replace("かんなん 감안", "かんあん 헤아림")
    assert [(row["id"], row["applied"]) for row in remote.reported()[0]] == [(1, True), (2, True), (3, False)]


def test_already_fixed_lines_count_as_applied_without_writing(vault, tmp_path):
    # 지난번에 고쳤는데 서버에 알리지 못한 경우다.
    (vault / "0001~0008.md").write_bytes(CARD.replace("かんなん", "かんあん").encode())
    before = snapshot(vault)
    code, remote, shown, asked = run(vault, tmp_path, [fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))])
    assert code == 0 and asked == [] and snapshot(vault) == before
    assert remote.reported() == [[{"id": 1, "applied": True}]] and "이미 고쳐져 있다" in shown
    assert not (tmp_path / "backup").exists()


def test_a_line_fixed_twice_and_left_unreported_counts_as_applied(vault, tmp_path):
    # 같은 줄을 두 번 고친 고침을 지난번에 적용하고 알리지 못했다. 앞의 고침이 고친 줄은 이미 뒤의 것으로 바뀌어 있다.
    (vault / "0001~0008.md").write_bytes(CARD.replace("かんなん 감안", "かんあん 헤아림").encode())
    before = snapshot(vault)
    first = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    second = fix(2, ("0001~0008.md", 4, "勘案 かんあん 감안", "勘案 かんあん 헤아림"), field="뜻")
    code, remote, _, asked = run(vault, tmp_path, [first, second])
    assert code == 0 and asked == [] and snapshot(vault) == before
    assert remote.reported() == [[{"id": 1, "applied": True}, {"id": 2, "applied": True}]]
    # 앞의 것만 적용되어 있으면 뒤의 것만 고친다.
    (vault / "0001~0008.md").write_bytes(CARD.replace("かんなん", "かんあん").encode())
    code, remote, _, asked = run(vault, tmp_path, [first, second])
    assert code == 0 and "1줄" in asked[0]
    assert (vault / "0001~0008.md").read_bytes() == CARD.replace("かんなん 감안", "かんあん 헤아림").encode()
    assert remote.reported() == [[{"id": 1, "applied": True}, {"id": 2, "applied": True}]]
    # 줄이 다르게 바뀌어 있으면 둘 다 적용하지 못한 것이다.
    (vault / "0001~0008.md").write_bytes(CARD.replace("かんなん 감안", "かんがん 감안").encode())
    code, remote, _, _ = run(vault, tmp_path, [first, second])
    assert code == 1 and [row["applied"] for row in remote.reported()[0]] == [False, False]


def test_the_file_is_written_in_place_and_odd_rows_are_refused(vault, tmp_path):
    import os
    path = vault / "0001~0008.md"
    link = tmp_path / "같은 파일.md"
    os.link(path, link)
    inode = path.stat().st_ino
    code, _, _, _ = run(vault, tmp_path, [fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))])
    # 새 파일로 바꿔치지 않는다. 그 파일이 그대로이고 내용만 바뀐다.
    assert code == 0 and path.stat().st_ino == inode and link.read_bytes() == path.read_bytes()
    # 줄어드는 경우에도 뒤에 찌꺼기가 남지 않는다.
    code, _, _, _ = run(vault, tmp_path, [fix(2, ("0001~0008.md", 5, "提案 ていあん 재안", "提案 ていあん 안"), field="뜻")])
    assert code == 0 and path.read_bytes() == CARD.replace("かんなん", "かんあん").replace("재안", "안").encode()
    # 쓸 수 없는 파일이 하나라도 있으면 아무것도 쓰지 않는다. 백업도 만들지 않는다.
    other = vault / "0009~0016.md"
    other.chmod(0o444)
    before = snapshot(vault)
    both = fix(4, ("0001~0008.md", 5, "提案 ていあん 안", "提案 ていあん 제안"),
               ("0009~0016.md", 4, "勘案 かんなん 감안, 고려", "勘案 かんあん 감안, 고려"))
    backups = len(list((tmp_path / "backup").rglob("*.md")))
    with pytest.raises(tool.Stop, match="파일에 쓸 수 없다"):
        run(vault, tmp_path, [both])
    assert snapshot(vault) == before and len(list((tmp_path / "backup").rglob("*.md"))) == backups
    other.chmod(0o644)
    # 줄바꿈이 든 줄은 서버가 만들지 않는다. 그런 것이 오면 건드리지 않는다.
    before = snapshot(vault)
    code, remote, _, asked = run(vault, tmp_path, [fix(3, ("0001~0008.md", 5, "提案 ていあん 안", "提案 ていあん 안\n새 줄"))])
    assert code == 1 and asked == [] and snapshot(vault) == before
    assert "줄바꿈" in remote.reported()[0][0]["reason"]


def test_dry_run_writes_nothing_anywhere(vault, tmp_path):
    before = snapshot(vault)
    item = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    code, remote, shown, asked = run(vault, tmp_path, [item], dry_run=True)
    assert code == 0 and asked == []
    assert snapshot(vault) == before and not (tmp_path / "backup").exists()
    assert remote.calls == [("GET", "/api/fixes/pending", None)] and remote.received is None
    assert "+ 勘案 かんあん 감안" in shown and "지워질 파일: 옛 파일.md\n" in shown + "\n"
    # 서버에 풀어 쓴 꼴의 이름으로 있던 파일은 지우고 합친 꼴의 이름으로 다시 쓴다. 그렇다고 알린다.
    assert "지워질 파일: " + normalize("NFD", "어휘/생각.md") + " (이름을 합친 꼴로 다시 쓴다)" in shown
    assert "고칠 파일 1개, 서버로 보낼 파일 3개, 서버에서 지워질 파일 2개" in shown


def test_saying_no_changes_nothing_but_still_sends_the_notes(vault, tmp_path):
    before = snapshot(vault)
    item = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    for answer in ("n\n", "\n", ""):
        code, remote, shown, asked = run(vault, tmp_path, [item], answer=answer)
        assert code == 0 and len(asked) == 1
        assert snapshot(vault) == before and not (tmp_path / "backup").exists()
        assert remote.reported() == [] and remote.received is not None


def test_decomposed_file_names_are_found_and_sent_composed(vault, tmp_path):
    # Mac의 파일 이름은 자모가 풀려 있을 수 있다. 서버가 아는 이름은 합친 꼴이다.
    (vault / "어휘" / "생각.md").unlink()
    (vault / "어휘").rmdir()
    folder = vault / normalize("NFD", "어휘")
    folder.mkdir()
    name = normalize("NFD", "생각.md")
    (folder / name).write_bytes("勘案 かんなん 헤아림\n".encode())
    assert normalize("NFC", name) != name
    item = fix(1, ("어휘/생각.md", 1, "勘案 かんなん 헤아림", "勘案 かんあん 헤아림"))
    code, remote, _, _ = run(vault, tmp_path, [item])
    assert code == 0 and (folder / name).read_bytes() == "勘案 かんあん 헤아림\n".encode()
    # 이름을 바꾸지 않는다. 옵시디언 폴더의 이름은 풀어 쓴 꼴 그대로다.
    assert sorted(path.name for path in vault.iterdir() if not path.name.startswith(".")) == sorted(
        ["0001~0008.md", "0009~0016.md", normalize("NFD", "어휘")])
    backup, = [path for path in (tmp_path / "backup").rglob("*") if path.is_file()]
    assert backup.read_bytes() == "勘案 かんなん 헤아림\n".encode()
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(remote.received)) as tar:
        assert sorted(tar.getnames()) == ["0001~0008.md", "0009~0016.md", "어휘/생각.md"]
    # 합친 꼴과 풀어 쓴 꼴이 함께 있으면 어느 것인지 알 수 없어 멈춘다.
    (vault / "어휘").mkdir()
    (vault / "어휘" / "생각.md").write_bytes(b"x")
    with pytest.raises(tool.Stop, match="이름이 같은 파일이 둘"):
        run(vault, tmp_path, [])


def test_refuses_a_wrong_folder_or_a_backup_inside_the_vault(vault, tmp_path):
    empty = tmp_path / "다른 폴더"
    empty.mkdir()
    (empty / "글.md").write_text("x")
    with pytest.raises(tool.Stop, match="노트 폴더로 보이지 않는다"):
        run(empty, tmp_path, [])
    with pytest.raises(tool.Stop, match="옵시디언 폴더가 없다"):
        run(tmp_path / "없음", tmp_path, [])
    remote = FakeRemote([])
    args = tool.parse(["--vault", str(vault), "--local", "--backup-dir", str(vault / "backup")])
    with pytest.raises(tool.Stop, match="백업 폴더가 옵시디언 폴더 안에 있다"):
        tool.sync(args, remote, lambda _: "y", lambda _: None)
    assert remote.calls == []
    # 보관함의 맨 위는 `.obsidian`이 있는 폴더다. 그 안이면 Study/N1의 밖이어도 받지 않는다.
    (vault.parent.parent / ".obsidian").mkdir()
    args = tool.parse(["--vault", str(vault), "--local", "--backup-dir", str(vault.parent / "_백업")])
    with pytest.raises(tool.Stop, match="백업 폴더가 옵시디언 폴더 안에 있다"):
        tool.sync(args, remote, lambda _: "y", lambda _: None)
    assert remote.calls == [] and not (vault.parent / "_백업").exists()
    with pytest.raises(SystemExit):
        tool.parse(["--vault", str(vault)])


def pack(files):
    import io
    import tarfile
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_the_server_side_mirrors_the_folder_and_deletes_only_inside_it(vault, tmp_path):
    target = tmp_path / "server" / "notes" / "N1"
    outside = tmp_path / "server" / "notes" / "남의 것.md"
    (target / normalize("NFD", "어휘")).mkdir(parents=True)
    (target / "0001~0008.md").write_bytes(CARD.encode())
    (target / "사라진 파일.md").write_bytes(b"old")
    # 손으로 복사해 둔, 이름이 풀려 있는 옛 파일
    (target / normalize("NFD", "어휘") / normalize("NFD", "생각.md")).write_bytes(b"old")
    (target / ".keep").write_bytes(b"keep")
    outside.write_bytes(b"mine")
    remote = tool.Remote(None, str(target), "http://127.0.0.1:1")
    assert sorted(remote.list()) == sorted(["0001~0008.md", "사라진 파일.md", normalize("NFD", "어휘/생각.md")])

    result = remote.receive(tool.pack(tool.vault_files(str(vault))), 9)
    assert (result["written"], result["unchanged"]) == (2, 1)
    assert sorted(result["deleted"]) == sorted(["사라진 파일.md", normalize("NFD", "어휘/생각.md")])
    assert snapshot(target) == {**{name: data for name, data in snapshot(vault).items() if not name.startswith(".")},
                                ".keep": b"keep"}
    # 폴더 밖의 것은 건드리지 않는다. 이름은 합친 꼴이다.
    assert outside.read_bytes() == b"mine"
    assert sorted(path.name for path in target.iterdir()) == [".keep", "0001~0008.md", "0009~0016.md", "어휘"]
    assert remote.receive(tool.pack(tool.vault_files(str(vault))), 9) == {"written": 0, "unchanged": 3, "deleted": []}

    # 폴더 밖으로 나가는 이름, 노트 폴더가 아닌 곳, 카드 파일이 없는 묶음은 받지 않는다.
    for files, message in (
        ({"../밖.md": b"x", "0001~0008.md": b"x"}, "받을 수 없는 이름"),
        ({"/tmp/밖.md": b"x", "0001~0008.md": b"x"}, "받을 수 없는 이름"),
        ({"글.md": b"x"}, "노트 폴더로 보이지 않는다"),
    ):
        with pytest.raises(tool.Stop, match=message):
            remote.receive(pack(files), 9)
    assert snapshot(target).keys() == {".keep", "0001~0008.md", "0009~0016.md", "어휘/생각.md"}
    other = tmp_path / "server" / "projects"
    other.mkdir()
    (other / "중요한 파일.txt").write_bytes(b"x")
    for folder in (other, Path("/"), Path.home(), Path("relative/notes")):
        with pytest.raises(tool.Stop):
            tool.Remote(None, str(folder), "http://127.0.0.1:1").receive(tool.pack(tool.vault_files(str(vault))), 9)
    assert (other / "중요한 파일.txt").read_bytes() == b"x"
    # 오다가 잘린 묶음은 받지 않는다. 받으면 나머지 파일을 지우게 된다.
    whole = tool.pack(tool.vault_files(str(vault)))
    cut = tool.Remote(None, str(target), "http://127.0.0.1:1")
    with pytest.raises(tool.Stop, match="보낸 것과 다르다"):
        cut.run(["receive", str(target), tool.hashlib.sha256(whole).hexdigest(), "9"], whole[:1024])
    assert snapshot(target).keys() == {".keep", "0001~0008.md", "0009~0016.md", "어휘/생각.md"}
    # 폴더 안의 링크가 밖을 가리키면 그것을 따라 밖에 쓰지 않는다.
    elsewhere = tmp_path / "server" / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "생각.md").write_bytes(b"mine")
    (target / "어휘" / "생각.md").unlink()
    (target / "어휘").rmdir()
    (target / "어휘").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(tool.Stop, match="밖을 가리키는 링크"):
        remote.receive(whole, 9)
    assert (elsewhere / "생각.md").read_bytes() == b"mine"
    (target / "어휘").unlink()
    # 없는 폴더에는 새로 만든다.
    fresh = tmp_path / "server" / "new" / "N1"
    assert tool.Remote(None, str(fresh), "http://127.0.0.1:1").receive(tool.pack(tool.vault_files(str(vault))), 9)["written"] == 3


def test_the_server_side_calls_the_app_over_http(tmp_path):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            seen.append((self.command, self.path, body.decode("utf-8")))
            status = 409 if self.path == "/api/imports" else 200
            payload = json.dumps({"code": "conflict", "message": "이미 넣기가 진행 중이다"} if status == 409 else {"items": []})
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload.encode("utf-8"))

        do_GET = do_POST = respond

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        remote = tool.Remote(None, str(tmp_path / "a" / "b" / "c"), f"http://127.0.0.1:{server.server_port}/")
        assert remote.http("GET", "/api/fixes/pending") == (200, {"items": []})
        assert remote.http("POST", "/api/fixes/applied", {"results": [{"id": 1, "applied": True, "reason": "줄"}]})[0] == 200
        status, body = remote.http("POST", "/api/imports")
        assert (status, body["message"]) == (409, "이미 넣기가 진행 중이다")
        with pytest.raises(tool.Stop, match="넣기를 시작하지 못했다"):
            tool.show_import(remote, lambda _: None)
    finally:
        server.shutdown()
    assert seen[1] == ("POST", "/api/fixes/applied", '{"results": [{"id": 1, "applied": true, "reason": "\\uc904"}]}')
    with pytest.raises(tool.Stop):
        tool.Remote(None, "/x/y/z", "http://127.0.0.1:1").http("GET", "/api/fixes/pending")


def test_a_notes_folder_without_permission_stops_before_writing_and_says_what_to_do(vault, tmp_path):
    target = tmp_path / "server" / "N1"
    target.mkdir(parents=True)
    (target / "0001~0008.md").write_bytes(b"old")
    sub = target / "어휘"
    sub.mkdir()
    remote = tool.Remote(None, str(target), "http://127.0.0.1:1")
    whole = tool.pack(tool.vault_files(str(vault)))
    before = snapshot(target)
    try:
        for folder in (target, sub):
            folder.chmod(0o555)
            for call in (remote.list, lambda: remote.receive(whole, 9)):
                with pytest.raises(tool.Stop, match="노트 폴더에 쓸 권한이 없다") as stopped:
                    call()
                assert "--remote-notes" in stopped.value.hint and "ls -ld" in stopped.value.hint
            folder.chmod(0o755)
        assert snapshot(target) == before
        target.chmod(0o000)
        with pytest.raises(tool.Stop, match="노트 폴더를 읽을 권한이 없다"):
            remote.list()
    finally:
        target.chmod(0o755)
        sub.chmod(0o755)
    # 없는 폴더를 만들 자리에 쓸 수 없을 때도 같다.
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        with pytest.raises(tool.Stop, match="쓸 권한이 없다"):
            tool.Remote(None, str(locked / "notes" / "N1"), "http://127.0.0.1:1").receive(whole, 9)
    finally:
        locked.chmod(0o755)


def test_a_vault_without_permission_says_so(vault):
    hidden = vault / "어휘"
    hidden.chmod(0o000)
    try:
        with pytest.raises(tool.Stop, match="옵시디언 폴더를 읽을 권한이 없다") as stopped:
            tool.vault_files(str(vault))
        assert "전체 디스크 접근 권한" in stopped.value.hint
    finally:
        hidden.chmod(0o755)


def test_an_app_server_that_is_down_says_so():
    with pytest.raises(tool.Stop, match=r"앱 서버\(http://127.0.0.1:1/api/fixes/pending\)에 닿지 못했다. 연결이 거절됐다") as stopped:
        tool.Remote(None, "/x/y/z", "http://127.0.0.1:1").http("GET", "/api/fixes/pending")
    assert "yomori-service status" in stopped.value.hint


def test_ssh_that_fails_says_so(tmp_path, monkeypatch, capsys):
    fake = tmp_path / "bin" / "ssh"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\necho 'ssh: connect to host yomori port 22: Connection timed out' >&2\nexit 255\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:/usr/bin:/bin")
    with pytest.raises(tool.Stop, match=r"ssh로 서버\(yomori\)에 들어가지 못했다: ssh: connect to host") as stopped:
        tool.Remote("yomori", "/x/y/z", "http://127.0.0.1:1").list()
    assert "ssh yomori true" in stopped.value.hint
    # 서버 쪽 파이썬이 없을 때, 서버 쪽 명령이 그 밖의 까닭으로 끝났을 때
    fake.write_text("#!/bin/sh\necho 'sh: 1: python3: not found' >&2\nexit 127\n")
    with pytest.raises(tool.Stop, match="python3을 찾지 못했다") as stopped:
        tool.Remote("yomori", "/x/y/z", "http://127.0.0.1:1").list()
    assert "--remote-python" in stopped.value.hint
    fake.write_text("#!/bin/sh\necho 'Traceback (most recent call last):' >&2\necho 'MemoryError' >&2\nexit 1\n")
    with pytest.raises(tool.Stop, match=r"예상하지 못한 오류로 끝났다\(1\): MemoryError$"):
        tool.Remote("yomori", "/x/y/z", "http://127.0.0.1:1").list()
    # 명령은 무엇이 왜 안 됐는지와 다음에 할 일을 보여 주고 2로 끝난다. 트레이스백은 보이지 않는다.
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "0001~0008.md").write_bytes(CARD.encode())
    assert tool.main(["--vault", str(vault), "--ssh", "yomori", "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert err.splitlines() == [
        "멈췄다: 서버 쪽 명령이 예상하지 못한 오류로 끝났다(1): MemoryError",
        "다음에 할 일: --dry-run으로 다시 돌려 같은 데서 멈추는지 본다. 같으면 이 글을 남겨 둔다",
    ]


def test_the_tool_stays_within_python_39_and_the_standard_library():
    source = TOOL.read_text(encoding="utf-8")
    # 서버 쪽에서 도는 글에 작은따옴표가 없어야 셸에 넘길 때 따옴표가 깨지지 않는다.
    assert "'" not in tool.REMOTE
    allowed = {
        "__future__", "argparse", "hashlib", "io", "json", "os", "re", "shlex", "subprocess", "sys", "tarfile",
        "time", "unicodedata", "urllib.error", "urllib.request", "urllib",
    }
    for text in (source, tool.REMOTE):
        # 문법은 3.9로 읽힌다. 3.10부터의 문법(match, 괄호로 묶은 with)은 쓰지 않는다.
        tree = ast.parse(text, feature_version=(3, 9))
        # 실행할 때 풀리는 주석(X | Y)을 쓰지 않는다.
        assert not [node for node in ast.walk(tree) if isinstance(node, (ast.AnnAssign, ast.arg)) and node.annotation]
        assert not [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.returns]
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module]
            assert set(names) <= allowed, names


# 실제 옵시디언의 모양: Study/N1 아래에 카드 폴더, notes/, 언어지식/이 나란히 있다. Mac의 이름은 풀어 쓴 꼴일 수 있다.
GRAMMAR = "## 조건\n〜とあれば 〜라면\n〜ないことには 〜하지 않고서는\n"
D = lambda text: normalize("NFD", text)  # noqa: E731


@pytest.fixture
def study(tmp_path):
    folder = tmp_path / "Study" / "N1"
    cards = folder / D("한자카드")
    grammar = folder / D("언어지식") / D("문법")
    for path in (cards, folder / "notes", grammar):
        path.mkdir(parents=True)
    (cards / "0001~0008.md").write_bytes(CARD.encode())
    (cards / "0009~0016.md").write_bytes("## 勘 헤아릴 감\n0009\n### 음독\n勘案 かんなん 감안, 고려\n".encode())
    (cards / D("_분류.md")).write_bytes("시간\n사람\n".encode())
    (cards / "Untitled.md").write_bytes(b"")
    (folder / "notes" / "勘案.md").write_bytes("勘案 메모\n".encode())
    (folder / D("언어지식") / "一回目問題.md").write_bytes("문제\n".encode())
    (grammar / D("테마별 문법 정리.md")).write_bytes(GRAMMAR.encode())
    (tmp_path / "Study" / ".obsidian").mkdir()
    return folder


SERVER = ["0001~0008.md", "0009~0016.md", "_분류.md", "Untitled.md", "notes/勘案.md"]
SENT = SERVER + ["언어지식/문법/테마별 문법 정리.md"]


class ServerFolder(FakeRemote):
    """고침과 넣기는 흉내 내고, 노트 폴더는 서버 쪽의 실제 코드로 맞춘다."""

    def __init__(self, items, folder):
        FakeRemote.__init__(self, items)
        self.real = tool.Remote(None, str(folder), "http://127.0.0.1:1")

    def list(self):
        return self.real.list()

    def receive(self, data, allowed):
        self.received, self.allowed = data, allowed
        return self.real.receive(data, allowed)


def server_copy(tmp_path, names):
    folder = tmp_path / "server" / "N1"
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"old")
    return folder


def test_the_real_layout_is_sent_in_the_server_layout(study, tmp_path):
    read = tool.read_vault(str(study))
    assert read.places[0] == ("한자카드", "")
    assert sorted(read.files) == sorted(SENT)
    assert read.where["언어지식/문법/테마별 문법 정리.md"] == "언어지식/문법/테마별 문법 정리.md"
    assert read.where["0001~0008.md"] == "한자카드/0001~0008.md"
    # 넣기가 읽지 않는 언어지식/의 다른 파일은 보내지 않는다.
    assert read.skipped == ["언어지식/一回目問題.md"]

    before = snapshot(study)
    target = server_copy(tmp_path, SERVER)
    code, remote, shown, asked = run(study, tmp_path, [], dry_run=True, remote=ServerFolder([], target))
    assert code == 0 and asked == [] and snapshot(study) == before
    assert set(snapshot(target)) == set(SERVER)
    assert "서버로 보낼 파일 6개\n  한자카드/ → 맨 위: 4개\n  notes/ → notes/: 1개\n" \
           "  언어지식/문법/ → 언어지식/문법/: 1개\n보내지 않는 파일 1개(넣기가 읽지 않는 자리)\n  언어지식/一回目問題.md" in shown
    assert "서버로 보낼 파일 6개, 서버에서 지워질 파일 0개" in shown and "멈춘다" not in shown

    code, remote, shown, asked = run(study, tmp_path, [], remote=ServerFolder([], target))
    assert code == 0 and asked == [] and snapshot(study) == before and remote.allowed == 0
    # 서버는 평평한 모양이 된다. 카드 폴더의 이름은 서버에 없다. 이름은 합친 꼴이다.
    sent = snapshot(target)
    assert sorted(sent) == sorted(SENT)
    assert sent["언어지식/문법/테마별 문법 정리.md"] == GRAMMAR.encode() and sent["0001~0008.md"] == CARD.encode()
    assert "노트를 보냈다: 바뀐 파일 6, 그대로인 파일 0, 서버에서 지운 파일 0" in shown


def test_fixes_in_each_folder_are_written_where_they_live(study, tmp_path):
    before = snapshot(study)
    items = [
        fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안")),
        fix(2, ("언어지식/문법/테마별 문법 정리.md", 3, "〜ないことには 〜하지 않고서는", "〜ないことには 〜하지 않고서는 〜할 수 없다"),
            label="〜ないことには", field="뜻"),
        fix(3, ("_분류.md", 2, "사람", "인물"), label="사람", field="카테고리"),
    ]
    target = server_copy(tmp_path, SERVER)
    code, remote, shown, asked = run(study, tmp_path, items, remote=ServerFolder(items, target))
    assert code == 0 and len(asked) == 1 and "3줄" in asked[0]
    cards, grammar = D("한자카드"), D("언어지식") + "/" + D("문법") + "/" + D("테마별 문법 정리.md")
    after = snapshot(study)
    changed = {name for name in after if after[name] != before[name]}
    assert changed == {cards + "/0001~0008.md", grammar, cards + "/" + D("_분류.md")}
    assert after[grammar] == GRAMMAR.replace("않고서는\n", "않고서는 〜할 수 없다\n").encode()
    assert after[cards + "/" + D("_분류.md")] == "시간\n인물\n".encode()
    # 보여 줄 때는 옵시디언에서의 자리로 적는다.
    assert "      한자카드/0001~0008.md 4줄" in shown and "      언어지식/문법/테마별 문법 정리.md 3줄" in shown
    # 백업도 옵시디언에서의 자리 그대로다. 옵시디언의 이름(풀어 쓴 꼴)을 바꾸지 않는다.
    stamp, = (tmp_path / "backup").iterdir()
    backups = snapshot(stamp)
    assert backups == {name: before[name] for name in changed}
    assert remote.reported() == [[{"id": 1, "applied": True}, {"id": 2, "applied": True}, {"id": 3, "applied": True}]]
    assert snapshot(target)["언어지식/문법/테마별 문법 정리.md"] == after[grammar]
    # 파일 이름은 바뀌지 않았다.
    assert sorted(before) == sorted(after)


def test_a_vault_with_no_card_folder_or_two_or_clashing_names_stops(study, tmp_path):
    with pytest.raises(tool.Stop, match="노트 폴더로 보이지 않는다"):
        run(study / "notes", tmp_path, [])
    other = study / "옛 카드"
    other.mkdir()
    (other / "0100~0107.md").write_bytes(b"x")
    with pytest.raises(tool.Stop, match="카드 파일이 든 폴더가 둘 이상"):
        run(study, tmp_path, [])
    (other / "0100~0107.md").unlink()
    # 카드 폴더 안의 notes/와 맨 위의 notes/가 서버에서 같은 자리로 간다.
    (study / D("한자카드") / "notes").mkdir()
    (study / D("한자카드") / "notes" / "勘案.md").write_bytes(b"x")
    remote = FakeRemote([])
    with pytest.raises(tool.Stop, match="이름이 같은 파일이 둘"):
        run(study, tmp_path, [], remote=remote)
    assert remote.calls == []


def test_sending_the_card_folder_alone_would_empty_notes_and_stops(study, tmp_path):
    # 서버에는 메모가 있다. 카드 폴더만 주면 그 메모와 문법 노트가 지워진다.
    memos = ["notes/m%02d.md" % index for index in range(30)]
    target = server_copy(tmp_path, SENT + memos)
    before, server_before = snapshot(study), snapshot(target)
    cards = study / D("한자카드")
    remote = ServerFolder([], target)
    with pytest.raises(tool.Stop, match=r"서버에서 파일 32개를 지우게 된다\(통째로 사라지는 폴더: notes, 언어지식\)") as stopped:
        run(cards, tmp_path, [], remote=remote)
    assert "--allow-delete" in stopped.value.hint
    # 아무것도 쓰기 전에 멈춘다. 고침의 목록도 받지 않는다.
    assert remote.calls == [] and remote.received is None
    assert snapshot(study) == before and snapshot(target) == server_before
    # 미리 보기는 멈추지 않고 지워질 파일과 멈출 것을 보여 준다.
    code, _, shown, _ = run(cards, tmp_path, [], dry_run=True, remote=ServerFolder([], target))
    assert code == 0 and "서버에서 지워질 파일 32개" in shown and "  지워질 파일: notes/m00.md" in shown
    assert "이대로 보내면 멈춘다" in shown and "(notes, 언어지식)" in shown
    assert snapshot(target) == server_before
    # 폴더 하나만 통째로 사라져도 멈춘다.
    target = server_copy(tmp_path / "one", SENT + ["어휘/시간.md"])
    with pytest.raises(tool.Stop, match=r"파일 1개를 지우게 된다\(통째로 사라지는 폴더: 어휘\)"):
        run(study, tmp_path, [], remote=ServerFolder([], target))
    assert "어휘/시간.md" in snapshot(target)
    # 지워도 되는 것이면 --allow-delete로 보낸다.
    code, remote, shown, _ = run(study, tmp_path, [], remote=ServerFolder([], target), extra=["--allow-delete"])
    assert code == 0 and remote.allowed == 1 and sorted(snapshot(target)) == sorted(SENT)
    assert "  지운 파일: 어휘/시간.md" in shown


def test_more_than_a_few_deletions_stop_but_renames_do_not_count(study, tmp_path):
    extra = ["옛 %d.md" % index for index in range(5)]
    # 풀어 쓴 꼴의 이름은 지우고 합친 꼴로 다시 쓰는 것이라 세지 않는다.
    renamed = [D("notes/勘案.md"), D("언어지식/문법/테마별 문법 정리.md")]
    target = server_copy(tmp_path, [name for name in SENT if "勘案" not in name and "문법" not in name] + extra)
    for name in renamed:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(b"old")
    code, remote, shown, _ = run(study, tmp_path, [], remote=ServerFolder([], target))
    assert code == 0 and remote.allowed == 5 + len([name for name in renamed if normalize("NFC", name) != name]) == 6
    assert sorted(snapshot(target)) == sorted(SENT)
    target = server_copy(tmp_path / "six", SENT + ["옛 %d.md" % index for index in range(6)])
    with pytest.raises(tool.Stop, match="파일 6개를 지우게 된다. 아무것도 쓰지 않았다"):
        run(study, tmp_path, [], remote=ServerFolder([], target))


def test_the_server_side_never_deletes_more_than_was_shown(study, tmp_path):
    target = server_copy(tmp_path, SENT + ["옛 1.md", "옛 2.md"])
    before = snapshot(target)
    remote = tool.Remote(None, str(target), "http://127.0.0.1:1")
    whole = tool.pack(tool.vault_files(str(study)))
    with pytest.raises(tool.Stop, match=r"미리 본 것\(1개\)보다 많다\(2개\). 아무것도 바꾸지 않았다"):
        remote.receive(whole, 1)
    assert snapshot(target) == before
    assert sorted(remote.receive(whole, 2)["deleted"]) == ["옛 1.md", "옛 2.md"]


def test_files_icloud_has_not_downloaded_stop_before_anything(study, tmp_path):
    # iCloud가 내려받지 않은 노트는 `.이름.icloud`로만 있다. 없는 파일로 치면 서버의 것이 지워진다.
    memo = study / "notes" / "勘案.md"
    memo.rename(study / "notes" / ".勘案.md.icloud")
    remote = FakeRemote([])
    with pytest.raises(tool.Stop, match=r"아직 내려받지 않은 파일이 있다.*notes/勘案.md") as stopped:
        run(study, tmp_path, [], remote=remote)
    assert "지금 다운로드" in stopped.value.hint and remote.calls == []
    # 보내지 않는 자리의 것은 상관없다.
    (study / "notes" / ".勘案.md.icloud").rename(memo)
    (study / D("언어지식") / ".二回目問題.md.icloud").write_bytes(b"")
    assert tool.read_vault(str(study)).skipped == ["언어지식/一回目問題.md"]


def test_a_real_run_shows_what_will_be_deleted_before_asking(study, tmp_path):
    target = server_copy(tmp_path, SENT + ["옛 1.md"])
    item = fix(1, ("0001~0008.md", 4, "勘案 かんなん 감안", "勘案 かんあん 감안"))
    shown = []
    remote = ServerFolder([item], target)
    args = tool.parse(["--vault", str(study), "--local", "--backup-dir", str(tmp_path / "backup")])

    def ask(question):
        shown.append("물음")
        return "n\n"
    assert tool.sync(args, remote, ask, shown.append) == 0
    assert shown.index("  지워질 파일: 옛 1.md") < shown.index("물음") < shown.index("  지운 파일: 옛 1.md")
