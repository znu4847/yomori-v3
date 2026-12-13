# 공개 실습

Tailscale Funnel로 관문(`python -m yomori.gateway`) 하나를 인터넷에 내보낸다. 명세 "v3 개요"의 "공개 데모"와 "공개 실습". 관문의 구조와 규칙은 `docs/login.md`.

```
인터넷 → Funnel(443) → tailscale 컨테이너의 tailscaled → 127.0.0.1:8710 → relay 컨테이너
       → 붙여 받은 유닉스 소켓 → 호스트의 관문 → 127.0.0.1의 단어장 서버(예시 8809, 사용자 8811~)
```

- `tailscale`: 공식 `tailscale/tailscale` 이미지. 노드 이름은 `yomori-demo`이고, Funnel로 443을 내보내 `http://127.0.0.1:8710`으로 넘긴다(`serve.json`)
- `relay`: `relay.py` 하나를 도는 `python:3.13-slim`. `network_mode: service:tailscale`로 tailscale 컨테이너의 네트워크를 함께 쓰고, 그 안의 `127.0.0.1:8710`에서 받은 바이트를 소켓 폴더(`YOMORI_PUBLIC_RUN`, 기본 `~/dev/yomori-v3-data/public/run`)의 `gateway.sock`으로 그대로 옮긴다. 읽기 전용 파일 시스템, 권한 없음, 관문과 같은 uid
- Funnel로 닿는 것은 관문 하나다. 관문은 사용자 인스턴스와 예시 서버에만 넘기고 8790 같은 호스트의 다른 서비스로 가는 길이 없다. tailscale 컨테이너는 userspace 모드라 그 안의 `127.0.0.1`은 호스트의 `127.0.0.1`이 아니다
- 호스트에는 포트를 열지 않는다(`ports:` 없음). 호스트의 Tailscale과 다른 서비스는 건드리지 않는다
- 관문이 꺼져 있으면 relay가 502를 돌려준다

## 관문 띄우기

관문은 호스트에서 사용자 서비스로 돈다(sudo 없이). 설정은 저장소 밖의 환경 파일 하나(`~/.config/yomori/public-gateway.env`, systemd의 EnvironmentFile 꼴, 권한 600)에 둔다.

```
YOMORI_GW_ROOT=<데이터>/public
YOMORI_GW_SOCKET=<데이터>/public/run/gateway.sock
YOMORI_GW_PUBLIC_URL=https://yomori-demo.<tailnet>.ts.net
YOMORI_GW_EXAMPLE_DIR=<데이터>/demo                 # 데모(읽기 전용)
YOMORI_GW_DICTIONARY=<데이터>/demo/jmdict.sqlite3
YOMORI_GW_WEB_DIR=<사본>/web/dist
YOMORI_GW_GOOGLE_ENV=/nonexistent/google-oauth.env  # Google 로그인은 하지 않는다(v4)
YOMORI_GW_CONFIG=/nonexistent/gateway.env
YOMORI_GW_SHARED_DATABASES=<개인용 단어장>:<실험실 단어장들>  # 하루 몫을 함께 센다
YOMORI_GW_START=1                                   # 내 단어장(0이면 메뉴에 "준비 중")
YOMORI_GW_MCP_REGISTER=1
YOMORI_GW_SEED=<시드 단어장>/yomori.sqlite3
YOMORI_GW_PRACTICE_NOTES=<테스터 샘플 노트 폴더>
YOMORI_GW_PRACTICE_GUIDE=<안내 문서>
YOMORI_GW_PRACTICE_FIRST=<샘플 목록의 맨 앞 노트 이름>
YOMORI_GW_PRACTICE_CHECK_NOTES=<검수 샘플 노트 폴더(정답표가 없는 노트 폴더). 없으면 검수 샘플 묶음이 없다>
```

가격 단가표는 `~/.config/yomori/prices.json`(`docs/login.md`의 "맨 위 띠"). 저장소 사본(작업 트리가 아닌 고정된 곳)의 `server/`에서:

```bash
mkdir -p -m 700 ~/dev/yomori-v3-data/public/run
systemd-run --user --unit=yomori-public-gateway --collect --property=Restart=on-failure \
  --working-directory="$PWD" --property=EnvironmentFile=$HOME/.config/yomori/public-gateway.env \
  .venv/bin/python -m yomori.gateway
systemctl --user status yomori-public-gateway
```

설정을 바꾸면 `systemctl --user stop yomori-public-gateway` 뒤 위 명령으로 다시 띄운다(일시 유닛이라 내리면 없어진다). 기록은 `journalctl --user -u yomori-public-gateway`와 `~/dev/yomori-v3-data/public/example.log`.

## 되돌리기(읽기 전용 컨테이너로)

