"""예문 쓰기 `example`의 모양 검사와 결과 넣기. 지시문은 `example_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `example`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.

틀린 예문은 학습자에게 해롭다. 코드로 볼 수 있는 것은 여기서 본다. 그 단어가 문장에 들어 있는가,
읽기가 가나뿐이고 문장과 맞는가, 읽기에 그 단어의 읽기가 들어 있는가다.
문장이 자연스러운가와 한국어 뜻이 맞는가는 보지 못한다.

검사는 둘로 나뉜다. 답 전체의 모양(키, ref, 값의 종류, ref마다의 수)이 틀리면 묶음을 다시 시킨다(`check`).
예문 하나가 위의 것에 어긋나면 그 예문만 넣지 않는다(`apply`가 `judge`로 본다). 서른 단어 가운데 하나가
어긋났다고 묶음을 통째로 다시 시키면 토큰이 곱으로 들고, 세 번 어긋나면 서른 단어가 모두 예문 없이 굳는다.
넣지 않은 예문의 자리는 비어 있는 채로 남아 다음 넣기에서 다시 올라간다.

단어마다 예문은 셋까지다(`EXAMPLES_PER_WORD`). 작업의 줄이 써 줄 수(`count`)와 이미 있는 예문(`existing`)을 싣고,
에이전트는 ref마다 하나에서 `count`개까지 답한다. 넣을 때는 그때 모자란 만큼만 넣는다.
"""
import logging
import unicodedata
from typing import Any

from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_ref, target_words
from yomori.agent.relate import storable
from yomori.importer.example import (
    EXAMPLES_PER_WORD, asked_for, examples_of, load_glosses, refresh_rows, row_hash, standing, word_hash,
)
from yomori.importer.readings import hiragana, is_kana, is_kanji
from yomori.importer.expressions import is_expression
from yomori.models import Example, Task

log = logging.getLogger(__name__)

KEYS = {"ref", "sentence", "reading", "korean", "form", "unsure"}
# 가나의 자리에 있지만 읽기에 그대로 나오지 않는 글자. 가나가 아닌 글자처럼 다룬다. (三ヶ月 さんかげつ)
NOT_READ_AS_WRITTEN = frozenset("ヶヵゝゞヽヾ")
# 품사에 이 이름이 있으면 활용하는 말로 본다. 이름에 "동사"가 든 것(동사, する동사, 보조동사, 조동사)도 그렇다.
# 표현은 동사로 끝나는 것이 있어 함께 둔다. 웹에서 확인한 단어의 품사는 에이전트가 쓴 글이라 "형용사"도 둔다.
CONJUGATING = {"い형용사", "보조형용사", "형용사", "표현"}
# 활용할 때 끝의 두 글자가 바뀌는 말. (察する → 察し, 感ずる → 感じ)
TWO_LETTER_ENDINGS = ("する", "ずる")


def is_mark(char: str) -> bool:
    """읽기를 문장에 댈 때 빼고 보는 글자. 문장 부호, 기호, 공백이다. 장음 기호(ー)와 々는 글자다."""
    return char.isspace() or unicodedata.category(char)[0] in "PSZ"


def is_hiragana(char: str) -> bool:
    return "\u3041" <= char <= "\u3096"


def is_japanese(char: str) -> bool:
    """예문의 문장에 쓸 수 있는 글자인가. 막으려는 것은 다른 나라의 글자다. 기호(％, ℃)와 문장 부호는 된다."""
    category = unicodedata.category(char)
    if category[0] == "L":
        return (
            is_kana(char) or is_kanji(char) or char in "々〆ヶヵ" or "\uff66" <= char <= "\uff9f"
            or "a" <= char.lower() <= "z" or "ａ" <= char.lower() <= "ｚ"
        )
    if category == "Nd":
        return "0" <= char <= "9" or "０" <= char <= "９"
    if category[0] == "M":
        # 다른 나라의 글자에 붙는 표시다. 가나의 탁점을 따로 적은 것만 된다.
        return char in "\u3099\u309a"
    return True


