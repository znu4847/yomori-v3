"""v3: MCP stdio 서버. `YOMORI_SERVER=http://127.0.0.1:8732 python -m yomori.mcp`

Hermes 프로필 `yomori`에 등록해 쓴다(`hermes -p yomori mcp add ...`). 도구 이름과 인자는 `/api/tools/*`와 같다.
"""
import json
from typing import Any

from mcp.server import MCPServer

from yomori.mcp import call_tool

INSTRUCTIONS = (
    "yomori 단어장의 도구. 모든 도구는 지시문에 적힌 task_id를 받는다. "
    "답은 {ok, result, message}의 JSON이고, ok가 false이면 message에 이유가 있다."
)


def answer(name: str, arguments: dict[str, Any]) -> str:
    return json.dumps(call_tool(name, arguments), ensure_ascii=False)


def build_server() -> MCPServer:
    server = MCPServer(name="yomori", instructions=INSTRUCTIONS)

    @server.tool()
    def lookup_word(task_id: int, surface: str) -> str:
        """사전(JMdict)에서 표기로 찾는다. 읽기, 품사, 영어 뜻과, 단어장에 같은 표기의 단어가 있으면 그 id, 읽기, 한국어 뜻."""
        return answer("lookup_word", {"task_id": task_id, "surface": surface})

    @server.tool()
    def lookup_kanji(task_id: int, char: str) -> str:
        """한자 한 글자의 음과 훈(KANJIDIC2), 한국어 음, 단어장의 카드(뜻과 카드의 음훈. 없으면 null). 한자 에이전트에게는 넣을 수 있는 음훈의 후보(candidates)도 준다."""
        return answer("lookup_kanji", {"task_id": task_id, "char": char})

    @server.tool()
    def kanji_words(task_id: int, char: str) -> str:
        """단어장에서 그 한자가 쓰인 단어: id, 표기, 읽기, 한국어 뜻, 그 단어에서 그 한자의 읽기 종류. 많으면 앞의 서른 개와 전체 수(total)."""
        return answer("kanji_words", {"task_id": task_id, "char": char})

    @server.tool()
    def find_related(task_id: int, word_id: int) -> str:
        """관련 단어(동의어, 유의어, 반의어)의 후보. 사전(JMdict)이 참조어나 반의어로 적은 단어, 뜻, 카테고리, 한자가 겹치는 단어장의 단어와 뽑힌 까닭(why: 사전, 뜻, 카테고리, 한자)."""
        return answer("find_related", {"task_id": task_id, "word_id": word_id})

    @server.tool()
    def check_example(task_id: int, word_id: int, sentence: str, reading: str) -> str:
        """예문을 올리기 전에 검사한다. 문장에 그 단어가 있고, 읽기(가나만)가 문장과 맞고, 그 자리가 그 단어의 읽기로 읽히는가."""
        return answer("check_example", {"task_id": task_id, "word_id": word_id, "sentence": sentence, "reading": reading})

    # 쓰기 도구(B, C). 서버가 그 도구를 쓰는 에이전트의 작업에서만 받는다. 다른 작업에서 부르면 403이다.
    # 단어에 올리는 도구는 카드당 에이전트(card_agent)와 단어 에이전트(word_agent), 한자에 넣는 도구는 한자 에이전트(kanji_agent)다.

    @server.tool()
    def read_card(task_id: int) -> str:
        """이 작업이 맡은 카드 한 장: 한자, 카드의 뜻, 카드에 적힌 단어(id, 표기, 읽기, 한국어 뜻, 그 한자의 읽기 종류, 읽기 종류가 아직 모름인 한자 unknown_kanji). 카드당 에이전트만."""
        return answer("read_card", {"task_id": task_id})

    @server.tool()
    def read_words(task_id: int) -> str:
        """이 작업이 맡은 단어 묶음: 노트의 이름, 도구 호출의 위(call_limit), 단어(id, 표기, 읽기, 한국어 뜻, 읽기 종류가 아직 모름인 한자 unknown_kanji. 표현은 붙는 꼴 pattern과 예문 examples도). 단어 에이전트만."""
        return answer("read_words", {"task_id": task_id})

    @server.tool()
    def propose_example_fix(task_id: int, word_id: int, example: int, suggestion: str | None, reason: str) -> str:
        """표현의 예문 하나에 고칠 후보를 올린다. example은 read_words의 examples에서 몇 번째인지(1부터). suggestion은 고친 "일본어 문장 / 한국어 뜻"(모르면 null). 단어 에이전트만."""
        return answer("propose_example_fix", {
            "task_id": task_id, "word_id": word_id, "example": example, "suggestion": suggestion, "reason": reason,
        })

    @server.tool()
    def set_kanji_meaning(task_id: int, char: str, meaning: str, unsure: bool, reason: str) -> str:
        """이 작업이 맡은 한자의 뜻(한국어 훈과 음. 예: 밝을 명)을 넣는다. 지금 뜻이 비어 있으면 들어가고(action written), 있으면 그대로 두고 고칠 후보로 올린다(proposed). 내가 고친 한자는 그대로다(kept). 한자 에이전트만."""
        return answer("set_kanji_meaning", {
            "task_id": task_id, "char": char, "meaning": meaning, "unsure": unsure, "reason": reason,
        })

    @server.tool()
    def set_kanji_readings(task_id: int, char: str, on: list[str], kun: list[dict[str, str]]) -> str:
        """이 작업이 맡은 한자의 음훈을 넣는다. on은 음(히라가나)의 배열, kun은 {"surface": "叩く", "reading": "たたく"}의 배열. lookup_kanji의 candidates에 있는 것만 받고, 음훈이 이미 있으면 받지 않는다. 고를 것이 없으면 빈 배열 둘. 한자 에이전트만."""
        return answer("set_kanji_readings", {"task_id": task_id, "char": char, "on": on, "kun": kun})

    @server.tool()
    def propose_fix(task_id: int, word_id: int, field: str, suggestion: str | None, reason: str) -> str:
        """이 작업의 단어에 고칠 후보를 올린다. 값은 바뀌지 않고 사람이 확인한다. field는 읽기, 뜻, 표기(표현에는 붙는 꼴도). suggestion은 고친 값(모르면 null). 카드당 에이전트와 단어 에이전트만."""
        return answer("propose_fix", {
            "task_id": task_id, "word_id": word_id, "field": field, "suggestion": suggestion, "reason": reason,
        })

    @server.tool()
    def set_reading_type(task_id: int, word_id: int, kanji: str, type: str) -> str:
        """이 작업의 단어에서 읽기 종류가 '모름'인 한자의 종류를 정한다. type은 음독, 훈독, 특. 이미 정해진 것은 받지 않는다. 카드당 에이전트와 단어 에이전트만."""
        return answer("set_reading_type", {"task_id": task_id, "word_id": word_id, "kanji": kanji, "type": type})

    @server.tool()
    def add_relation(task_id: int, word_a: int, word_b: int, kind: str, note: str) -> str:
        """관련 단어를 잇는다. word_a는 이 작업의 단어, word_b는 단어장의 아무 단어(find_related의 id). kind는 동의, 유의, 반의. note는 둘의 차이를 한국어로 짧게. 이미 이어진 짝은 받지 않는다. 카드당 에이전트와 단어 에이전트만."""
        return answer("add_relation", {"task_id": task_id, "word_a": word_a, "word_b": word_b, "kind": kind, "note": note})

    @server.tool()
    def add_other(task_id: int, word_id: int, surface: str, reading: str, kind: str) -> str:
        """find_related의 후보에 없지만 그 단어의 동의어, 유의어, 반의어로 먼저 떠오르는 단어를 남긴다. reading은 가나만, kind는 동의, 유의, 반의. 단어장에 같은 표기와 읽기의 단어가 있으면 잇고(action linked), 없으면 그 단어에 "단어장에 없는 말"로 남긴다(kept). 단어마다 셋까지. 카드당 에이전트와 단어 에이전트만."""
        return answer("add_other", {"task_id": task_id, "word_id": word_id, "surface": surface, "reading": reading, "kind": kind})

    @server.tool()
    def add_example(task_id: int, word_id: int, sentence: str, reading: str, korean: str, unsure: bool) -> str:
        """이 작업의 단어에 예문을 넣는다. reading은 문장 전체의 읽기(가나만), korean은 한국어 뜻. check_example을 통과해야 들어가고 단어마다 셋까지다. 표현에는 받지 않는다. 카드당 에이전트와 단어 에이전트만."""
        return answer("add_example", {
            "task_id": task_id, "word_id": word_id, "sentence": sentence, "reading": reading,
            "korean": korean, "unsure": unsure,
        })

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