이 변경 전에는 `yomori` 서비스(이 폴더의 `Dockerfile`로 만든 읽기 전용 서버)가 8710에 열려 있었다. 그 이미지는 `yomori-demo:readonly-6ecd040`으로도 남겨 두었다. 되돌릴 때는 변경 전 커밋의 이 폴더에서 같은 프로젝트 이름으로 올린다. tailscale 노드(볼륨 `yomori-demo_tailscale-state`)는 그대로 이어진다.

```bash
git -C <저장소> worktree add /tmp/yomori-demo-6ecd040 6ecd040
cd /tmp/yomori-demo-6ecd040/deploy/demo
docker compose up -d --build --remove-orphans
systemctl --user stop yomori-public-gateway
```

`--remove-orphans`가 `relay`를 내린다. 다 되돌린 뒤 `git -C <저장소> worktree remove /tmp/yomori-demo-6ecd040`.

## 커널 모드가 아니라 userspace 모드

`TS_USERSPACE=true`(이 이미지의 기본값)다. `/dev/net/tun`과 `NET_ADMIN` 권한이 필요 없어서 sudo도, 컨테이너에 특별한 권한도 주지 않는다. Funnel과 serve의 프록시는 tailscaled가 직접 `127.0.0.1:8710`에 붙으므로 userspace 모드에서도 된다. 이 노드에서 tailnet의 다른 기기로 나가는 길은 쓰지 않는다.

## 데이터

"데모"는 저장소 밖의 데모 폴더(기본 `~/dev/yomori-v3-data/demo`)를 관문이 `YOMORI_READ_ONLY=1` 서버로 `127.0.0.1:8809`에 띄워 보인다(`YOMORI_GW_EXAMPLE_DIR`). 관문도 그 서버로는 GET·HEAD만 넘긴다. 예전 컨테이너는 같은 폴더를 `/data`에 `:ro`로 붙였다(`YOMORI_DEMO_DATA`).

```
<데모 폴더>/
├── yomori.sqlite3   단어장(마이그레이션 끝난 것)
├── jmdict.sqlite3   사전
└── notes/           노트(넣기를 하지 않으므로 읽지 않는다)
```

- 개인용과 다른 단어장이다. 직접 쓴 시험 노트와 공개해도 되는 노트로 만든 넣기만 담는다. 책 내용, 홈 폴더 경로, Tailscale IP, 비밀값은 넣지 않는다
- 단어장은 SQLite backup으로 베낀다(원본은 읽기만). 파일은 다른 사용자도 읽을 수 있어야 한다(`chmod o+r`, 폴더는 `o+rx`). 컨테이너는 uid 10001이다
- `:ro`로 붙이므로 저널은 rollback(`journal_mode=delete`)이어야 하고 `-journal` 파일이 남아 있으면 안 된다. WAL이면 읽지 못한다

## 처음 한 번 (사람이 한다)

1. Tailscale 관리 화면의 Access controls에 태그와 Funnel 속성을 넣는다

   ```json
   "tagOwners": { "tag:yomori-demo": ["autogroup:admin"] },
   "nodeAttrs": [ { "target": ["tag:yomori-demo"], "attr": ["funnel"] } ]
   ```

   DNS 설정에서 MagicDNS와 HTTPS 인증서가 켜져 있어야 한다. 이 태그에서 다른 기기로 가는 허용은 주지 않는다
2. Settings > Keys에서 auth key를 만든다. Reusable 끔, Ephemeral 끔, Pre-approved 켬, Tags에 `tag:yomori-demo`
3. 키를 저장소 밖의 파일에 넣는다. 이 파일이 없으면 `docker compose up`이 멈춘다(정상이다)

   ```bash
   install -m 600 /dev/null ~/.config/yomori/demo-ts.env
   echo 'TS_AUTHKEY=tskey-auth-...' > ~/.config/yomori/demo-ts.env
   ```

## 띄우기와 내리기

이 폴더(`deploy/demo/`)에서 한다.

```bash
docker compose up -d --build
docker compose exec tailscale tailscale funnel status
```

`funnel status`가 공개 주소(`https://yomori-demo.<tailnet>.ts.net`)를 보인다. 처음 인증서를 받는 데 1분쯤 걸린다.

```bash
docker compose down
```

노드의 상태는 볼륨 `yomori-demo_tailscale-state`에 남는다. 다시 띄워도 같은 노드다(`TS_AUTH_ONCE`). 노드를 없애려면 `docker compose down -v` 뒤에 관리 화면에서 기기를 지운다.

## 예전 읽기 전용 이미지만 시험하기(키 없이)

```bash
docker compose build
docker run --rm --name yomori-demo-test --network host -e YOMORI_PORT=18710 \
  -v ~/dev/yomori-v3-data/demo:/data:ro yomori-demo:latest
```

`--network host`여도 서버는 `127.0.0.1:18710`에만 연다. `http://127.0.0.1:18710/`이 첫 화면이고 `curl -X POST http://127.0.0.1:18710/api/kanji/x/confirm`은 403 `read_only`다. 다 보면 `docker stop yomori-demo-test`.
