import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


MODELS = {"write_gloss": "gpt-5.6-luna", "verify_word": "gpt-5.6-terra"}


def blocks(section, language):
    return re.findall(rf"^```{language}\n(.*?)\n```$", section, re.M | re.S)


def load_prompts():
    path = Path(__file__).resolve().parents[2] / "specs/agent-prompts.md"
    sections = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)[1:]
    prompts = {}
    for section in sections:
        title, _, body = section.partition("\n")
        if title == "공통 지시문":
            common = blocks(body, "text")[0]
        elif (match := re.search(r"`([^`]+)`$", title)) and match[1] in MODELS:
            prompts[match[1]] = (blocks(body, "text")[0], blocks(body, "json")[1])
    return common, prompts


def post(server, path, body):
    url = f"{server.rstrip('/')}/api/agent/tasks/{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers={"Content-Type": "application/json; charset=utf-8"})
    with urlopen(request) as response:
        return json.load(response)


def run_hermes(prompt, kind, model):
    hermes = Path(os.environ.get("HERMES_BIN", "~/.local/bin/hermes")).expanduser()
    toolkit = "web" if kind == "verify_word" else "todo"
    with tempfile.TemporaryDirectory() as directory:
        usage_path = Path(directory) / "usage.json"
        command = [
            str(hermes), "-z", prompt, "-m", model, "--provider", "openai-api",
            "-t", toolkit, "--ignore-rules", "--usage-file", str(usage_path),
        ]
        start = time.monotonic()
        try:
            result = subprocess.run(
                command, cwd=directory, timeout=300,
                capture_output=True, text=True, encoding="utf-8",
            )
        except subprocess.TimeoutExpired:
            result = None
        elapsed = time.monotonic() - start

        try:
            usage = json.loads(usage_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            usage = {}
    usage.update(usage.get("total_including_auxiliary", {}))
    return result, usage, elapsed


def report(server, task_id, result, tokens):
    if result is None:
        reason = "Hermes 시간 초과"
    elif result.returncode != 0:
        reason = f"Hermes 종료 코드 {result.returncode}"
    else:
        answer = result.stdout.strip()
        try:
            output = json.loads(answer)
        except ValueError:
            output = None
        if isinstance(output, dict):
            try:
                post(server, f"{task_id}/result", {"output": output, "tokens": tokens})
            except HTTPError as error:
                if error.code != 400:
                    raise
                with error:
                    return "invalid", json.load(error)["message"]
            return "ok", json.dumps(output, ensure_ascii=False, separators=(",", ":"))
        reason = "JSON이 아니다: " + answer[:200]

    post(server, f"{task_id}/fail", {"reason": reason, "tokens": tokens, "retry": True})
    return "fail", reason


def main():
    parser = argparse.ArgumentParser(description="Hermes 확인용 작업꾼")
    parser.add_argument("--server", default="http://127.0.0.1:18765")
    parser.add_argument("--until-empty", action="store_true")
    parser.add_argument("--model")
    args = parser.parse_args()
    common, prompts = load_prompts()
    counts = dict(ok=0, invalid=0, fail=0)
    total_tokens = 0
    total_time = 0.0
    while True:
        claim = post(args.server, "claim", {})
        task = claim["task"]
        if task is None:
            if args.until_empty:
                break
            time.sleep(claim["wait_seconds"])
            continue

        task_id, kind = task["id"], task["kind"]
        model = args.model if args.model is not None else MODELS[kind]
        instruction, example = prompts[kind]
        task_input = json.dumps(task["input"], ensure_ascii=False)
        prompt = f"{common}\n\n{instruction}\n\n출력\n{example}\n\n입력\n{task_input}"
        result, usage, elapsed = run_hermes(prompt, kind, model)
        tokens = usage.get("total_tokens", 0)
        status, detail = report(args.server, task_id, result, tokens)
        counts[status] += 1
        total_tokens += tokens
        total_time += elapsed

        usage_log = " ".join(
            f"{label}={usage.get(key, 0)}" for label, key in (
                ("in", "input_tokens"), ("out", "output_tokens"),
                ("reasoning", "reasoning_tokens"), ("cached", "cache_read_tokens"),
                ("calls", "api_calls"),
            )
        )
        detail = " ".join(detail.splitlines())
        outcome = f"ok {detail}" if status == "ok" else f"{status}: {detail}"
        print(f"[작업꾼] #{task_id} {kind} {model} {elapsed:.1f}초 tokens={tokens} "
              f"({usage_log}) -> {outcome}", flush=True)

    print(f"[작업꾼] 요약 {sum(counts.values())}건 ok={counts['ok']} "
          f"invalid={counts['invalid']} fail={counts['fail']} "
          f"tokens={total_tokens} 시간={total_time:.1f}초", flush=True)


if __name__ == "__main__":
    main()
