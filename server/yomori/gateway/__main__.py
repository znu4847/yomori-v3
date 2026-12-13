"""관문을 띄운다.

    python -m yomori.gateway          # YOMORI_GW_* 환경으로 띄운다(127.0.0.1이나 YOMORI_GW_SOCKET)
    python -m yomori.gateway mcp      # 포트 자리마다의 MCP 등록 명령을 보여 준다(실행하지 않는다)
"""
import logging
import shlex
import sys

import uvicorn

from yomori.gateway.app import create_gateway
from yomori.gateway.config import from_env


def mcp_commands() -> list[str]:
    settings = from_env()
    python = shlex.quote(settings.python)
    return [
        f"printf 'Y\\n' | hermes -p yomori mcp add {settings.mcp_prefix}{port} --command {python} "
        f"--env YOMORI_SERVER=http://127.0.0.1:{port} --args -m yomori.mcp"
        for port in settings.ports
    ]


def main() -> None:
    if sys.argv[1:] == ["mcp"]:
        print("\n".join(mcp_commands()))
        return
    settings = from_env()
    if settings.host != "127.0.0.1":
        raise SystemExit("관문은 127.0.0.1에만 연다")
    if settings.socket is not None and not settings.public:
        # 소켓은 Funnel(인터넷)로 가는 길이다. 공개 주소가 없으면 개발용 로그인과 느슨한 Origin 검사가 켜진 채로 나간다
        raise SystemExit("YOMORI_GW_SOCKET을 쓰려면 YOMORI_GW_PUBLIC_URL도 준다")
    missing = [str(path) for path in settings.shared_databases if not path.is_file()]
    if missing:
        # 없는 단어장은 0으로 세어 하루 몫이 새므로 뜨지 않는다
        raise SystemExit(f"YOMORI_GW_SHARED_DATABASES의 파일이 없다: {', '.join(missing)}")
    if not settings.dictionary.is_file():
        raise SystemExit(f"사전이 없다: {settings.dictionary}")
    if settings.mcp_register and len(settings.ports) > settings.max_registrations:
        raise SystemExit(f"포트 자리({len(settings.ports)})가 MCP 등록 상한({settings.max_registrations})보다 많다")
    if settings.example_dir is not None and not (settings.example_dir / "yomori.sqlite3").is_file():
        raise SystemExit(f"단어장 예시 폴더에 단어장이 없다: {settings.example_dir}")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    # 요청마다 인스턴스 주소를 찍지 않는다
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = create_gateway(settings)
    # 접근 기록을 남기지 않는다(Google에서 돌아오는 주소에 일회용 코드가 실린다)
    if settings.socket is not None:
        uvicorn.run(app, uds=str(settings.socket), access_log=False)
    else:
        uvicorn.run(app, host=settings.host, port=settings.port, access_log=False)


if __name__ == "__main__":
    main()
