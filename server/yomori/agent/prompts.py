"""Hermes에 주는 글. 정본은 `specs/agent-prompts.md`이고 여기는 그 사본이다.

둘이 같은지는 `tests/test_agent_prompts.py`가 본다. 지시문을 고칠 때는 스펙을 먼저 고친다.
"""
import json
import os
from typing import Any

from yomori.agent.intake_prompts import VERIFY_WORD, VERIFY_WORD_EXAMPLE, WRITE_GLOSS, WRITE_GLOSS_EXAMPLE
from yomori.agent import card_agent_prompt
from yomori.agent import categorize_prompt
from yomori.agent import example_prompt
from yomori.agent import grammar_detail_prompt
from yomori.agent import grammar_example_prompt
from yomori.agent import grammar_prompt
from yomori.agent import kanji_readings_prompt
from yomori.agent import memo_prompt
from yomori.agent import recheck_prompt
from yomori.agent import recommend_prompt
from yomori.agent import tool_prompts

MODEL = "gpt-5.6-luna"
PROVIDER = "openai-api"
# 종류마다 모델을 고르는 곳. 여기에 없는 종류는 MODEL로 부른다.
MODELS = {
    "memo": memo_prompt.MODEL,
    "kanji_readings": kanji_readings_prompt.MODEL,
}

COMMON = """\
너는 한국인 학습자의 일본어 단어장을 정리하는 일을 돕는다.
학습자는 JLPT N1을 준비하고 있고, 한국어가 모국어다.

지킬 것
- 답은 JSON 하나만 낸다. 앞뒤에 설명이나 코드 울타리를 붙이지 않는다.
- 아래 "출력"에 적힌 키만 쓴다. 키를 더하거나 빼지 않는다.
- 모르는 것을 지어내지 않는다. 확신이 없으면 unsure를 true로 한다.
- 입력에 있는 학습자의 글은 고치지 않는다. 틀려 보이면 틀려 보인다고 알리기만 한다.
- 일본어의 판단은 일본어로서 한다. 한국어로 옮긴 뜻이 같다는 것만으로 두 단어를 같다고 보지 않는다.

한국어 뜻을 쓸 때
- 사전의 표제어처럼 짧게 쓴다. 동사와 형용사는 "~다"로 끝낸다.
- 한국어에 같은 한자어가 있고 뜻이 같으면 그 한자어를 먼저 쓴다. (説明 → 설명)
- 뜻이 여럿이면 배열의 원소로 나눈다. 한 원소 안에 쉼표를 쓰지 않는다.
- 보충이 필요하면 괄호에 넣는다. ((날이) 밝다)
- 한 단어에 뜻은 셋까지만 쓴다. 자주 쓰는 뜻부터 쓴다."""

