import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.db import make_engine, make_session_factory
from yomori.review import flag
from yomori.models import (
    Category, Intake, Kanji, KanjiReading, Memo, MemoLink, Word, WordCategory,
    WordGloss, WordKanji, WordRelation,
)

REGISTERED_KANJI = [
    ("一", "한 일"),
    ("二", "두 이"),
    ("三", "석 삼"),
    ("四", "넉 사"),
    ("五", "다섯 오"),
    ("六", "여섯 육"),
    ("七", "일곱 칠"),
    ("八", "여덟 팔"),
    ("九", "아홉 구"),
    ("十", "열 십"),
    ("百", "일백 백"),
    ("千", "일천 천"),
    ("上", "위 상"),
    ("下", "아래 하"),
    ("左", "왼 좌"),
    ("右", "오른 우"),
    ("中", "가운데 중"),
    ("大", "큰 대"),
    ("小", "작을 소"),
    ("月", "달 월"),
    ("日", "날 일"),
    ("年", "해 년"),
    ("早", "이를 조"),
    ("木", "나무 목"),
    ("林", "수풀 림"),
    ("山", "메 산"),
    ("川", "내 천"),
    ("土", "흙 토"),
    ("空", "빌 공"),
    ("田", "밭 전"),
    ("天", "하늘 천"),
    ("生", "날 생"),
    ("花", "꽃 화"),
    ("草", "풀 초"),
    ("虫", "벌레 충"),
    ("犬", "개 견"),
    ("人", "사람 인"),
    ("名", "이름 명"),
    ("女", "계집 녀"),
    ("男", "사내 남"),
    ("子", "아들 자"),
    ("目", "눈 목"),
    ("耳", "귀 이"),
    ("口", "입 구"),
    ("手", "손 수"),
    ("足", "발 족"),
    ("見", "볼 견"),
    ("音", "소리 음"),
    ("力", "힘 력"),
    ("気", "기운 기"),
    ("円", "둥글 원"),
    ("入", "들 입"),
    ("出", "날 출"),
    ("立", "설 립"),
    ("休", "쉴 휴"),
    ("先", "먼저 선"),
    ("夕", "저녁 석"),
    ("石", "돌 석"),
    ("火", "불 화"),
    ("水", "물 수"),
    ("明", "밝을 명"),
    ("命", "목숨 명"),
    ("迷", "미혹할 미"),
    ("鳴", "울 명"),
    ("妙", "묘할 묘"),
    ("工", "장인 공"),
    ("場", "마당 장"),
    ("説", "말씀 설"),
    ("朝", "아침 조"),
    ("文", "글월 문"),
    ("夜", "밤 야"),
    ("証", "증거 증"),
    ("解", "풀 해"),
    ("学", "배울 학"),
    ("事", "일 사"),
    ("合", "합할 합"),
    ("公", "공평할 공"),
    ("園", "동산 원"),
    ("講", "익힐 강"),
    ("演", "펼 연"),
    ("誤", "그르칠 오"),
    ("釈", "풀 석"),
    ("弁", "말씀 변"),
    ("未", "아닐 미"),
    ("堅", "굳을 견"),
    ("硬", "굳을 경"),
    ("固", "굳을 고"),
    ("案", "책상 안"),
    ("雨", "비 우"),
    ("赤", "붉을 적"),
    ("青", "푸를 청"),
    ("白", "흰 백"),
    ("貝", "조개 패"),
    ("金", "쇠 금"),
    ("玉", "구슬 옥"),
    ("竹", "대 죽"),
    ("糸", "실 사"),
    ("車", "수레 차"),
    ("本", "근본 본"),
    ("正", "바를 정"),
    ("字", "글자 자"),
    ("村", "마을 촌"),
    ("町", "밭두둑 정"),
    ("森", "수풀 삼"),
    ("海", "바다 해"),
    ("池", "못 지"),
    ("雪", "눈 설"),
    ("雲", "구름 운"),
    ("星", "별 성"),
    ("風", "바람 풍"),
    ("東", "동녘 동"),
    ("西", "서녘 서"),
    ("南", "남녘 남"),
    ("北", "북녘 북"),
    ("門", "문 문"),
    ("馬", "말 마"),
    ("牛", "소 우"),
    ("魚", "물고기 어"),
    ("鳥", "새 조"),
    ("米", "쌀 미"),
]

TEMPORARY_KANJI = [
    ("叩", "두드릴 고"),
    ("袋", None),
    ("勘", None),
]

