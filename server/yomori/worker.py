"""작업꾼. 큐에서 작업을 하나씩 받아 Hermes를 한 번 부르고 결과를 돌려준다.

    python -m yomori.worker

서버와 따로 돈다. 실제 단어장의 작업꾼은 사용자 서비스 `yomori-worker`로 떠 있다(`deploy/`, README의 "띄워 두기").
시험할 때는 손으로 띄운다. Ctrl-C나 SIGTERM으로 내리면 하던 작업은 끝내고 내려간다.
명세 "API"의 "누가 부르는가"를 따른다.
"""
import argparse
import http.client
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from yomori.agent.prompts import INSTRUCTIONS, build_prompt, model, provider, reasoning, toolset
from yomori.agent.tool_prompts import MCP_SERVERS, PROFILE, mode_toolset
from yomori import hermes_trace
from yomori.hermes_trace import Trace, state_db

Post = Callable[[str, dict[str, Any]], tuple[int, dict[str, Any]]]
# Hermes가 호출마다 늘 싣는 글의 토큰(어림). 죽인 호출이 쓴 양을 어림할 때 쓴다.
HERMES_FIXED_TOKENS = 2500
# Hermes가 잇달아 이만큼 안 되면(0이 아닌 종료, 시간 초과) 작업꾼이 내려간다.
# 한도가 떨어졌거나 모델에 닿지 않는 동안 큐의 작업이 모두 세 번씩 실패로 굳는 것을 막는다.
MAX_HERMES_FAILURES = 3


def estimate_tokens(prompt: str) -> int:
    """시간 안에 끝나지 않아 죽인 호출이 쓴 토큰의 어림.

    죽은 Hermes는 사용량 기록을 남기지 않는다(2026-11-29에 SIGKILL, SIGTERM, SIGINT로 확인).
    보낸 글은 이미 모델에 갔으므로 0으로 세지 않는다. 글자 하나를 토큰 하나로 쳐서 넉넉하게 센다.
    실제로는 한글과 가나가 섞인 글 3,900자가 1,800 토큰쯤이었다.
    """
    return HERMES_FIXED_TOKENS + len(prompt)


# 결과를 보냈는데 서버에 닿지 않을 때 다시 보내는 횟수와 그 사이의 쉼(초).
# 서버를 내렸다 올리는 동안 끝난 작업의 결과와 토큰을 버리지 않으려는 것이다.
RESEND_TIMES = 6
RESEND_WAIT = 10


