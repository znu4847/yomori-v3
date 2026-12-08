import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock


ERROR_CODES = {400: "invalid", 404: "not_found", 409: "conflict"}


def error(status, label, message):
    code = ERROR_CODES[status]
    return status, {"code": code, "message": message}, f"{label} {code}: {message}"


def validate(kind, output):
    if not isinstance(output, dict):
        return "output은 객체여야 합니다"

    if kind == "write_gloss":
        if output.keys() != {"glosses", "unsure"}:
            return "glosses와 unsure 키만 필요합니다"
        glosses = output["glosses"]
        if not isinstance(glosses, list) or not 1 <= len(glosses) <= 3 or not all(
            isinstance(gloss, str) and gloss for gloss in glosses
        ):
            return "glosses에는 빈 문자열이 아닌 문자열이 1~3개 필요합니다"
        if not isinstance(output["unsure"], bool):
            return "unsure는 불리언이어야 합니다"
    elif kind == "verify_word":
        if output.keys() != {"exists", "reading", "pos", "glosses", "evidence", "reason"}:
            return "exists, reading, pos, glosses, evidence, reason 키가 필요합니다"
        if not isinstance(output["exists"], bool):
            return "exists는 불리언이어야 합니다"
        for key in ("reading", "pos", "reason"):
            if not isinstance(output[key], str):
                return f"{key}은(는) 문자열이어야 합니다"
        glosses = output["glosses"]
        if not isinstance(glosses, list) or not all(isinstance(gloss, str) for gloss in glosses):
            return "glosses는 문자열 배열이어야 합니다"
        evidence = output["evidence"]
        if not isinstance(evidence, list) or not all(
            isinstance(item, dict) and item.keys() == {"url", "quote"}
            and all(isinstance(value, str) for value in item.values())
            for item in evidence
        ):
            return "evidence에는 url과 quote 문자열만 담은 객체가 들어가야 합니다"
        if output["exists"] and (not evidence or not glosses):
            return "exists가 참이면 evidence와 glosses가 하나 이상 필요합니다"
    else:
        return f"모르는 작업 종류입니다: {kind}"


class Server(ThreadingHTTPServer):
    def __init__(self, port, tasks):
        self.tasks = {
            task["id"]: dict(task, status="queued", attempts=0, claimed_at=None,
                             output=None, tokens=0)
            for task in sorted(tasks, key=lambda task: task["id"])
        }
        self.lock = Lock()
        super().__init__(("127.0.0.1", port), Handler)

    def claim(self):
        now = time.monotonic()
        for task in self.tasks.values():
            if task["status"] == "running" and now - task["claimed_at"] >= 600:
                task.update(status="queued", claimed_at=None)
        for task in self.tasks.values():
            if task["status"] == "queued":
                task.update(status="running", claimed_at=now)
                payload = {key: task[key] for key in ("id", "kind", "input")}
                return 200, {"task": payload}, f"claim -> {task['id']} {task['kind']}"
        return 200, {"task": None, "wait_seconds": 30, "reason": "empty"}, "claim -> 없음"

    def finish(self, task_id, action, body):
        label = f"{action} {task_id}"
        task = self.tasks.get(task_id)
        if task is None:
            return error(404, label, "작업이 없습니다")
        if action == "result" and task["status"] == "done":
            return 200, {"ok": True, "duplicate": True}, f"{label} 중복"
        if task["status"] != "running":
            return error(409, label, "진행 중인 작업이 아닙니다")
        if not isinstance(body, dict):
            return error(400, label, "본문은 JSON 객체여야 합니다")
        tokens = body.get("tokens", 0)
        if type(tokens) is not int:
            return error(400, label, "tokens는 정수여야 합니다")
        task["tokens"] += tokens

        if action == "result":
            output = body.get("output")
            message = validate(task["kind"], output)
            if message:
                retry_task(task, True)
                return error(400, label, message)
            task.update(status="done", output=output, claimed_at=None)
            return 200, {"ok": True}, f"{label} ok tokens={task['tokens']}"

        reason = body.get("reason", "")
        retry = body.get("retry") is True
        task["reason"] = reason
        retry_task(task, retry)
        status = "retry" if task["status"] == "queued" else "failed"
        return 200, {"ok": True}, f"{label} {status}: {reason}"


def retry_task(task, retry):
    task["attempts"] += 1
    task["status"] = "queued" if retry and task["attempts"] < 3 else "failed"
    task["claimed_at"] = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        if code == 501:
            self.reply(*error(404, self.path, "주소가 없습니다"))
        else:
            self.reply(*error(400, "요청", "HTTP 요청이 잘못되었습니다"))

    def reply(self, status, body, log):
        print("[서버] " + " ".join(log.splitlines()), flush=True)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_POST(self):
        if self.path == "/api/agent/tasks/claim":
            with self.server.lock:
                response = self.server.claim()
        elif match := re.fullmatch(r"/api/agent/tasks/([0-9]+)/(result|fail)", self.path):
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                body = None
            with self.server.lock:
                response = self.server.finish(int(match[1]), match[2], body)
        else:
            response = error(404, self.path, "주소가 없습니다")
        self.reply(*response)


def main():
    parser = argparse.ArgumentParser(description="Hermes 확인용 가짜 서버")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--tasks", type=Path, default=Path(__file__).with_name("tasks.json"))
    args = parser.parse_args()
    tasks = json.loads(args.tasks.read_text(encoding="utf-8"))
    with Server(args.port, tasks) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