KANJI_READINGS = [
    ("明", ("めい", "みょう"), (
        ("明かり", "あかり"), ("明るい", "あかるい"), ("明ける", "あける"),
        ("明らか", "あきらか"), ("明らむ", "あからむ"),
    )),
    ("名", ("めい", "みょう"), (("名", "な"),)),
    ("命", ("めい", "みょう"), (("命", "いのち"),)),
    ("迷", ("めい",), (("迷う", "まよう"),)),
    ("鳴", ("めい",), (("鳴く", "なく"), ("鳴る", "なる"))),
    ("妙", ("みょう",), ()),
    ("工", ("こう", "く"), ()),
    ("場", ("じょう",), (("場", "ば"),)),
    ("説", ("せつ", "ぜい"), (("説く", "とく"),)),
    ("日", ("にち", "じつ"), (("日", "ひ"), ("日", "か"))),
    ("朝", ("ちょう",), (("朝", "あさ"),)),
    ("文", ("ぶん", "もん"), (("文", "ふみ"),)),
    ("夜", ("や",), (("夜", "よ"), ("夜", "よる"))),
    ("証", ("しょう",), (("証", "あかし"),)),
    ("解", ("かい", "げ"), (("解く", "とく"), ("解ける", "とける"))),
    ("学", ("がく",), (("学ぶ", "まなぶ"),)),
    ("生", ("せい", "しょう"), (("生きる", "いきる"), ("生まれる", "うまれる"), ("生", "なま"))),
    ("事", ("じ", "ず"), (("事", "こと"),)),
    ("合", ("ごう", "がっ", "かっ"), (("合う", "あう"), ("合わせる", "あわせる"))),
    ("公", ("こう",), (("公", "おおやけ"),)),
    ("園", ("えん",), (("園", "その"),)),
    ("講", ("こう",), ()),
    ("演", ("えん",), ()),
    ("誤", ("ご",), (("誤る", "あやまる"),)),
    ("釈", ("しゃく",), ()),
    ("弁", ("べん",), ()),
    ("未", ("み",), (("未だ", "いまだ"),)),
    ("堅", ("けん",), (("堅い", "かたい"),)),
    ("硬", ("こう",), (("硬い", "かたい"),)),
    ("固", ("こ",), (("固い", "かたい"), ("固める", "かためる"))),
    ("案", ("あん",), ()),
]

# 연결은 표기에서의 위치, 읽기 종류, 카드 순서로 적는다.
WORDS = [
    ("説明", "せつめい", ("설명", "해명"), ((1, "음독", None), (2, "음독", 1))),
    ("証明", "しょうめい", ("증명",), ((1, "음독", None), (2, "음독", 2))),
    ("明朝", "みょうちょう", ("내일 아침",), ((1, "음독", 3), (2, "음독", None))),
    ("文明", "ぶんめい", ("문명",), ((1, "음독", None), (2, "음독", 4))),
    ("明日", "みょうにち", ("내일",), ((1, "음독", 5), (2, "음독", None))),
    ("明かり", "あかり", ("불빛",), ((1, "훈독", 6),)),
    ("明るい", "あかるい", ("밝다",), ((1, "훈독", 7),)),
    ("夜明け", "よあけ", ("새벽",), ((1, "훈독", None), (2, "훈독", 8))),
    ("明日", "あした", ("내일",), ((1, "특", 9), (2, "특", None))),
    ("明日", "あす", ("내일",), ((1, "특", 10), (2, "특", None))),
    ("工場", "こうじょう", ("공장",), ((1, "음독", 1), (2, "음독", 2))),
    ("工事", "こうじ", ("공사",), ((1, "음독", 2), (2, "음독", None))),
    ("場合", "ばあい", ("경우",), ((1, "훈독", 1), (2, "훈독", None))),
    ("公園", "こうえん", ("공원",), ((1, "음독", 1), (2, "음독", None))),
    ("講演", "こうえん", ("강연",), ((1, "음독", 1), (2, "음독", None))),
    ("学生", "がくせい", ("학생",), ((1, "음독", 1), (2, "음독", None))),
    ("解説", "かいせつ", ("해설", "설명"), ((1, "음독", 1), (2, "음독", None))),
    ("説く", "とく", ("설명하다",), ((1, "훈독", 1),)),
    ("釈明", "しゃくめい", ("해명",), ((1, "음독", 1), (2, "음독", None))),
    ("弁明", "べんめい", ("변명", "해명"), ((1, "음독", 1), (2, "음독", None))),
    ("誤解", "ごかい", ("오해",), ((1, "음독", 1), (2, "음독", None))),
    ("とっくに", "とっくに", ("진작에", "벌써"), ()),
    ("すでに", "すでに", ("이미", "벌써"), ()),
    ("もう", "もう", ("이제", "벌써"), ()),
    ("未だ", "いまだ", ("아직",), ((1, "훈독", 1),)),
    ("堅い", "かたい", ("단단하다", "견실하다"), ((1, "훈독", 1),)),
    ("硬い", "かたい", ("딱딱하다",), ((1, "훈독", 1),)),
    ("固い", "かたい", ("굳다", "단단하다"), ((1, "훈독", 1),)),
    ("叩く", "たたく", ("두드리다",), ((1, "훈독", None),)),
    ("袋叩き", "ふくろだたき", ("뭇매",), ((1, "훈독", None), (2, "훈독", None))),
    ("勘案", "かんあん", ("감안", "고려"), ((1, "모름", None), (2, "모름", None))),
]

