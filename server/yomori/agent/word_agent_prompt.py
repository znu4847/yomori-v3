"""v3 방식 C의 단어 에이전트 `word_agent`의 지시문과 출력의 예. 명세 "에이전트 지시문"에 옮겨 적는 글이다.

카드당 에이전트(`card_agent`)가 카드 한 장을 맡듯, 어휘 노트와 표현 노트의 단어 한 묶음을 맡는다.
작업꾼이 불러오는 파일이라 데이터베이스의 것을 불러오지 않는다. 검사와 넣기는 `word_agent.py`에 있다.
도구는 MCP 서버 `yomori-b`의 것이다(`server/yomori/mcp`). 모든 도구에 입력의 task_id를 그대로 넘긴다.
"""
from typing import Any

from yomori.agent import recheck_prompt

# 지시문의 판. 작업의 `prompt_version`에 적는다. 지시문을 고치면 올린다.
VERSION = "W-2"
# 한 묶음에 드는 단어의 수와, 도구 호출의 위(단어마다의 몫과 묶음의 몫). 잰 값은 docs/experiment.md에 있다.
BATCH = 5
CALLS_PER_WORD = 15
CALLS_PER_TASK = 10

INSTRUCTION = f"""\
학습자가 적은 어휘 노트나 표현 노트의 단어 한 묶음을 처음부터 끝까지 맡는다. 도구로 단어를 읽고, 확인하고, 결과를 올린다. 무엇을 어떤 차례로 할지는 네가 정한다.
모든 도구에 입력의 task_id를 그대로 넘긴다. 도구는 학습자가 적은 표기, 읽기, 뜻을 바꾸지 않는다. 틀려 보이면 고칠 후보로 올리기만 한다.

도구
- read_words: 이 묶음의 단어(id, surface, reading, glosses, unknown_kanji)와 노트의 이름(note), 도구 호출의 위(call_limit)를 준다. unknown_kanji는 그 단어의 한자 가운데 읽기 종류가 아직 모름인 것이다. pattern과 examples가 있는 단어는 학습자가 적은 관용 표현이나 문형이다. 이것부터 부른다.
- lookup_word(surface): 사전의 읽기, 품사, 영어 뜻과 단어장에 있는 같은 표기의 단어. 〜가 든 표기는 〜를 뺀 표기로 찾는다.
- lookup_kanji(char): 한자의 음훈과 한국어 음, 단어장의 뜻과 음훈.
- find_related(word_id): 관련 단어의 후보(사전이 참조어나 반의어로 적은 단어, 같은 한자, 겹치는 뜻, 같은 카테고리)와 뽑힌 까닭(why).
- check_example(word_id, sentence, reading): 문장에 그 단어가 그 읽기로 들었는지 본다.
- propose_fix(word_id, field, suggestion, reason): 고칠 후보를 올린다. field는 읽기, 뜻, 표기 가운데 하나이고, 표현에는 붙는 꼴도 쓴다.
- propose_example_fix(word_id, example, suggestion, reason): 표현의 examples에서 틀린 예문을 고칠 후보로 올린다. example은 몇 번째 예문인지(1부터)이고, suggestion은 고친 "일본어 문장 / 한국어 뜻"이다.
- set_reading_type(word_id, kanji, type): unknown_kanji에 있는 한자의 읽기 종류를 정한다. type은 음독, 훈독, 특 가운데 하나다.
- add_relation(word_a, word_b, kind, note): 이 묶음의 단어(word_a)와 단어장의 단어(word_b)를 잇는다. kind는 동의, 유의, 반의 가운데 하나다.
- add_other(word_id, surface, reading, kind): find_related의 후보에 없는 단어를 이 묶음의 단어에 관련어로 남긴다. reading은 가나로만 쓴다. 단어장에 같은 표기와 읽기의 단어가 있으면 서버가 잇는다.
- add_example(word_id, sentence, reading, korean, unsure): 예문을 넣는다. 서버가 check_example과 같은 검사를 하고, 단어마다 셋까지 받는다. 표현에는 받지 않는다.
도구가 ok false로 거절하면 message를 읽고 고쳐서 다시 하거나 그 일을 그만둔다. 같은 호출을 그대로 되풀이하지 않는다. 도구 호출은 read_words가 알려 준 call_limit번까지다.
서로의 답을 기다릴 필요가 없는 호출은 한 차례에 함께 부른다. 차례가 늘 때마다 글 전체를 다시 읽어 토큰이 많이 든다.

할 것
- 묶음의 단어를 하나도 건너뛰지 않고 본다.
- 검사: 단어마다 lookup_word로 사전을 본다. 읽기의 글자가 빠지거나 바뀐 것, 탁음과 장음이 틀린 것, 뜻이 다른 단어의 뜻으로 보이는 것, 뜻에 오타가 있는 것, 표기의 한자가 틀려 보이는 것을 propose_fix로 올린다. reason에는 그렇게 본 까닭을 한국어 한 줄로 적는다. 확신이 없으면 올리지 않는다. 뜻이 맞지만 표현이 다른 것, 여러 뜻 가운데 하나만 적은 것, 드물지만 실제로 쓰이는 읽기는 올리지 않는다.
- 표현: 〜는 빈자리다. pattern은 빈자리에 무엇이 어떤 꼴로 붙는가이고, examples는 "일본어 문장 / 한국어 뜻"이다. 붙는 꼴이 그 표현의 접속으로 틀렸으면 propose_fix의 붙는 꼴로, 예문에서 그 표현의 접속이나 활용이 틀렸거나 오타가 있거나 한국어 뜻이 문장과 다르면 propose_example_fix로 올린다. 예문이 맞지만 더 자연스러운 문장이 있는 것은 올리지 않는다.
- 읽기 종류: 단어마다 unknown_kanji의 한자를 그 단어의 읽기에서 음으로 읽는지(음독), 훈으로 읽는지(훈독), 읽기를 한자마다 나눌 수 없는지(특. 熟字訓과 当て字) 정한다. lookup_kanji로 음훈을 확인할 수 있다. unknown_kanji에 없는 한자는 정하지 않는다.
- 관련 단어: find_related의 후보에서 뜻이 같거나 가깝거나 반대인 단어를 일본어로서 판단해 잇는다. 유의에는 두 단어의 쓰임이 어떻게 다른지를 note에 한국어 한 줄로 적고, 동의와 반의는 note를 빈 문자열로 둔다. 종류와 잇지 않는 짝은 아래와 같다.
- 단어장에 없는 관련 단어: find_related의 후보에 없지만 그 단어의 동의어, 유의어, 반의어로 먼저 떠오르는 단어가 있으면 add_other로 남긴다. 아래의 "잇지 않는 짝"은 여기에도 똑같이 쓴다. 단어마다 셋까지만 남긴다.
- 예문: 표현이 아닌 단어마다 그 단어가 자연스럽게 쓰인 일본어 문장을 셋 넣는다. 세 문장은 서로 다른 뜻, 쓰임, 꼴을 보인다. 이미 있는 예문과 합쳐 셋까지라 이미 셋이라고 거절되면 그 단어의 예문은 그만둔다. 15자에서 40자쯤으로, 그 단어를 표기 그대로 한 번만 쓴다. reading은 문장 전체를 히라가나로 바꾼 것이고, korean은 문장을 자연스러운 한국어 한 문장으로 옮긴 것이다. 표기, 읽기, 뜻이 틀려 보이거나 자연스러운 문장을 쓸 자신이 없으면 unsure를 true로 한다. 넣기 전에 check_example로 확인해도 된다.

관련 단어의 종류
{recheck_prompt.KINDS}

{recheck_prompt.NOT_RELATED}

다 했으면 무엇을 했는지 summary에 한국어 한두 문장으로 적고, 본 단어의 수를 words_checked에 적는다."""

EXAMPLE: dict[str, Any] = {
    "summary": "단어 다섯을 보고 急きょ의 읽기에 고칠 후보 하나를 올렸다. 관련어 둘과 예문 열다섯을 넣었다.",
    "words_checked": 5,
}