class Stop:
    """내려가라는 신호를 받았는가. 신호 처리기가 부르므로 잠금을 쓰지 않는다."""

    def __init__(self) -> None:
        self.asked = False

    def set(self) -> None:
        self.asked = True

    def is_set(self) -> bool:
        return self.asked

    def wait(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        while not self.asked and (left := until - time.monotonic()) > 0:
            time.sleep(min(left, 0.5))


@dataclass
class HermesRun:
    returncode: int | None  # 시간 안에 끝나지 않아 죽였으면 None
    stdout: str
    stderr: str
    tokens: int
    seconds: float
    # 토큰의 종류와 모델(`read_usage`). 사용량 파일이 없거나 종류가 없으면 None
    usage: dict[str, Any] | None = None


# 사용량 파일에서 더하는 종류 → 서버에 알리는 이름. 입력은 따로 셈한다(`read_usage`).
USAGE_KINDS = {
    "output_tokens": "output", "cache_read_tokens": "cache_read", "cache_write_tokens": "cache_write",
    "reasoning_tokens": "reasoning",
}


def read_tokens(usage_file: Path) -> int:
    return read_usage(usage_file)[0]


def read_usage(usage_file: Path) -> tuple[int, dict[str, Any] | None]:
    """(합계, 종류와 모델). 합계는 예전처럼 `total_including_auxiliary.total_tokens`다(하루 한도가 바뀌지 않게).

    출력, 캐시 읽기·쓰기, 추론은 본 호출의 값에 보조 호출(`auxiliary`, 제목 짓기 등)의 값을 더한 것이다.
    입력은 캐시를 뺀 입력이고 합계에서 출력과 캐시 읽기·쓰기를 빼서 셈한다. 사용량 파일의 `input_tokens`는 캐시를
    담은 프롬프트 전체다(2026-12-14에 확인: 파일은 input 3804, cache_write 3801, output 46, total 3850이고 같은 호출을
    Hermes의 세션 기록은 input 3, cache_write 3801로 적었다. 그 전의 시도 181개도 합계 = 캐시 없는 입력 + 캐시 읽기
    + 캐시 쓰기 + 출력이었다). 그래서 네 종류를 더하면 늘 합계다. 추론은 출력 안에 든다. 모델은 본 호출의 모델이다.
    종류가 하나라도 없거나 정수가 아니면 종류는 None이다."""
    try:
        usage = json.loads(usage_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, None
    if not isinstance(usage, dict):
        return 0, None
    try:
        total = int(usage["total_including_auxiliary"]["total_tokens"])
    except (KeyError, TypeError, ValueError):
        return 0, None
    auxiliary = usage.get("auxiliary") if isinstance(usage.get("auxiliary"), dict) else {}
    kinds: dict[str, Any] = {}
    for key, name in USAGE_KINDS.items():
        main, extra = usage.get(key), auxiliary.get(key) or 0
        if type(main) is not int or type(extra) is not int or main < 0 or extra < 0:
            return total, None
        kinds[name] = main + extra
    kinds["input"] = max(0, total - kinds["output"] - kinds["cache_read"] - kinds["cache_write"])
    model_name = usage.get("model")
    kinds["model"] = model_name if isinstance(model_name, str) and model_name.strip() else None
    return total, kinds


# v3: MCP 서버의 도구 모음. Hermes는 서버 `yomori-a`를 `mcp-yomori-a`로 묶고 `yomori-a`를 그 별칭으로 둔다.
MCP_TOOLSETS = frozenset(MCP_SERVERS.values()) | {mode_toolset(mode) for mode in MCP_SERVERS}
# v3 비교 실험: 이 작업꾼이 쓰는 MCP 서버의 등록 이름(예 `yomori-exp-a`, `yomori-lab`). 실험 서버를 가리키는
# 등록을 쓸 때 준다. 작업꾼 하나는 서버 하나만 받고 MCP 서버는 방식과 상관없이 같은 도구를 내므로 하나면 된다.
# 실험실(8761)의 작업꾼은 A와 B를 모두 `yomori-lab`으로 부른다. 없으면 방식의 기본 등록이다.
MCP_SERVER_ENV = "YOMORI_MCP_SERVER"


# v3 실험실: `yomori` 프로필에만 적어 둔 공급자(예 로컬 Gemma). 이 공급자로 부르는 작업은 도구를 쓰지 않아도
# 그 프로필로 부른다. 기본 프로필에는 이 공급자가 없다.
PROFILE_PROVIDERS = frozenset({"yomori-gemma"})


def hermes_tools(
    kind: str, mode: str, mcp_server: str | None = None, provider_name: str | None = None,
) -> tuple[list[str], str]:
    """(프로필 인자, `-t`의 도구 모음). MCP 서버의 도구를 쓰는 작업(A의 도구 종류, B의 `card_agent`)은
    MCP 서버가 등록된 프로필(`yomori`)로 부른다. 그 밖은 v2처럼 기본 프로필이다. 다만 `PROFILE_PROVIDERS`의
    공급자로 부르면 늘 `yomori` 프로필이다."""
    tools = toolset(kind, mode)
    if tools not in MCP_TOOLSETS:
        return (["-p", PROFILE] if provider_name in PROFILE_PROVIDERS else []), tools
    return ["-p", PROFILE], mcp_server or tools


# Hermes가 응답 스트림을 끊는 유휴 기준(초). Hermes의 기본값은 요청이 1만 토큰 이하면 첫 이벤트 뒤 12초라, 모델이 추론하는
# 동안 조용한 정상 응답을 끊고 다시 보내기를 되풀이한다(방식 A 예문 작업이 멈춘 원인). 명세 "v3 워크플로"의 "토큰"(2026-12-14 znu).
# Hermes의 공용 설정과 프로필은 바꾸지 않고 부를 때의 환경으로만 준다. 작업꾼의 환경에 이미 있으면 그것을 따른다.
STREAM_IDLE_ENV = "YOMORI_HERMES_STREAM_IDLE"
HERMES_STREAM_IDLE = "HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS"
DEFAULT_STREAM_IDLE = "120"


def hermes_env() -> dict[str, str]:
    """Hermes 하위 프로세스의 환경: 작업꾼의 환경에 스트림 유휴 기준을 더한 것."""
    env = dict(os.environ)
    if not env.get(HERMES_STREAM_IDLE):
        env[HERMES_STREAM_IDLE] = env.get(STREAM_IDLE_ENV) or DEFAULT_STREAM_IDLE
    return env


def run_hermes(
    hermes: str, prompt: str, kind: str, timeout: float, mode: str = "v2",
    model_name: str | None = None, provider_name: str | None = None, trace: Trace | None = None,
) -> HermesRun:
    """`model_name`, `provider_name`은 부를 모델과 공급자다. 없으면 종류와 환경 변수의 기본값이다.
    `trace`가 있으면 Hermes가 도는 동안 `hermes_trace.POLL_SECONDS`마다 그 세션의 새 메시지를 서버에 올린다."""
    # 빈 폴더에서 부른다. Hermes의 설정은 바꾸지 않고 필요한 것은 인자로 준다.
    with tempfile.TemporaryDirectory(prefix="yomori-worker-") as directory:
        usage_file = Path(directory) / "usage.json"
        profile, tools = hermes_tools(kind, mode, os.environ.get(MCP_SERVER_ENV) or None, provider_name)
        command = [
            hermes, *profile, "-z", prompt, "-m", model_name or model(kind), "--provider", provider_name or provider(),
            "-t", tools, "--ignore-rules", "--usage-file", str(usage_file),
        ]
        if level := reasoning(kind):
            command += ["--reasoning", level]
        started = time.monotonic()
        # 따로 떼어 띄운다. 작업꾼이 Ctrl-C를 받아도 하던 호출은 끝까지 간다.
        process = subprocess.Popen(
            command, cwd=directory, env=hermes_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", start_new_session=True,
        )
        if trace is not None:
            trace.watch(state_db(profile), directory)
        deadline = started + timeout
        try:
            while True:
                # 기다리다 시간이 지나도 다시 부르면 그동안의 출력을 잃지 않는다(subprocess의 communicate).
                try:
                    wait = min(hermes_trace.POLL_SECONDS, max(deadline - time.monotonic(), 0))
                    stdout, stderr = process.communicate(timeout=wait)
                    returncode = process.returncode
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        os.killpg(process.pid, signal.SIGKILL)
                        stdout, stderr = process.communicate()
                        returncode = None
                        break
                    if trace is not None:
                        trace.poll()
        except BaseException:
            # 기다리다 뜻밖의 오류가 나면 떼어 띄운 Hermes를 남기지 않는다. 임시 폴더도 곧 지워진다.
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
            raise
        if trace is not None:
            trace.finish(stdout if returncode == 0 else None)
        tokens, usage = read_usage(usage_file)
        return HermesRun(returncode, stdout, stderr, tokens, time.monotonic() - started, usage)


def http_post(server: str) -> Post:
    def post(path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{server.rstrip('/')}/api/agent/tasks/{path}", data=data,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with urlopen(request, timeout=60) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                try:
                    return error.code, json.load(error)
                except ValueError:
                    return error.code, {"message": str(error.reason)}
        except (OSError, http.client.HTTPException, ValueError) as error:
            # 서버가 내려가 있거나 답이 깨졌다. 작업꾼은 죽지 않고 기다렸다가 다시 부른다.
            return 0, {"message": f"서버에 닿지 않는다: {error}"}
    return post


def deliver(post: Post, path: str, body: dict[str, Any], wait: Callable[[float], None]) -> tuple[int, dict[str, Any]]:
    """결과나 실패를 보낸다. 서버에 닿지 않으면 쉬었다가 몇 번 다시 보낸다."""
    status, answer = post(path, body)
    for _ in range(RESEND_TIMES):
        if status != 0:
            break
        wait(RESEND_WAIT)
        status, answer = post(path, body)
    return status, answer


def handle(
    task: dict[str, Any], post: Post, hermes: str, timeout: float, wait: Callable[[float], None] = time.sleep,
) -> tuple[str, bool]:
    """작업 하나를 처리한다. 무슨 일이 있었는지 한 줄과, Hermes가 답을 냈는가를 돌려준다."""
    task_id, kind = task["id"], task["kind"]
    if kind not in INSTRUCTIONS:
        post(f"{task_id}/fail", {"reason": f"지시문이 없는 종류다: {kind}", "tokens": 0, "retry": False})
        return f"#{task_id} {kind} 실패: 지시문이 없는 종류다", True

    mode = task.get("mode", "v2")
    prompt = build_prompt(kind, task["input"], mode, task_id)
    # v3 실험실: 넣기에 정해 둔 모델과 공급자가 작업과 함께 온다. 없으면(null) 이 작업꾼의 기본값이다.
    # 실제로 부른 모델을 결과나 실패와 함께 알린다.
    used_model, used_provider = model(kind, task.get("model")), provider(task.get("provider"))
    # 에이전트 흐름: 지시문을 올리고, 도는 동안 Hermes의 기록을 올린다. 서버가 시도의 번호를 주지 않으면 하지 않는다.
    trace = Trace(post, task_id, task["attempt"]) if type(task.get("attempt")) is int else None
    if trace is not None:
        trace.prompt(prompt)
    run = run_hermes(hermes, prompt, kind, timeout, mode, used_model, used_provider, trace)
    estimated = run.returncode is None and run.tokens == 0
    if estimated:
        run.tokens, run.usage = estimate_tokens(prompt), None
    # 토큰의 종류와 모델. 모델은 Hermes가 적은 것이고, 없으면 작업꾼이 부른 모델이다. 종류를 모르면 보내지 않는다.
    usage = {**run.usage, "model": run.usage["model"] or used_model} if run.usage is not None else None
    label = f"#{task_id} {kind} {used_model} {run.seconds:.1f}초 tokens={run.tokens}"
    reason = None
    if run.returncode is None:
        reason = f"Hermes가 {timeout:.0f}초 안에 끝나지 않아 멈췄다. 토큰은 어림이다"
    elif run.returncode != 0:
        tail = " ".join(run.stderr.split())[-200:]
        reason = f"Hermes가 {run.returncode}로 끝났다. {tail}".strip()
    else:
        try:
            output = json.loads(run.stdout)
        except ValueError:
            reason = "답이 JSON이 아니다: " + " ".join(run.stdout.split())[:200]
    if reason is not None:
        # v3 실험실: 넣기가 정한 모델이 틀렸으면(Hermes가 2로 끝난다) 그 넣기의 작업만 실패로 굳으면 된다.
        # 작업꾼이 잇달아 세 번으로 내려가면 그 넣기가 대기로 남아 실험실이 다음 넣기를 받지 못한다.
        answered = run.returncode == 0 or bool(task.get("model"))
        status, body = deliver(
            post, f"{task_id}/fail",
            {"reason": reason, "tokens": run.tokens, "retry": True, "model": used_model, "estimated": estimated,
             "usage": usage}, wait,
        )
        return f"{label} 실패({body.get('status', status)}): {reason}", answered

    status, body = deliver(
        post, f"{task_id}/result", {"output": output, "tokens": run.tokens, "model": used_model, "usage": usage}, wait,
    )
    if status == 200:
        return f"{label} 끝남", True
    return f"{label} 돌려보냄({status}): {body.get('message', '')}", True


def work(
    post: Post, hermes: str, timeout: float, stop: Stop, *,
    kinds: list[str] | None = None, max_tasks: int | None = None, until_empty: bool = False,
    log: Callable[[str], None] = print,
) -> int:
    done = failures = 0
    while not stop.is_set() and (max_tasks is None or done < max_tasks):
        status, claim = post("claim", {"kinds": kinds} if kinds else {})
        if status != 200:
            log(f"claim이 {status}로 답했다: {claim.get('message', '')}")
            stop.wait(30)
            continue
        task = claim["task"]
        if task is None:
            if until_empty:
                log(f"받을 작업이 없다({claim['reason']})")
                break
            stop.wait(claim["wait_seconds"])
            continue
        line, answered = handle(task, post, hermes, timeout)
        log(line)
        done += 1
        failures = 0 if answered else failures + 1
        if failures == MAX_HERMES_FAILURES:
            log(f"Hermes가 잇달아 {failures}번 안 됐다. 까닭을 보고 다시 띄운다")
            break
    return done


def main() -> None:
    host = os.environ.get("YOMORI_HOST", "127.0.0.1")
    port = os.environ.get("YOMORI_PORT", "8710")
    parser = argparse.ArgumentParser(description="큐의 작업을 Hermes로 처리하는 작업꾼")
    parser.add_argument("--server", default=f"http://{host}:{port}", help="서버의 주소")
    parser.add_argument("--hermes", default=os.environ.get("YOMORI_HERMES_BIN", "hermes"), help="hermes 실행 파일")
    parser.add_argument(
        "--timeout", type=float, default=float(os.environ.get("YOMORI_HERMES_TIMEOUT", "300")),
        help="Hermes 한 번을 기다리는 초. 서버가 작업을 되돌리는 10분보다 짧아야 한다",
    )
    parser.add_argument("--kinds", help="이 종류의 작업만 받는다. 쉼표로 잇는다")
    parser.add_argument("--max-tasks", type=int, help="이만큼 처리하고 내려간다")
    parser.add_argument("--until-empty", action="store_true", help="받을 작업이 없으면 내려간다")
    args = parser.parse_args()
    if not 0 < args.timeout < 600:
        parser.error("--timeout은 600초보다 짧아야 한다")
    if shutil.which(args.hermes) is None:
        parser.error(f"hermes를 찾지 못했다: {args.hermes}. --hermes나 YOMORI_HERMES_BIN으로 자리를 준다")

    stop = Stop()

    def ask_to_stop(_signal, _frame) -> None:
        # 처리기 안에서는 잠금을 잡는 것(print, threading)을 부르지 않는다.
        os.write(1, "하던 작업을 끝내고 내려간다\n".encode())
        stop.set()

    signal.signal(signal.SIGINT, ask_to_stop)
    signal.signal(signal.SIGTERM, ask_to_stop)
    kinds = [kind for kind in args.kinds.split(",") if kind] if args.kinds else None
    done = work(
        http_post(args.server), args.hermes, args.timeout, stop,
        kinds=kinds, max_tasks=args.max_tasks, until_empty=args.until_empty,
        log=lambda line: print(f"{time.strftime('%H:%M:%S')} {line}", flush=True),
    )
    print(f"작업 {done}개를 처리하고 내려간다", flush=True)


if __name__ == "__main__":
    main()
