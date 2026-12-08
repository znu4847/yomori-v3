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
        """한자 한 글자의 음과 훈(KANJIDIC2), 한국어 음, 단어장의 카드(뜻과 카드의 음훈. 없으면 null)."""
        return answer("lookup_kanji", {"task_id": task_id, "char": char})

    @server.tool()
    def find_related(task_id: int, word_id: int) -> str:
        """관련 단어(동의어, 유의어, 반의어)의 후보. 뜻, 카테고리, 한자가 겹치는 단어장의 단어와 뽑힌 까닭(why)."""
        return answer("find_related", {"task_id": task_id, "word_id": word_id})

    @server.tool()
    def check_example(task_id: int, word_id: int, sentence: str, reading: str) -> str:
        """예문을 올리기 전에 검사한다. 문장에 그 단어가 있고, 읽기(가나만)가 문장과 맞고, 그 자리가 그 단어의 읽기로 읽히는가."""
        return answer("check_example", {"task_id": task_id, "word_id": word_id, "sentence": sentence, "reading": reading})

    # 쓰기 도구(B). 서버가 카드당 에이전트(card_agent) 작업에서만 받는다. 다른 작업에서 부르면 403이다.

    @server.tool()
    def read_card(task_id: int) -> str:
        """이 작업이 맡은 카드 한 장: 한자, 카드의 뜻, 카드에 적힌 단어(id, 표기, 읽기, 한국어 뜻, 그 한자의 읽기 종류, 읽기 종류가 아직 모름인 한자 unknown_kanji). 카드당 에이전트만."""
        return answer("read_card", {"task_id": task_id})

    @server.tool()
    def propose_fix(task_id: int, word_id: int, field: str, suggestion: str | None, reason: str) -> str:
        """카드의 단어에 고칠 후보를 올린다. 값은 바뀌지 않고 사람이 확인한다. field는 읽기, 뜻, 표기. suggestion은 고친 값(모르면 null). 카드당 에이전트만."""
        return answer("propose_fix", {
            "task_id": task_id, "word_id": word_id, "field": field, "suggestion": suggestion, "reason": reason,
        })

    @server.tool()
    def set_reading_type(task_id: int, word_id: int, kanji: str, type: str) -> str:
        """카드의 단어에서 읽기 종류가 '모름'인 한자의 종류를 정한다. type은 음독, 훈독, 특. 이미 정해진 것은 받지 않는다. 카드당 에이전트만."""
        return answer("set_reading_type", {"task_id": task_id, "word_id": word_id, "kanji": kanji, "type": type})

    @server.tool()
    def add_relation(task_id: int, word_a: int, word_b: int, kind: str, note: str) -> str:
        """관련 단어를 잇는다. word_a는 이 카드의 단어, word_b는 단어장의 아무 단어(find_related의 id). kind는 동의, 유의, 반의. note는 둘의 차이를 한국어로 짧게. 이미 이어진 짝은 받지 않는다. 카드당 에이전트만."""
        return answer("add_relation", {"task_id": task_id, "word_a": word_a, "word_b": word_b, "kind": kind, "note": note})

    @server.tool()
    def add_example(task_id: int, word_id: int, sentence: str, reading: str, korean: str, unsure: bool) -> str:
        """카드의 단어에 예문을 넣는다. reading은 문장 전체의 읽기(가나만), korean은 한국어 뜻. check_example을 통과해야 들어가고 단어마다 셋까지다. 카드당 에이전트만."""
        return answer("add_example", {
            "task_id": task_id, "word_id": word_id, "sentence": sentence, "reading": reading,
            "korean": korean, "unsure": unsure,
        })

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