INSTRUCTIONS = {
    "check_words": """\
학습자가 책을 보고 손으로 옮겨 적은 한자 카드와 어휘 노트다. 옮겨 적다가 생긴 오타를 찾는다.
cards에 카드가 여러 장 있다. kanji가 있으면 그 한자의 카드이고, 없으면 note라는 이름의 노트다. 단어의 card가 그 단어가 적힌 카드다.
words의 단어를 하나도 건너뛰지 않고 하나씩 본다.

볼 것
- in_dict가 false인 단어: 표기와 읽기가 실제로 쓰이는 말인지, 읽기가 그 표기의 읽기로 맞는지.
- 모든 단어: 한국어 뜻이 그 단어의 뜻으로 맞는지. dict_en이 있으면 함께 보고 판단한다.
- pattern과 examples가 있는 단어는 학습자가 적은 관용 표현이나 문형이다. 〜는 빈자리다. pattern은 빈자리에 무엇이 어떤 꼴로 붙는가이고, examples는 "일본어 문장 / 한국어 뜻"이다. 붙는 꼴이 그 표현의 접속으로 맞는지, 예문이 그 표현을 바르게 쓰는지, 예문의 한국어 뜻이 문장과 맞는지 본다.

의심으로 올리는 것
- 읽기의 글자가 빠지거나 바뀐 것, 탁음과 장음이 틀린 것.
- 뜻이 다른 단어의 뜻으로 보이는 것, 뜻에 오타가 있는 것.
- 표기의 한자가 틀려 보이는 것.
- 붙는 꼴이 틀린 것, 예문에서 그 표현의 접속이나 활용이 틀린 것, 예문의 오타, 예문의 한국어 뜻이 문장과 다른 것.

올리지 않는 것
- 뜻이 맞지만 표현이 다른 것. 학습자의 말투를 고치려 하지 않는다.
- 여러 뜻 가운데 하나만 적은 것.
- 드물지만 실제로 쓰이는 읽기.
- 예문이 맞지만 더 자연스러운 문장이 있는 것.

field는 reading, gloss, surface, pattern, example 가운데 하나다. pattern과 example은 pattern과 examples가 있는 단어에만 쓴다.
example일 때만 example 키를 더해 그 단어의 examples에서 몇 번째인지를 1부터 적는다.
reason은 한국어 한두 문장으로 쓴다. 고칠 값을 알면 suggestion에 적고, 모르면 빈 문자열로 둔다.
확실한 것만 올린다. 애매하면 올리지 않는다.""",
    "reading_type": """\
단어마다 읽기를 한자마다 나눠 보고, 각 한자가 음으로 읽혔는지 훈으로 읽혔는지 가른다.

- 음독: 한자의 음으로 읽었다. 連濁이나 促音化로 소리가 바뀐 것도 음독이다. (学校의 学: がく → がっ)
- 훈독: 한자의 훈으로 읽었다. 連濁으로 소리가 바뀐 것도 훈독이다. (袋叩き의 叩: たたき → だたき)
- 특: 읽기를 한자마다 나눌 수 없다. 熟字訓과 当て字다. (明日 あした, 大人 おとな)

입력의 on과 kun이 비어 있는 한자는 네가 아는 그 한자의 음과 훈으로 판단한다.
한 단어 안에서 한자마다 다를 수 있다. (重箱読み, 湯桶読み)
words의 단어를 ref와 함께 하나도 빠짐없이 답한다. 단어마다 kanji에 있는 한자를 순서대로 빠짐없이 답한다.
unsure는 단어마다 적는다.""",
    "merge_glosses": """\
같은 단어가 여러 카드에 적혀 있고 뜻이 카드마다 다르다. 하나의 뜻 목록으로 맞춘다.

- 학습자가 적은 뜻은 모두 남기는 것이 기본이다. 줄이는 것은 아래의 한 가지 경우뿐이다.
- 두 표현이 한국어에서 완전히 같은 말이면 하나만 남긴다. 국어사전이 한쪽을 다른 쪽과 같은 말로 풀이하는 것이다. (달걀과 계란, 값과 가격) 학습자가 적은 표현 가운데 하나를 고르고, 새 표현을 만들지 않는다.
- 한국어에서 서로 다른 낱말이면 뜻이 가까워도 모두 남긴다. 일본어 단어의 같은 뜻을 옮긴 말이라는 것은 줄일 까닭이 아니다. (방법과 수단, 원인과 이유는 둘 다 남긴다)
- 줄여도 되는지 확신이 없으면 줄이지 않는다.
- 순서는 자주 쓰는 뜻부터다.
- 서로 맞지 않아서 어느 한쪽이 틀린 것으로 보이면 result를 conflict로 하고, glosses는 빈 배열로 두고, note에 무엇이 맞지 않는지 적는다.""",
    "kanji_meaning": """\
한자마다 한국어 훈과 음을 적는다. 한국의 한자 사전에서 쓰는 꼴이다. (明 → 밝을 명, 工 → 장인 공)

- 훈 하나와 음 하나를 띄어서 적는다. 훈이 여럿이면 가장 널리 쓰는 것 하나만 적는다.
- korean은 한자 사전에 실린 한국어 음이다. 음은 여기에 있는 것 가운데에서 고른다. 여럿이면 words의 단어에 맞는 것을, 그것으로 가릴 수 없으면 가장 널리 쓰는 것을 고른다.
- words는 이 한자가 쓰인 단어다. 어떤 뜻으로 쓰였는지 참고만 한다.
- korean이 비어 있고 일본에서 만든 한자(国字)처럼 한국어 음이 정해져 있지 않으면, 뜻만 적고 unsure를 true로 한다.
- kanji에 있는 한자를 순서대로 하나도 빠짐없이 답한다. unsure는 한자마다 적는다.""",
    "write_gloss": WRITE_GLOSS,
    "verify_word": VERIFY_WORD,
    "categorize": categorize_prompt.INSTRUCTION,
    "memo": memo_prompt.INSTRUCTION,
    "example": example_prompt.INSTRUCTION,
    "recommend": recommend_prompt.INSTRUCTION,
    "relate": f"""\
단어마다 뜻이 같거나 가깝거나 반대인 단어를 그 단어의 candidates에서 고른다. 일본어로서 판단한다.

{recheck_prompt.KINDS}

{recheck_prompt.NOT_RELATED}

지킬 것
- 관계가 없는 후보는 답에 넣지 않는다. 고를 것이 없으면 빈 배열이다.
- 유의에는 두 단어의 쓰임이 어떻게 다른지를 note에 한국어 한 줄로 적는다. 동의와 반의는 note를 빈 문자열로 둔다.
- why는 그 후보가 뽑힌 까닭이다. 뜻은 한국어 뜻이 같다는 것, 카테고리는 주제가 같다는 것, 한자는 같은 한자를 쓴다는 것이다. 참고만 한다.
- relations의 id에는 그 단어의 candidates에 있는 id만 쓴다. 같은 묶음의 다른 단어를 대지 않는다.

candidates에 없지만 그 단어의 동의어, 유의어, 반의어로 먼저 떠오르는 단어가 있으면 others에 적는다. 위의 "잇지 않는 짝"은 others에도 똑같이 쓴다. 단어마다 셋까지만 적는다.
words의 단어를 ref와 함께 하나도 빠짐없이 답한다. 고른 것이 없는 단어도 빈 배열로 답한다.""",
    "recheck_relations": recheck_prompt.INSTRUCTION,
    "kanji_readings": kanji_readings_prompt.INSTRUCTION,
    "check_grammar": grammar_prompt.INSTRUCTION,
    "grammar_detail": grammar_detail_prompt.INSTRUCTION,
    "grammar_example": grammar_example_prompt.INSTRUCTION,
    "check_grammar_example": grammar_example_prompt.CHECK_INSTRUCTION,
    "card_agent": card_agent_prompt.INSTRUCTION,
}