def has_hangul(text: str) -> bool:
    return any("\uac00" <= char <= "\ud7a3" for char in text)


def has_kana(text: str) -> bool:
    return any(is_kana(char) for char in text)


def conjugates(surface: str, pos: str | None) -> bool:
    """활용하는 말로 볼 것인가. 표기가 히라가나로 끝나고, 품사가 없거나 활용하는 품사가 있다."""
    if not surface or not is_hiragana(surface[-1]):
        return False
    names = {name.strip() for name in (pos or "").split(",") if name.strip()}
    return not names or any("동사" in name or name in CONJUGATING for name in names)


def surface_stem(surface: str) -> str:
    """표기에서 활용해도 바뀌지 않는 앞부분. (明ける → 明け, 感ずる → 感, 来る → 来, する → 빈 글)"""
    if surface == "くる":
        return ""
    if surface.endswith("来る"):
        return surface[:-1]
    return surface[:-2] if surface.endswith(TWO_LETTER_ENDINGS) else surface[:-1]


def reading_stem(reading: str, surface: str) -> str:
    """읽기에서 활용해도 바뀌지 않는 앞부분. 来る는 소리가 바뀌어 두 글자를 뗀다. (くる → 빈 글, かんずる → かん)"""
    if surface.endswith(TWO_LETTER_ENDINGS) or surface.endswith("来る") or surface == "くる":
        return reading[:-2]
    return reading[:-1]


def surfaces_of(surface: str) -> list[str]:
    """표기 둘을 가운뎃점으로 이어 적은 단어(将亦・将又)의 표기들. 가타카나 낱말의 가운뎃점(ケース・バイ・ケース)은 나누지 않는다."""
    parts = [part for part in surface.split("・") if part]
    if len(parts) > 1 and all(any(is_kanji(char) for char in part) for part in parts):
        return parts
    return [surface]


def pieces_of(sentence: str) -> list[str | None]:
    """문장을 조각으로 나눈다. 가나는 그 글자, 가나가 아닌 글자가 이어진 곳은 None이다. 문장 부호는 뺀다."""
    pieces: list[str | None] = []
    for char in sentence:
        if is_mark(char):
            continue
        if is_kana(char) and char not in NOT_READ_AS_WRITTEN:
            pieces.append(char)
        elif not pieces or pieces[-1] is not None:
            pieces.append(None)
    return pieces


def fit_table(pieces: list[str | None], kana: list[str]) -> list[list[bool]]:
    """fits[i][j]: 문장의 i번째 조각부터가 읽기의 j번째 글자부터와 맞는가."""
    count, length = len(pieces), len(kana)
    fits = [[False] * (length + 1) for _ in range(count + 1)]
    fits[count][length] = True
    for i in range(count - 1, -1, -1):
        for j in range(length - 1, -1, -1):
            if pieces[i] is None:
                fits[i][j] = fits[i + 1][j + 1] or fits[i][j + 1]
            else:
                fits[i][j] = hiragana(pieces[i]) == kana[j] and fits[i + 1][j + 1]
    return fits


def reading_kana(reading: str) -> list[str]:
    return [hiragana(char) for char in reading if not is_mark(char)]


def aligns(sentence: str, kana: list[str]) -> bool:
    return fit_table(pieces_of(sentence), kana)[0][0]


def align_reading(sentence: str, reading: str) -> str:
    """읽기를 문장에 대어 본다. 맞으면 문장의 가타카나를 되살린 읽기를 돌려주고, 어긋나면 ValueError다.

    문장의 가나는 읽기에 같은 차례로 있어야 하고, 가나가 아닌 글자가 이어진 곳마다 읽기에 한 글자 이상이 있어야 한다.
    문장 부호, 기호, 공백은 빼고 본다. 가타카나와 히라가나는 같은 것으로 견준다.
    """
    pieces = pieces_of(sentence)
    places = [index for index, char in enumerate(reading) if not is_mark(char)]
    other = "".join(reading[index] for index in places if not is_kana(reading[index]))
    if other:
        raise ValueError(f"읽기에 가나가 아닌 글자가 있다: {other}")
    kana = [hiragana(reading[index]) for index in places]
    fits = fit_table(pieces, kana)
    if not fits[0][0]:
        raise ValueError(f"읽기가 문장과 맞지 않는다: {sentence} / {reading}")

    # 맞는 자리를 따라가며, 가나의 자리에는 문장의 글자를 적는다. ぴあの로 적어 온 것이 ピアノ가 된다.
    fixed = list(reading)
    j = 0
    for i, piece in enumerate(pieces):
        if piece is None:
            j += 1
            while not fits[i + 1][j]:
                j += 1
        else:
            fixed[places[j]] = piece
            j += 1
    return "".join(fixed)


