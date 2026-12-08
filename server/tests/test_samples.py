from pathlib import Path

from yomori.importer.parse import read_notes

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def test_samples_read_cleanly_with_the_planted_errors():
    # samples/README.md의 표와 정답표가 가리키는 것이 노트에 그대로 있어야 한다
    notes = read_notes(SAMPLES)
    assert len(notes.cards) == 31
    assert sum(len(card.words) for card in notes.cards) == 203
    assert [card.book_id for card in notes.cards][-3:] == ["9001", "9002", "9003"]
    words = {word.surface: word for card in notes.cards for word in card.words}
    assert words["硬貨"].reading == "こうが"
    assert words["出港"].glosses == ["입항"]
    assert words["除雪"].glosses == ["재설"]
    assert notes.unreadable == notes.fixed == []
