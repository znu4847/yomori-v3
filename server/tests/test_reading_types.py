import pytest

from yomori.importer.cards import guess_reading_types
from yomori.importer.readings import infer_reading_types, sound_changed

ON = "음"
KUN = "훈"
READINGS = {
    "学": [(ON, "がく", "")], "校": [(ON, "こう", "")],
    "出": [(ON, "しゅつ", ""), (KUN, "でる", "出る")], "発": [(ON, "はつ", "")],
    "会": [(ON, "かい", ""), (KUN, "あう", "会う")], "社": [(ON, "しゃ", "")],
    "袋": [(ON, "たい", ""), (KUN, "ふくろ", "袋")], "叩": [(ON, "こう", ""), (KUN, "たたく", "叩く")],
    "一": [(ON, "いち", ""), (ON, "いつ", "")], "本": [(ON, "ほん", ""), (KUN, "もと", "本")],
    "心": [(ON, "しん", ""), (KUN, "こころ", "心")], "配": [(ON, "はい", ""), (KUN, "くばる", "配る")],
    "気": [(ON, "き", ""), (KUN, "き", "気")], "元": [(ON, "げん", "")],
    "明": [(ON, "めい", ""), (KUN, "あける", "明ける")], "日": [(ON, "にち", ""), (KUN, "ひ", "日")],
}


def test_sound_changed_forms():
    # 連濁은 첫머리가 아닐 때만, は행은 っ과 ん 뒤에서 ぱ행도 된다.
    assert sound_changed("かい", "음독", "", False) == []
    assert sound_changed("かい", "음독", "き", True) == [("がい", False)]
    assert sound_changed("はい", "음독", "ん", True) == [("ばい", False), ("ぱい", False)]
    assert sound_changed("はい", "음독", "き", True) == [("ばい", False)]
    # 促音化는 음의 끝 つ, ち, く, き에만, 마지막 글자가 아닐 때만 있다.
    assert sound_changed("がく", "음독", "", False) == [("がっ", True)]
    assert sound_changed("がく", "음독", "", True) == []
    assert sound_changed("ふくろ", "훈독", "", False) == []
    assert sound_changed("はつ", "음독", "っ", False) == [
        ("ばつ", False), ("ぱつ", False), ("はっ", True), ("ばっ", True), ("ぱっ", True),
    ]


@pytest.mark.parametrize(("surface", "reading", "exact", "changed"), [
    ("学校", "がっこう", {1: "음독"}, {0: "음독", 1: "음독"}),
    ("出発", "しゅっぱつ", {}, {0: "음독", 1: "음독"}),
    ("会社", "かいしゃ", {0: "음독", 1: "음독"}, {0: "음독", 1: "음독"}),
    ("袋叩き", "ふくろだたき", {0: "훈독"}, {0: "훈독", 1: "훈독"}),
    ("一本", "いっぽん", {}, {0: "음독", 1: "음독"}),
    ("心配", "しんぱい", {0: "음독"}, {0: "음독", 1: "음독"}),
    # 음과 훈이 같은 소리이면 어느 쪽인지 정하지 못한다.
    ("元気", "げんき", {0: "음독"}, {0: "음독"}),
    # 促音 뒤에 올 수 없는 소리 앞에서는 促音化로 보지 않는다.
    ("学明", "がっめい", {1: "음독"}, {1: "음독"}),
    ("明日", "あした", {}, {}),
])
def test_infer_with_sound_changes(surface, reading, exact, changed):
    assert infer_reading_types(surface, reading, READINGS) == exact
    assert guess_reading_types(surface, reading, READINGS) == changed


def test_disagreement_between_exact_and_changed_is_left_undecided():
    # 음 `し`가 그대로 맞지만 훈 `すし`의 連濁으로도 맞는다. 어느 쪽인지 정하지 않고 에이전트에게 넘긴다.
    readings = {
        "稲": [(KUN, "いね", "稲"), (KUN, "いな", "稲")], "荷": [(ON, "か", ""), (KUN, "に", "荷")],
        "鮨": [(ON, "し", ""), (KUN, "すし", "鮨")],
    }
    assert infer_reading_types("稲荷鮨", "いなりずし", readings) == {0: "훈독", 2: "음독"}
    assert guess_reading_types("稲荷鮨", "いなりずし", readings) == {0: "훈독"}
    # 어긋나지 않으면 그대로 맞은 것이 남는다.
    assert guess_reading_types("稲", "いね", readings) == {0: "훈독"}