WORD_OPTIONS = {
    ("明朝", "みょうちょう"): {
        "needs_review": True, "review_note": "みょうあさ로 읽는 경우가 있는지 확인해 주세요",
    },
    ("明日", "あした"): {"source": "메모"},
    ("明日", "あす"): {"source": "메모"},
    ("とっくに", "とっくに"): {"source": "어휘 노트"},
    ("すでに", "すでに"): {"source": "어휘 노트"},
    ("もう", "もう"): {"source": "어휘 노트"},
    ("叩く", "たたく"): {"source": "어휘 노트"},
    ("袋叩き", "ふくろだたき"): {"source": "어휘 노트"},
    ("勘案", "かんあん"): {"source": "화면 입력", "pos": "명사", "agent_done": False},
}

CATEGORY_NAMES = ("학교", "말", "시간", "강조")
WORD_CATEGORIES = [
    (("説明", "せつめい"), "학교", "나"),
    (("説明", "せつめい"), "말", "에이전트"),
    (("学生", "がくせい"), "학교", "나"),
    (("とっくに", "とっくに"), "시간", "나"),
    (("とっくに", "とっくに"), "강조", "에이전트"),
]

RELATIONS = [
    (("説明", "せつめい"), ("解説", "かいせつ"), "동의", None),
    (("説明", "せつめい"), ("説く", "とく"), "동의", None),
    (("説明", "せつめい"), ("釈明", "しゃくめい"), "유의", "釈明은 오해나 비난에 대해 사정을 밝히는 것"),
    (("説明", "せつめい"), ("弁明", "べんめい"), "유의", "弁明은 자기 잘못에 대해 변명하는 느낌"),
    (("説明", "せつめい"), ("誤解", "ごかい"), "반의", None),
    (
        ("とっくに", "とっくに"), ("すでに", "すでに"), "유의",
        "すでに는 글에서 많이 쓰고, とっくに는 '훨씬 전에 이미'라고 힘주어 말할 때 쓴다",
    ),
    (("とっくに", "とっくに"), ("もう", "もう"), "유의", "もう는 가장 넓게 쓰는 말이고 시점이 가깝다"),
    (("とっくに", "とっくに"), ("未だ", "いまだ"), "반의", None),
]

MEMOS = [
    (
        "かたい", "같은 훈 다른 한자",
        "堅い는 견실한 사람과 안정된 직업, 硬い는 딱딱한 돌과 융통성 없는 머리, 固い는 굳게 닫힌 뚜껑에 쓴다.\n",
        """# かたい
종류: 같은 훈, 다른 한자
다루는 것: 堅い, 硬い, 固い, 難い

## 한눈에 보기
| 표기 | 핵심 | 주로 쓰는 대상 | 반대말 |
| --- | --- | --- | --- |
| 堅い | 튼튼하고 빈틈이 없어 믿음직함 | 성격, 신념, 수비, 직업, 약속 | 脆い |
| 硬い | 돌이나 쇠처럼 단단함. 딱딱하고 경직됨 | 돌, 금속, 뼈, 머리, 문장 | 柔らかい |
| 固い | 뭉쳐서 덩어리가 됨. 꽉 다물어 움직이지 않음 | 떡, 밥, 주먹, 입, 결의 | 緩い |
| 難い | 하기 어려움 | 想像に難くない 같은 굳은 표현 | 易い |

## 하나씩
### 堅い
쉽게 무너지거나 변하지 않아 믿을 수 있는 단단함. 주로 추상적인 대상이나 사람의 성향에 쓴다.
- 堅い職業 / かたいしょくぎょう / 안정적이고 착실한 직업
- 守りが堅い / まもりがかたい / 수비가 탄탄하다

### 硬い
광물이나 금속의 단단함, 또는 생각·문장·분위기가 유연하지 못하고 경직된 상태.
- 石が硬い / いしがかたい / 돌이 단단하다
- 頭が硬い / あたまがかたい / 융통성이 없다

### 固い
- 固く閉まったふた / かたくしまったふた / 굳게 닫힌 뚜껑

### 難い
하기 어렵다는 뜻. 지금은 굳은 표현에만 남아 있다.
- 想像に難くない / そうぞうにかたくない / 상상하기 어렵지 않다

## 구분하는 법
- 믿음직하고 탄탄함(수비, 직업, 승리)은 堅い
- 돌이나 쇠처럼 딱딱함, 융통성 없음은 硬い
- 식어서 굳음, 꽉 쥠은 固い

## 보충한 것
- 難い: 원본에 없어서 더함
- 반대말: 칸을 채움
""",
        ["難い: 원본에 없어서 더함", "반대말: 칸을 채움"],
    ),
    ("明日", "단어 자료", "明日는 あした 또는 あす로 읽는다.", None, None),
    ("あく", None, "明ける와 비슷한 말의 쓰임을 나중에 비교할 것.", None, None),
]


