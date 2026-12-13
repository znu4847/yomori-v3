"""v3 노트 넣기: 화면에서 넣은 노트의 형식 판별과 형식별 읽기. 명세 "v3 워크플로"의 "형식 판별".

화면에서 올린 파일이나 붙여넣은 글은 폴더가 없어 형식을 모른다. 읽기 전에 판별기(jev)에게 묻고 확률을 받는다.
판별기는 인터페이스(`Classifier`) 뒤에 둔다. 시험은 가짜 판별기로 하고, 키가 없거나 답이 없으면 확률 없이 사람에게 묻는다.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from yomori.importer.parse import (
    CARD, EXPRESSIONS, UPLOADS, VOCABULARY, Excluded, Fixed, Notes, Unreadable, WordLine, exclude_kana_words, read_card_file,
    read_expressions, read_vocabulary,
)
from yomori.importer.readings import is_kana, is_kanji

log = logging.getLogger(__name__)

# 판별기의 선택지. 앞의 셋이 넣을 수 있는 형식이다
NOT_STUDY = "not_study"
CHOICES = ("kanji_card", "vocab", "expression", NOT_STUDY)
LABELS = {"kanji_card": "한자 카드", "vocab": "어휘 노트", "expression": "표현 노트", NOT_STUDY: "일본어 학습 노트가 아님"}
# 형식마다 노트 폴더 안에서 두는 폴더(`.uploads/카드` 등)와 읽는 규칙(`importer/parse.py`)
FOLDERS = {"kanji_card": CARD, "vocab": VOCABULARY, "expression": EXPRESSIONS}

# 판별기가 받는 것: 노트의 글. 돌려주는 것: 선택지마다의 확률. 키가 없거나 답이 없으면 None이다.
Classifier = Callable[[str], dict[str, float] | None]


# jev (TypeSafe AI의 System One 모델). 공개 문서(docs.typesafe.ai의 Quick Start, Choice, API reference)에서 확인한 모양:
# POST https://api.typesafe.ai/v1/systemone, `Authorization: Bearer <키>`,
# 본문 {"model", "state", "questions": {<id>: {"type": "choice", "instructions", "criteria": {이름: 설명}}}},
# 답 {"answers": {<id>: {"choice", "confidence", "probabilities": {이름: 확률}}}}.
# 문서에 없는 것(시간 제한, 요청 한도)은 정하지 않았다. 답이 늦으면 아래 시간에서 끊고 사람에게 묻는다.
JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_MODEL = "jev-latest"
JEV_TIMEOUT = 20
# 키는 Ubuntu에만, 저장소와 데이터 폴더 밖에 둔다. 권한 600, 한 줄 `JEV_API_KEY=...`
JEV_KEY_FILE = Path("~/.config/yomori/jev.env")
QUESTION = "format"
INSTRUCTIONS = (
    "This is a note a Korean learner of Japanese wrote by hand into a text file. "
    "Which kind of note is it?"
)
CRITERIA = {
    "kanji_card": (
        "Kanji cards: blocks that start with '## <one kanji> <Korean meaning>', then a 4-digit ID line, "
        "then sections like '### 음독', '### 훈독', '### 음', '### 훈' listing words with readings and Korean meanings"
    ),
    "vocab": "Vocabulary list: one word per line, written form, kana reading and Korean meaning (e.g. '急きょ きゅうきょ 급히')",
    "expression": (
        "Expression notes: blocks that start with '## <Japanese expression or pattern>' followed by "
        "field lines such as '읽기:', '뜻:', '붙는 꼴:', '예문:', '비슷한 것:'"
    ),
    NOT_STUDY: "Anything else: not a Japanese study note (a diary, code, a shopping list, other languages)",
}


class NoRedirect(HTTPRedirectHandler):
    """넘겨주기를 따르지 않는다. 따르면 키가 든 머리가 다른 곳으로 간다. 넘겨주면 답이 없는 것으로 친다."""

    def redirect_request(self, *_args, **_kwargs):
        return None


OPENER = build_opener(NoRedirect)


def read_key(path: Path = JEV_KEY_FILE) -> str | None:
    """키 파일의 `JEV_API_KEY=` 값. 파일이 없거나 비었으면 None. 키는 로그에도 오류에도 남기지 않는다."""
    try:
        lines = path.expanduser().read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        name, _, value = line.strip().removeprefix("export ").partition("=")
        if name.strip() == "JEV_API_KEY":
            value = value.strip().strip("'\"")
            return value or None
    return None


def probabilities_from(answer: object) -> dict[str, float] | None:
    """jev의 답에서 선택지마다의 확률. 모양이 다르면 None이다."""
    try:
        found = answer["answers"][QUESTION]["probabilities"]  # type: ignore[index]
    except (KeyError, TypeError):
        return None
    if not isinstance(found, dict):
        return None
    result = {}
    for choice in CHOICES:
        value = found.get(choice)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            return None
        result[choice] = float(value)
    return result


def jev(text: str, key_file: Path = JEV_KEY_FILE) -> dict[str, float] | None:
    key = read_key(key_file)
    if key is None:
        return None
    body = {
        "model": JEV_MODEL, "state": text,
        "questions": {QUESTION: {"type": "choice", "instructions": INSTRUCTIONS, "criteria": CRITERIA}},
    }
    request = Request(
        JEV_URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with OPENER.open(request, timeout=JEV_TIMEOUT) as response:
            answer = json.loads(response.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        # 키가 든 요청 머리는 남기지 않는다. 무엇이 실패했는지만 적는다
        log.warning("jev가 답하지 않았다: %s", type(exc).__name__)
        return None
    found = probabilities_from(answer)
    if found is None:
        log.warning("jev의 답의 모양이 다르다")
    return found


# 판별기를 바꿔 끼우는 자리. 시험은 가짜 판별기를 넣는다
classifier: Classifier = jev


def classify(text: str) -> dict[str, float] | None:
    try:
        return classifier(text)
    except Exception:
        log.exception("판별기에서 오류가 났다")
        return None


def decide(probabilities: dict[str, float] | None, threshold: float | None) -> str | None:
    """확률이 선을 넘는 선택지. 선이 없거나, 확률이 없거나, 넘는 것이 없으면 None(사람에게 묻는다)."""
    if threshold is None or probabilities is None:
        return None
    choice = max(CHOICES, key=lambda name: probabilities.get(name, 0.0))
    return choice if probabilities.get(choice, 0.0) > threshold else None


# 학습 노트가 아닌 입력. 명세 "v3 워크플로"의 "학습 노트가 아닌 입력은 넣지 않는다"(2026-12-14 znu).
# 판별기(jev)의 "학습 노트 아님"에 더해, 넣기 전에 코드가 꼴을 본다. 모델이나 에이전트를 부르기 전이다.

# 반각 가타카나(`ｦ`부터 `ﾟ`까지)
HALF_WIDTH_KANA = ("\uff66", "\uff9f")
# 일본어 문장의 끝과 사이에 오는 문장 부호. 단어 줄에는 오지 않는다
SENTENCE_MARKS = set("。！？")


def has_japanese(text: str) -> bool:
    """가나나 한자가 한 글자라도 있다. 한자만 있는 글(중국어일 수 있다)은 여기서 거르지 않고 판별기가 가른다."""
    return any(is_kana(char) or is_kanji(char) or HALF_WIDTH_KANA[0] <= char <= HALF_WIDTH_KANA[1] for char in text)


def word_form(word: WordLine) -> bool:
    """단어/읽기/뜻 꼴의 단어. 표기에 일본어가 있고, 줄에 일본어 문장 부호(`。！？`)가 없다.

    영어나 한국어 낱말을 표기 자리에 둔 줄(`apple りんご 사과`)은 표기에 일본어가 없다. 일본어 문장을 띄어 쓴 줄
    (`今日は いい 天気です。`)은 문장 부호가 있다. 뜻은 어느 글자로 적어도 된다(일본어 풀이, 한자어, 가타카나)."""
    text = word.surface + word.reading + "".join(word.glosses)
    return has_japanese(word.surface) and not SENTENCE_MARKS & set(text)


# 형식별 읽기

@dataclass
class Reading:
    # 항목과 단어는 한자 없는 항목을 빼기 전의 수다
    items: int
    words: int
    unreadable: int
    # 표기에 한자가 없어 뺀 단어와 표현
    excluded: list[Excluded]
    cards: int = 0
    # 단어/읽기/뜻 꼴인 항목(`word_form`)의 수. 한자 카드는 카드의 수, 표현은 읽은 표현의 수다(파서가 꼴을 본다)
    word_forms: int = 0
    # 읽지 못한 부분(형식 오류)과 저절로 고친 것. 넣기의 실행 기록과 같은 모양이다
    rejected: list[Unreadable] = field(default_factory=list)
    fixed: list[Fixed] = field(default_factory=list)

    @property
    def kept(self) -> int:
        """빼고 남은 단어(처리 대상)의 수."""
        return self.words - len(self.excluded)

    @property
    def all_excluded(self) -> bool:
        """읽은 것이 있는데 넣을 것이 하나도 남지 않았다. 한자 카드는 카드 자체가 남으므로 아니다."""
        return self.items > 0 and self.kept == 0 and not self.cards


def read_as(format: str, name: str, text: str) -> Reading:
    """노트를 그 형식으로 읽어 본다. 항목은 카드 형식이면 카드, 어휘와 표현이면 단어(블록)다.

    표기에 한자가 없는 단어와 표현은 넣을 때처럼 뺀다(`exclude_kana_words`). 수는 빼기 전의 것이다.
    """
    notes = Notes()
    file = f"{UPLOADS}/{FOLDERS[format]}/{name}"
    if format == "kanji_card":
        read_card_file(file, text, set(), notes)
        items, words = len(notes.cards), sum(len(card.words) for card in notes.cards)
        forms = items
    elif format == "vocab":
        notes.vocabulary.append(read_vocabulary(file, text, notes))
        words = items = len(notes.vocabulary[0].words)
        forms = sum(word_form(word) for word in notes.vocabulary[0].words)
    else:
        notes.expressions.append(read_expressions(file, text, notes))
        words = items = forms = len(notes.expressions[0].words)
    # 한자 없는 항목을 빼기 전에 센다(빼는 것은 일본어 단어이고, 꼴은 맞는다)
    excluded = exclude_kana_words(notes)
    return Reading(
        items, words, len(notes.unreadable), excluded, cards=len(notes.cards),
        rejected=notes.unreadable, fixed=notes.fixed, word_forms=forms,
    )