def read_at(sentence: str, at: int, form: str, reading: str, own: str, conjugating: bool) -> bool:
    """문장의 `at`에 있는 `form`이 그 단어의 읽기로 읽히는가.

    읽기를 셋으로 나눠, 앞은 그 자리의 앞 문장에, 가운데는 `form`에, 뒤는 뒤 문장에 맞는지 본다.
    가운데는 그 단어의 읽기여야 한다. 활용하는 말은 그 읽기의 앞부분으로 시작하면 된다.
    문장 어딘가에 그 읽기가 있는지만 보면 開く あく를 ひらいた로 쓴 문장이 ドア의 あ 때문에 지나간다.
    """
    kana = reading_kana(reading)
    before, after = sentence[:at], sentence[at + len(form):]
    head = [i for i in range(len(kana) + 1) if aligns(before, kana[:i])]
    tail = {j for j in range(len(kana) + 1) if aligns(after, kana[j:])}
    for i in head:
        for j in tail:
            if j < i:
                continue
            middle = kana[i:j]
            word = "".join(middle)
            if (word.startswith(own) if conjugating else word == own) and aligns(form, middle):
                return True
    return False


def clean(answer: dict[str, Any]) -> dict[str, Any]:
    """답 하나의 글을 다듬는다. 읽기는 띄어 쓰지 않는다."""
    return {
        **answer, "sentence": answer["sentence"].strip(), "reading": "".join(answer["reading"].split()),
        "korean": " ".join(answer["korean"].split()), "form": answer["form"].strip(),
    }


