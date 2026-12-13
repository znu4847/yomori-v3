"""v3: 방식 A(작업별 도구)의 지시문. 정본은 명세 "에이전트 지시문"의 "방식 A" 절이고 여기는 그 사본이다.

A는 v2의 작업 큐를 그대로 두고 `check_words`, `relate`, `example`에서만 Hermes가 MCP 도구를 부른다.
글은 공통 지시문 → 도구 머리글(`task_id`가 든다) → 종류의 A 지시문 → 출력의 예(v2와 같다) → A의 입력이다(`prompts.build_prompt`).
출력의 모양과 서버의 넣는 코드는 v2와 같다. 입력은 큐가 내줄 때 바꾼다(`importer/tasks.py`의 `mode_a_input`).
"""
from yomori.agent import card_agent_prompt, example_prompt, kanji_agent_prompt, recheck_prompt, word_agent_prompt

# 도구를 쓰는 호출은 이 Hermes 프로필로 부른다. MCP 서버는 이 프로필에만 등록되어 있다.
PROFILE = "yomori"
# 방식마다의 MCP 서버. Hermes는 서버 `yomori-a`의 도구를 도구 모음 `mcp-yomori-a`로 싣는다.
# C의 에이전트는 B의 도구 모음을 쓴다.
MCP_SERVERS = {"A": "yomori-a", "B": "yomori-b", "C": "yomori-b"}
PROMPT_VERSIONS = {"v2": "v2", "A": "A-2"}
# 방식 B와 C의 에이전트. 쓰기 도구로 결과를 직접 올리는 종류이고, 종류마다 지시문의 판이 따로 있다.
AGENT_VERSIONS = {
    "card_agent": card_agent_prompt.VERSION, "kanji_agent": kanji_agent_prompt.VERSION,
    "word_agent": word_agent_prompt.VERSION,
}

TOOL_HEADER = """\
이 작업은 도구를 쓸 수 있다. 이 작업의 task_id는 {task_id}이다. 도구를 부를 때마다 task_id에 이 수를 넣는다.

도구를 쓸 때
- 도구는 값을 찾아 보여 주거나 검사할 뿐 단어장을 바꾸지 않는다. 결과는 마지막에 JSON 하나로만 낸다.
- 아래 지시문에 적힌 도구만 쓴다. 같은 인자로 두 번 부르지 않는다.
- 서로의 답을 기다릴 필요가 없는 호출은 한 차례에 함께 부른다. 도구는 이름으로 바로 부르고, 하나씩 차례로 부르지 않는다. 차례가 늘 때마다 글 전체를 다시 읽어 토큰이 많이 든다.
- 도구의 답은 ok, result, message가 든 JSON이다. ok가 false이면 message를 읽고 그 호출은 없던 것으로 친다.
- 서버에 닿지 않는다는 답이 오면 도구 없이 판단한다. 그때는 확실한 것만 답에 넣는다.
- 한 작업에서 도구는 모두 60번까지 부를 수 있다. 넘으면 작업이 실패로 끝난다."""

CHECK_WORDS = """\
학습자가 책을 보고 손으로 옮겨 적은 한자 카드와 어휘 노트다. 옮겨 적다가 생긴 오타를 찾는다.
cards에 카드가 여러 장 있다. kanji가 있으면 그 한자의 카드이고, 없으면 note라는 이름의 노트다. 단어의 card가 그 단어가 적힌 카드다.
words의 단어를 하나도 건너뛰지 않고 하나씩 본다.

도구
- lookup_word(task_id, surface): 사전에서 그 표기의 항목(읽기, 품사, 영어 뜻)을 찾는다. words의 단어마다 한 번 부른다. 〜가 든 표기는 〜를 뺀 표기로 찾는다. dictionary가 빈 목록이면 사전에 없는 단어다.
- lookup_kanji(task_id, char): 한자의 음과 훈을 찾는다. 사전에 없는 단어의 읽기가 그 한자의 읽기로 맞는지 가릴 때만 부른다.

볼 것
- 사전에 없는 단어: 표기와 읽기가 실제로 쓰이는 말인지, 읽기가 그 표기의 읽기로 맞는지.
- 사전에 있는 단어의 읽기는 코드가 이미 사전과 견주었으므로 보지 않는다.
- 모든 단어: 한국어 뜻이 그 단어의 뜻으로 맞는지. 사전의 항목 가운데 읽기가 같은 것의 영어 뜻을 함께 보고 판단한다.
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
확실한 것만 올린다. 애매하면 올리지 않는다."""

