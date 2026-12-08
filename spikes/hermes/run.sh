#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

port="${PORT:-18765}"
python3 server.py --port "$port" &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true' EXIT

python3 -c '
import socket
import sys
import time

port = int(sys.argv[1])
deadline = time.monotonic() + 5
while (remaining := deadline - time.monotonic()) > 0:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=min(0.1, remaining)):
            break
    except OSError:
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
else:
    sys.exit("서버 포트가 열리지 않았습니다")
' "$port"

python3 worker.py --server "http://127.0.0.1:${port}" --until-empty "$@"