def resolve(row: dict[str, Any], answer: dict[str, Any]) -> tuple[str, str, bool]:
    """답 하나를 입력의 줄에 대어 보고, 다듬은 (읽기, 자리, 확신하지 못했는가)를 돌려준다. 어긋나면 ValueError다."""
    sentence, form = answer["sentence"], answer["form"]
    if not sentence or not answer["korean"]:
        raise ValueError("문장이나 한국어 뜻이 비어 있다")
    # 다른 나라의 글자가 섞여 오는 일이 있다(費用の 자리에 구자라트 글자). 읽기를 대어 보는 것으로는 걸리지 않는다.
    foreign = "".join(char for char in sentence if not is_japanese(char))
    if foreign:
        raise ValueError(f"문장에 일본어가 아닌 글자가 있다: {foreign}")
    # 일본어 문장은 띄어 쓰지 않는다. 낱말을 로마자로 띄어 적은 것이 온다(口元を napkinで拭いた. 29에서 예문 225개 가운데 하나).
    if any(char.isspace() for char in sentence):
        raise ValueError("문장에 띄어 쓴 곳이 있다")
    if not has_hangul(answer["korean"]):
        raise ValueError("한국어 뜻에 한글이 없다")
    # 문장의 낱말을 옮기지 않고 남긴 것이 온다(사람付き合이가). 29에서 75개 가운데 하나.
    if has_kana(answer["korean"]):
        raise ValueError("한국어 뜻에 가나가 있다")
    surfaces = surfaces_of(row["surface"])
    conjugating = conjugates(row["surface"], row["pos"])
    if conjugating:
        if not form or form not in sentence:
            raise ValueError(f"form({form})이 문장에 없다")
        # 앞부분 뒤는 활용 어미뿐이어야 한다. 行く에 行動을 댄 것은 그 단어가 아니다.
        if not any(
            form.startswith(stem := surface_stem(surface)) and all(is_hiragana(char) for char in form[len(stem):])
            for surface in surfaces
        ):
            raise ValueError(f"form({form})이 {row['surface']}의 활용한 꼴이 아니다")
        # 활용하지 않고 뒤에 말이 붙은 것(雨乞いをした)은 표기만 적는다.
        form = next((surface for surface in surfaces if form.startswith(surface)), form)
    else:
        # 활용하지 않는 말의 자리는 표기 그대로다. 답이 兵士たち, 返事をした처럼 길어도 표기만 적는다.
        form = next((surface for surface in surfaces if surface in sentence), None)
        if form is None:
            raise ValueError(f"문장에 {row['surface']}가 없다")
    reading = align_reading(sentence, answer["reading"])
    # 문장에서 그 단어의 자리(처음 나오는 곳. 화면이 표시하는 곳이다)가 그 단어의 읽기로 읽혀야 한다.
    # 아니면 그 표기를 다른 읽기로 읽은 문장이다.
    own = hiragana(row["reading"])
    if conjugating:
        own = reading_stem(own, row["surface"])
    unsure = answer["unsure"]
    if not read_at(sentence, sentence.index(form), form, reading, own, conjugating):
        # 품사가 적힌 단어는 그 표기와 읽기가 사전에 있다. 다른 읽기의 단어로 쓴 예문이어서 넣지 않는다. (大手 おおで)
        if row["pos"]:
            raise ValueError(f"그 단어의 자리가 그 단어의 읽기({row['reading']})로 읽히지 않는다")
        # 사전에 없는 읽기는 노트의 읽기가 틀린 것일 수 있다(波及 がきゅう). 예문은 넣되 확신하지 못한 것으로 적는다.
        # 다시 시켜 틀린 읽기에 맞춘 예문을 받는 것보다 낫다.
        unsure = True
    return reading, form, unsure