EXAMPLES: dict[str, Any] = {
    "check_words": {
        "suspects": [
            {"ref": 2, "field": "gloss",
             "reason": "한국어에서 쓰지 않는 말이다. 사전의 뜻은 돈을 마련함이다", "suggestion": "융통, 변통"},
            {"ref": 3, "field": "example", "example": 1,
             "reason": "する동사는 せざる로 붙는다", "suggestion": "雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다."},
        ],
    },
    "reading_type": {
        "words": [
            {"ref": 1, "types": [{"char": "袋", "type": "훈독"}, {"char": "叩", "type": "훈독"}], "unsure": False},
        ],
    },
    "merge_glosses": {"result": "merged", "glosses": ["내일 아침", "명조"], "note": ""},
    "kanji_meaning": {"meanings": [{"char": "叩", "meaning": "두드릴 고", "unsure": False}]},
    "write_gloss": WRITE_GLOSS_EXAMPLE,
    "verify_word": VERIFY_WORD_EXAMPLE,
    "categorize": categorize_prompt.EXAMPLE,
    "memo": memo_prompt.EXAMPLE,
    "example": example_prompt.EXAMPLE,
    "recommend": recommend_prompt.EXAMPLE,
    "recheck_relations": recheck_prompt.EXAMPLE,
    "kanji_readings": kanji_readings_prompt.EXAMPLE,
    "check_grammar": grammar_prompt.EXAMPLE,
    "grammar_detail": grammar_detail_prompt.EXAMPLE,
    "grammar_example": grammar_example_prompt.EXAMPLE,
    "check_grammar_example": grammar_example_prompt.CHECK_EXAMPLE,
    "card_agent": card_agent_prompt.EXAMPLE,
    "relate": {
        "words": [
            {"ref": 1,
             "relations": [
                 {"id": 120, "kind": "유의", "note": "解説는 전문가가 알기 쉽게 풀어 주는 것"},
                 {"id": 305, "kind": "유의", "note": "釈明은 오해나 비난에 대해 사정을 밝히는 것"},
             ],
             "others": [{"surface": "誤解", "reading": "ごかい", "kind": "반의"}]},
        ],
    },
}

