"""v3: MCP 도구 층. Hermes가 stdio로 띄우는 서버(`python -m yomori.mcp`)가 v3 서버의 `/api/tools/*`를 부른다.

에이전트는 데이터베이스를 직접 건드리지 않는다. 이 층은 HTTP를 한 번 부르고 답을 그대로 돌려줄 뿐이다.
v3 서버의 주소는 환경 변수 `YOMORI_SERVER`(예 `http://127.0.0.1:8732`)다. 어느 작업에서 불렸는지는
도구의 인자 `task_id`로 받는다(지시문에 적어 준다).

서버에 닿지 않거나 HTTP 오류가 나도 예외로 죽지 않고 `{"ok": false, "message": ...}`를 돌려준다.
"""
import http.client
import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_SERVER = "http://127.0.0.1:8732"
TIMEOUT = 60


def server_url() -> str:
    return os.environ.get("YOMORI_SERVER", DEFAULT_SERVER).rstrip("/")


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """`POST {YOMORI_SERVER}/api/tools/{name}`. 답의 JSON을 돌려준다."""
    try:
        request = urllib.request.Request(
            f"{server_url()}/api/tools/{name}", data=json.dumps(arguments).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # 409, 429 같은 것도 본문에 이유가 있다. 그것을 그대로 돌려준다.
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except (ValueError, OSError):
            body = None
        if isinstance(body, dict) and "message" in body:
            return {"ok": False, "result": None, **body}
        return {"ok": False, "result": None, "message": f"서버가 {exc.code}로 답했다"}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        return {"ok": False, "result": None, "message": f"서버에 닿지 않는다: {exc}"}
