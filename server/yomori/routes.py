"""방식과 형식에서 워크플로로 가는 길. 명세 "v3 워크플로"의 정해진 표다.

판별기(jev)가 하는 일은 노트의 형식을 가리는 것까지다. 형식이 정해지면 어느 에이전트가 맡는지는 이 표가 정한다.
선을 넘지 못해 사람이 형식을 고른 넣기도 같은 표를 따르고, 형식이 섞인 넣기(노트 폴더, 실험실)는 항목마다 따른다.

- B: 한자 카드에만 쓴다. 카드마다 `card_agent` 하나. 지난 실험의 숫자와 이어지게 그대로 둔다.
- C: 한자 카드는 B와 같은 `card_agent`, 어휘 노트와 표현 노트는 단어 묶음마다 `word_agent`.
  어느 쪽이든 뜻이나 음훈이 빈 한자는 한자마다 `kanji_agent`가 먼저 맡는다.
표에 없는 짝(v2와 A의 모든 형식, B의 어휘·표현)은 에이전트가 맡지 않고 v2의 작업으로 간다.
"""

KANJI_AGENT, CARD_AGENT, WORD_AGENT = "kanji_agent", "card_agent", "word_agent"
KANJI_CARD = "kanji_card"

AGENTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("B", KANJI_CARD): (CARD_AGENT,),
    ("C", KANJI_CARD): (KANJI_AGENT, CARD_AGENT),
    ("C", "vocab"): (KANJI_AGENT, WORD_AGENT),
    ("C", "expression"): (KANJI_AGENT, WORD_AGENT),
}
# 에이전트가 쓰기 도구로 결과를 직접 올리는 방식
AGENT_ROUTE_MODES = tuple(dict.fromkeys(mode for mode, _ in AGENTS))


def agents_for(mode: str | None, format: str) -> tuple[str, ...]:
    """그 방식으로 그 형식의 항목을 넣을 때 맡는 에이전트. 없으면 v2의 작업으로 간다."""
    return AGENTS.get((mode or "v2", format), ())


def uses(mode: str | None, agent: str) -> bool:
    """그 방식의 어느 줄이든 그 에이전트를 쓰는가."""
    return any(agent in agents for (name, _), agents in AGENTS.items() if name == (mode or "v2"))


def allowed(mode: str, format: str) -> bool:
    """화면에서 형식 하나로 넣을 때 그 방식을 받는가. B는 한자 카드 전용이라 다른 형식이면 받지 않는다."""
    return mode not in AGENT_ROUTE_MODES or bool(agents_for(mode, format))
