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

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
