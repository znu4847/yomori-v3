from dataclasses import dataclass, field

from yomori.importer.parse import Excluded, Fixed, Unreadable


@dataclass
class ImportReport:
    counts: dict[str, dict[str, int]] = field(default_factory=lambda: {
        kind: dict.fromkeys(("created", "updated", "skipped"), 0)
        for kind in ("kanji", "word", "memo", "category", "grammar")
    })
    provisional_kanji: list[str] = field(default_factory=list)
    promoted_kanji: list[str] = field(default_factory=list)
    unreadable: list[Unreadable] = field(default_factory=list)
    fixed: list[Fixed] = field(default_factory=list)
    # 표기에 한자가 없어 넣지 않은 항목. 읽지 못한 부분(형식 오류)과 따로 둔다
    excluded: list[Excluded] = field(default_factory=list)
    needs_review: list[dict[str, str | int]] = field(default_factory=list)
    kept_edited: list[dict[str, str]] = field(default_factory=list)
    missing_memos: list[dict[str, str | int]] = field(default_factory=list)
    gone: list[dict[str, str]] = field(default_factory=list)
    tasks: dict[str, int] = field(default_factory=lambda: dict.fromkeys(
        ("check_words", "reading_type", "merge_glosses", "kanji_meaning"), 0,
    ))

    def count(self, kind: str, action: str) -> None:
        self.counts[kind][action] += 1

    def total(self, action: str) -> int:
        return sum(counts[action] for counts in self.counts.values())

    def keep(self, kind: str, label: str, note: str) -> None:
        self.kept_edited.append({"kind": kind, "label": label, "note": note})
