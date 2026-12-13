"""방식과 형식에서 워크플로로 가는 길. 명세 "v3 워크플로"의 "형식 판별"에 있는 정해진 표다.

넣는 사람이 고르는 방식은 셋이다: 단계별 · 도구 없음(`v2`), 단계별 · 사전 찾기(`A`), 에이전트(요청의 `agent`).
에이전트를 고르면 판별기(jev)가 가린 형식으로 워크플로가 정해진다. 판별기가 하는 일은 형식을 가리는 것까지고,
형식에서 워크플로로 가는 길은 이 표다. 선을 넘지 못해 사람이 형식을 고른 넣기도 같은 표를 따른다.

- 한자 카드 → 카드 에이전트(`B`): 카드마다 `card_agent` 하나.
- 어휘·표현 → 단어 에이전트(`C`): 뜻이나 음훈이 빈 한자마다 `kanji_agent`가 먼저, 그다음 단어 묶음마다 `word_agent`.

넣기의 방식(`run.mode`)에는 정해진 워크플로(`B`나 `C`)를 적는다. `agent`는 요청에만 있는 값이다.
B는 카드 전용, C는 단어 노트 전용이다. 다른 형식에 B나 C를 직접 고르면 받지 않는다(직접 고르기는 관리자의 실험용이다).
형식이 섞인 넣기(노트 폴더, 실험실)에서 표에 없는 항목은 에이전트가 맡지 않고 v2의 작업으로 간다.
"""

KANJI_AGENT, CARD_AGENT, WORD_AGENT = "kanji_agent", "card_agent", "word_agent"
KANJI_CARD = "kanji_card"
# 요청에서 "에이전트"를 뜻하는 값. 형식이 정해지면 그 형식의 워크플로로 바뀐다
AGENT = "agent"

# 형식 → 워크플로(넣기의 방식에 적는 값)
WORKFLOWS: dict[str, str] = {KANJI_CARD: "B", "vocab": "C", "expression": "C"}
# (워크플로, 형식) → 맡는 에이전트
AGENTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("B", KANJI_CARD): (CARD_AGENT,),
    ("C", "vocab"): (KANJI_AGENT, WORD_AGENT),
    ("C", "expression"): (KANJI_AGENT, WORD_AGENT),
}
# 에이전트가 쓰기 도구로 결과를 직접 올리는 방식
AGENT_ROUTE_MODES = tuple(dict.fromkeys(mode for mode, _ in AGENTS))


def resolve(mode: str, format: str) -> str:
    """요청의 방식을 넣기에 적을 방식으로. `agent`는 그 형식의 워크플로가 되고, 나머지는 그대로다."""
    return WORKFLOWS[format] if mode == AGENT else mode


def agents_for(mode: str | None, format: str) -> tuple[str, ...]:
    """그 방식으로 그 형식의 항목을 넣을 때 맡는 에이전트. 없으면 v2의 작업으로 간다."""
    return AGENTS.get((mode or "v2", format), ())


def allowed(mode: str, format: str) -> bool:
    """형식 하나로 넣을 때 그 방식을 받는가. B는 한자 카드에만, C는 어휘와 표현에만 받는다."""
    return mode not in AGENT_ROUTE_MODES or bool(agents_for(mode, format))