def check(task: Task, output: Any) -> None:
    """답의 모양. ref마다 예문이 하나에서 그 줄의 `count`개까지 있어야 한다.

    모자라게 온 것은 모양이 틀린 것으로 보지 않는다. 받은 만큼 넣고 나머지는 다음 넣기에서 다시 묻는다.
    """
    expect_keys(output, {"examples"}, "출력")
    expect_list(output["examples"], "examples")
    rows = task.input["words"]
    seen: Counter[int] = Counter()
    for index, answer in enumerate(output["examples"], 1):
        where = f"examples의 {index}번째"
        expect_keys(answer, KEYS, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        seen[answer["ref"]] += 1
        expect(
            seen[answer["ref"]] <= asked_for(rows[answer["ref"] - 1]),
            f"{where}: ref {answer['ref']}의 예문이 count보다 많다",
        )
        for key in ("sentence", "reading", "korean", "form"):
            expect(storable(answer[key]), f"{where}: {key}가 글이 아니다")
        expect(isinstance(answer["unsure"], bool), f"{where}: unsure가 참거짓이 아니다")
    expect(len(seen) == len(rows), "examples: 입력의 단어가 모두 있지 않다")


def judge(
    row: dict[str, Any], answers: list[dict[str, Any]], taken: set[str] = frozenset(),
) -> tuple[list[tuple[dict[str, Any], str, str, bool]], list[str]]:
    """한 단어의 답들을 본다. (넣을 것, 넣지 않은 까닭)이다. 넣을 것은 (다듬은 답, 읽기, 자리, 확신하지 못했는가)다.

    문장이 그 단어에 이미 있는 예문(`taken`, 줄의 `existing`)이나 앞의 답과 같으면 넣지 않는다.
    """
    taken = set(taken) | set(row.get("existing", []))
    accepted, reasons = [], []
    for answer in answers:
        answer = clean(answer)
        try:
            if answer["sentence"] in taken:
                raise ValueError("이미 있는 예문과 같은 문장이다")
            reading, form, unsure = resolve(row, answer)
        except ValueError as exc:
            reasons.append(str(exc))
            continue
        taken.add(answer["sentence"])
        accepted.append((answer, reading, form, unsure))
    return accepted, reasons


def by_ref(output: Any) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for answer in (output or {}).get("examples", []):
        grouped[answer["ref"]].append(answer)
    return grouped


def rejected(task: Task) -> list[tuple[int, str]]:
    """끝난 작업에서 달라고 한 만큼 받지 못한 단어의 (단어의 id, 까닭). 넣지 않은 예문마다, 모자라게 온 단어마다 한 줄이다.

    무엇이 어긋나는지 볼 때와 몇 번 물었는지 셀 때(`importer/example.py`의 `times_asked`) 쓴다.
    """
    rows = task.input["words"]
    grouped = by_ref(task.output)
    found = []
    for ref, answers in sorted(grouped.items()):
        word_id, row = task.target["word"][ref - 1], rows[ref - 1]
        _, reasons = judge(row, answers)
        found += [(word_id, reason) for reason in reasons]
        if len(answers) < asked_for(row):
            found.append((word_id, f"예문 {asked_for(row)}개를 달라 했는데 {len(answers)}개가 왔다"))
    return found


def apply(session: Session, task: Task, output: Any) -> None:
    words = target_words(session, task)
    rows = task.input["words"]
    word_ids = [word.id for word in words if word is not None]
    glosses = load_glosses(session, word_ids)
    examples = examples_of(session, word_ids)
    for ref, answers in sorted(by_ref(output).items()):
        word, row = words[ref - 1], rows[ref - 1]
        # 표현에는 에이전트가 예문을 쓰지 않는다. 받아 간 사이에 표현이 된 단어다.
        if word is None or is_expression(word):
            continue
        # 받아 간 사이에 표기, 읽기, 뜻이 달라진 단어에는 옛 값으로 쓴 예문을 넣지 않는다. 다음 넣기에서 다시 올라간다.
        source_hash = row_hash(row)
        if source_hash != word_hash(word.surface, word.reading, glosses.get(word.id, [])):
            continue
        # 노트의 예문, 내가 쓰거나 고친 예문, 지금 값으로 쓴 예문은 그대로 두고 수에 든다. 모자란 만큼만 넣는다.
        current, stale = standing(examples.get(word.id, []), source_hash)
        need = EXAMPLES_PER_WORD - len(current)
        if need <= 0:
            continue
        accepted, reasons = judge(row, answers, {example.sentence for example in current})
        for reason in reasons:
            # 어긋난 예문은 넣지 않는다. 그 자리는 비어 있는 채로 남아 다음 넣기에서 다시 올라간다.
            log.info("예문을 넣지 않았다. 작업 %s, %s %s: %s", task.id, row["surface"], row["reading"], reason)
        used = accepted[:need]
        for answer, reading, form, unsure in used:
            # 낡은 예문(쓴 뒤에 단어의 값이 달라진 것)이 있으면 그것을 바꾼다. 새 예문이 올 때까지는 옛 예문이 보인다.
            # 문장이 같은 낡은 예문이 있으면 그 줄을 바꾼다. 다른 줄을 바꾸면 같은 문장이 둘 남는다.
            same = next((example for example in stale if example.sentence == answer["sentence"]), None)
            if same is not None or stale:
                example = same if same is not None else stale[0]
                stale.remove(example)
            else:
                example = Example(word_id=word.id, written_by="에이전트")
                session.add(example)
            example.sentence, example.reading, example.korean = answer["sentence"], reading, answer["korean"]
            example.form, example.unsure, example.source_hash = form, unsure, source_hash
        # 셋이 찼는데 낡은 예문이 남았으면 지운다. 다 찬 단어는 다시 올라가지 않아 그대로 두면 옛 뜻의 문장이 남는다.
        if len(current) + len(used) >= EXAMPLES_PER_WORD:
            for example in stale:
                session.delete(example)
    # 단어의 `agent_done`은 건드리지 않는다. 예문은 "처리 중"과 따로다.


HANDLERS["example"] = Handler(check, apply, refresh_rows)