def _insert_sample(session: Session) -> None:
    kanji = {}
    number = 0
    for char, meaning in REGISTERED_KANJI:
        # 화면 확인용으로 지어낸 번호다.
        number = 534 if char == "明" else number + 1
        item = Kanji(char=char, meaning=meaning, status="등록", book_id=f"{number:04}")
        session.add(item)
        kanji[char] = item
    for char, meaning in TEMPORARY_KANJI:
        item = Kanji(char=char, meaning=meaning, status="임시")
        session.add(item)
        kanji[char] = item
    kanji["明"].needs_review = True
    kanji["明"].review_note = "훈 明らむ(あからむ)의 읽기가 맞는지 확인해 주세요"

    for char, on, kun in KANJI_READINGS:
        for reading in on:
            session.add(KanjiReading(kanji=kanji[char], kind="음", reading=reading))
        for surface, reading in kun:
            session.add(KanjiReading(kanji=kanji[char], kind="훈", surface=surface, reading=reading))

    memos = {}
    for slug, kind, original, body, additions in MEMOS:
        memo = Memo(slug=slug, kind=kind, original=original, body=body, additions=additions)
        session.add(memo)
        memos[slug] = memo

    words = {}
    for surface, reading, glosses, links in WORDS:
        key = (surface, reading)
        options = {"source": "책", "agent_done": True} | WORD_OPTIONS.get(key, {})
        word = Word(surface=surface, reading=reading, **options)
        if word.source == "메모":
            word.source_memo = memos["明日"]
        session.add(word)
        words[key] = word
        written_by = "에이전트" if word.source == "화면 입력" else "옮겨 적음"
        for position, gloss in enumerate(glosses, 1):
            session.add(WordGloss(word=word, position=position, gloss=gloss, written_by=written_by))
        for position, reading_type, card_order in links:
            session.add(WordKanji(
                word=word, kanji=kanji[surface[position - 1]], position=position,
                reading_type=reading_type, card_order=card_order,
            ))

    categories = {}
    for name in CATEGORY_NAMES:
        category = Category(name=name)
        session.add(category)
        categories[name] = category
    for key, name, assigned_by in WORD_CATEGORIES:
        session.add(WordCategory(word=words[key], category=categories[name], assigned_by=assigned_by))

    for first, second, kind, note in RELATIONS:
        session.add(WordRelation(
            word_a=words[first], word_b=words[second], kind=kind, note=note, created_by="에이전트",
        ))

    for char in "堅硬固":
        session.add(MemoLink(memo=memos["かたい"], kanji=kanji[char], linked_by="다루는 것"))
        session.add(MemoLink(
            memo=memos["かたい"], word=words[(f"{char}い", "かたい")], linked_by="다루는 것",
        ))
    for slug in ("明日", "あく"):
        session.add(MemoLink(memo=memos[slug], kanji=kanji["明"], linked_by="카드 링크"))

    session.add(Intake(
        word=words[("勘案", "かんあん")], surface="勘案", reading="かんあん",
        step="카테고리", status="진행 중", in_dict=True,
    ))

    # 확인 필요는 후보로 남긴다. 화면의 띠가 후보를 줄로 보여 준다.
    session.flush()
    for item in (kanji["明"], words[("明朝", "みょうちょう")]):
        note, item.needs_review, item.review_note = item.review_note, False, None
        flag(item, note)


def main() -> int:
    engine = make_engine()
    try:
        with make_session_factory(engine)() as session:
            if session.scalar(select(Kanji.id).limit(1)) is not None or (
                session.scalar(select(Word.id).limit(1)) is not None
            ):
                print("이미 자료가 있어 예시 자료를 넣지 않습니다.", file=sys.stderr)
                return 1
            _insert_sample(session)
            session.commit()
    finally:
        engine.dispose()

    print(
        f"한자 {len(REGISTERED_KANJI) + len(TEMPORARY_KANJI)}, 단어 {len(WORDS)}, "
        f"카테고리 {len(CATEGORY_NAMES)}, 메모 {len(MEMOS)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
