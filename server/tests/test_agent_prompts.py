import json
import re
from pathlib import Path

from yomori.agent.prompts import COMMON, EXAMPLES, INSTRUCTIONS

SPEC = Path(__file__).resolve().parents[2] / "specs" / "agent-prompts.md"


def blocks(section, language):
    return re.findall(rf"^```{language}\n(.*?)\n```$", section, re.M | re.S)


def split_sections(text):
    # 코드 울타리 안의 `## `는 절의 제목이 아니다. memo의 지시문에 정리본의 형식이 들어 있다.
    sections, title, fenced = {}, None, False
    for line in text.split("\n"):
        fenced ^= line.startswith("```")
        if not fenced and line.startswith("## "):
            title = line[3:]
            sections[title] = []
        elif title is not None:
            sections[title].append(line)
    return {title: "\n".join(lines) for title, lines in sections.items()}


def test_prompts_match_the_spec():
    # 정본은 스펙이다. 코드의 지시문과 출력의 예가 스펙과 글자까지 같아야 한다.
    sections = split_sections(SPEC.read_text(encoding="utf-8"))
    assert blocks(sections["공통 지시문"], "text") == [COMMON]
    by_kind = {match[1]: body for title, body in sections.items() if (match := re.search(r"`([^`]+)`$", title))}
    assert set(INSTRUCTIONS) == set(EXAMPLES) <= set(by_kind)
    for kind, instruction in INSTRUCTIONS.items():
        assert blocks(by_kind[kind], "text") == [instruction], kind
        # 둘째 JSON이 "출력"의 예다.
        assert json.loads(blocks(by_kind[kind], "json")[1]) == EXAMPLES[kind], kind