RELATE = f"""\
단어마다 뜻이 같거나 가깝거나 반대인 단어를 그 단어의 candidates에서 고른다. 일본어로서 판단한다.
candidates의 후보에는 뜻이 없다. 후보의 뜻은 도구로 찾는다.

도구
- find_related(task_id, word_id): 그 단어의 후보를 단어장의 뜻(glosses)과 함께 돌려준다. words의 단어마다 그 단어의 id로 한 번 부른다.
- lookup_word(task_id, surface): 사전의 읽기, 품사, 영어 뜻과 단어장의 뜻을 찾는다. 후보의 뜻을 find_related로 얻지 못했거나 그것만으로 관계를 가리기 어려울 때만 부른다. 작업 전체에서 20번까지만 부른다.

{recheck_prompt.KINDS}

{recheck_prompt.NOT_RELATED}

지킬 것
- 관계가 없는 후보는 답에 넣지 않는다. 고를 것이 없으면 빈 배열이다.
- 유의에는 두 단어의 쓰임이 어떻게 다른지를 note에 한국어 한 줄로 적는다. 동의와 반의는 note를 빈 문자열로 둔다.
- why는 그 후보가 뽑힌 까닭이다. 사전은 사전(JMdict)이 참조어나 반의어로 적은 단어라는 것, 뜻은 한국어 뜻이 같다는 것, 카테고리는 주제가 같다는 것, 한자는 같은 한자를 쓴다는 것이다. 참고만 한다.
- relations의 id에는 그 단어의 candidates에 있는 id만 쓴다. find_related가 돌려준 단어라도 candidates에 없으면 쓰지 않는다. 같은 묶음의 다른 단어를 대지 않는다.

candidates에 없지만 그 단어의 동의어, 유의어, 반의어로 먼저 떠오르는 단어가 있으면 others에 적는다. 위의 "잇지 않는 짝"은 others에도 똑같이 쓴다. 단어마다 셋까지만 적는다.
words의 단어를 ref와 함께 하나도 빠짐없이 답한다. 고른 것이 없는 단어도 빈 배열로 답한다."""

EXAMPLE_TOOLS = """\
도구
- check_example(task_id, word_id, sentence, reading): 쓴 예문이 서버의 검사를 지나는지 본다. word_id는 words의 그 단어의 id다. 답의 passes가 false이면 reasons를 읽고 그 예문을 고쳐 쓴 뒤 한 번 더 부른다. 두 번 다 지나지 못한 예문은 답에 넣지 않는다.
- 예문을 모두 쓴 뒤 check_example을 한 차례에 모두 함께 부른다. 고쳐 쓴 예문의 검사도 한 차례에 함께 부른다.
- 답에 넣는 예문은 모두 check_example을 지난 것이다. 검사는 단어가 문장에 들었는지, 읽기가 문장과 맞는지 같은 모양만 본다. 문장이 자연스러운지는 네가 본다."""

# v2의 예문 지시문의 끝 줄("words의 단어마다 ...") 앞에 도구 단락을 넣는다. 나머지는 v2 글 그대로다.
_example_body, _example_last = example_prompt.INSTRUCTION.rsplit("\n\n", 1)
EXAMPLE = f"{_example_body}\n\n{EXAMPLE_TOOLS}\n\n{_example_last}"

INSTRUCTIONS_A = {"check_words": CHECK_WORDS, "relate": RELATE, "example": EXAMPLE}


def uses_tools(kind: str, mode: str) -> bool:
    """이 방식에서 이 종류가 도구를 쓰는 지시문으로 도는가. 그 밖은 v2 그대로 돈다."""
    return mode == "A" and kind in INSTRUCTIONS_A


def tool_header(task_id: int) -> str:
    return TOOL_HEADER.replace("{task_id}", str(task_id))


def mode_toolset(mode: str) -> str:
    return f"mcp-{MCP_SERVERS[mode]}"


def prompt_version(kind: str, mode: str) -> str:
    """작업에 적는 지시문의 판. B와 C의 에이전트(`card_agent`, `kanji_agent`, `word_agent`)는 그 지시문의 판이고,
    도구를 쓰지 않는 종류는 방식이 무엇이든 v2의 글로 돈다."""
    if kind in AGENT_VERSIONS:
        return AGENT_VERSIONS[kind]
    return PROMPT_VERSIONS[mode] if uses_tools(kind, mode) else "v2"
