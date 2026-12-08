from pathlib import Path

from yomori.importer.parse import read_notes

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def test_sample_note_reads_with_its_planted_errors():
    # samples/README.md의 정답표가 가리키는 틀린 곳이 노트에 그대로 있어야 한다
    notes = read_notes(SAMPLES)
    assert [(card.char, card.book_id) for card in notes.cards] == [
        ("硬", "9001"), ("港", "9002"), ("雪", "9003"),
    ]
    assert sum(len(card.words) for card in notes.cards) == 15
    words = {word.surface: word for card in notes.cards for word in card.words}
    assert words["硬貨"].reading == "こうが"
    assert words["出港"].glosses == ["입항"]
    assert words["除雪"].glosses == ["재설"]
    assert notes.unreadable == notes.fixed == []