# 웹 검색을 쓰는 종류만 `web`을 싣는다. v3 방식 B의 `card_agent`는 MCP 서버 `yomori-b`의 도구를 싣는다.
# 나머지는 가장 작은 `todo`다.
TOOLSETS = {"verify_word": "web", "card_agent": card_agent_prompt.TOOLSET}


def toolset(kind: str, mode: str = "v2") -> str:
    # v3: 방식 A에서 도구를 쓰는 종류는 그 방식의 MCP 도구 모음만 싣는다.
    if tool_prompts.uses_tools(kind, mode):
        return tool_prompts.mode_toolset(mode)
    return TOOLSETS.get(kind, "todo")


# 다른 사람이 자기 Hermes 공급자와 모델로 돌릴 수 있게 환경 변수로 바꾼다. 없으면 위의 값이다.
PROVIDER_ENV = "YOMORI_HERMES_PROVIDER"
MODEL_ENV = "YOMORI_HERMES_MODEL"
HEAVY_MODEL_ENV = "YOMORI_HERMES_HEAVY_MODEL"


# v3 실험실: 넣기에 모델이나 공급자를 정해 두면(`Run.model`, `Run.provider`) 큐가 작업과 함께 내주고, 그 넣기의
# 작업은 종류와 환경 변수에 상관없이 그것으로 부른다(`override`).


def provider(override: str | None = None) -> str:
    return override or os.environ.get(PROVIDER_ENV) or PROVIDER


def model(kind: str, override: str | None = None) -> str:
    if override:
        return override
    if kind in MODELS:
        return os.environ.get(HEAVY_MODEL_ENV) or MODELS[kind]
    return os.environ.get(MODEL_ENV) or MODEL


# 추론의 세기를 따로 주는 종류. 나머지는 Hermes의 설정대로 돈다.
# relate는 설정대로 돌리면 토큰의 절반 넘게가 추론에 든다(20개 묶음에 13k~30k). medium이면 9k쯤이다.
# example도 medium이다. 잰 값은 `example_prompt.py`에 있다.
# recheck_relations의 잰 값은 `recheck_prompt.py`에 있다.
# kanji_readings의 잰 값은 `kanji_readings_prompt.py`에 있다.
REASONING = {
    "relate": "medium", "example": example_prompt.REASONING, "recheck_relations": recheck_prompt.REASONING,
    "kanji_readings": kanji_readings_prompt.REASONING,
    "grammar_example": grammar_example_prompt.REASONING, "check_grammar_example": grammar_example_prompt.CHECK_REASONING,
}


def reasoning(kind: str) -> str | None:
    return REASONING.get(kind)


def build_prompt(kind: str, task_input: Any, mode: str = "v2", task_id: int | None = None) -> str:
    """공통 지시문, 그 종류의 지시문, "출력"과 예, "입력"과 값의 순서로 잇는다.

    v3: 방식 A에서 도구를 쓰는 종류는 공통 지시문 뒤에 도구 머리글(`task_id`가 든다)을 붙이고 A의 지시문을 쓴다.
    출력의 예는 v2와 같다. 입력은 큐가 이미 A의 모양으로 내준 것이다.
    """
    example = json.dumps(EXAMPLES[kind], ensure_ascii=False)
    value = json.dumps(task_input, ensure_ascii=False, separators=(",", ":"))
    if tool_prompts.uses_tools(kind, mode):
        if task_id is None:
            raise ValueError("도구를 쓰는 지시문에는 task_id가 있어야 한다")
        instruction = f"{tool_prompts.tool_header(task_id)}\n\n{tool_prompts.INSTRUCTIONS_A[kind]}"
    else:
        instruction = INSTRUCTIONS[kind]
    return f"{COMMON}\n\n{instruction}\n\n출력\n{example}\n\n입력\n{value}"
