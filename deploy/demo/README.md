# 공개 데모 (읽기 전용)

Tailscale Funnel로 읽기 전용 yomori 하나를 인터넷에 내보낸다. 명세 "v3 개요"의 "공개 데모".

- `tailscale`: 공식 `tailscale/tailscale` 이미지. 노드 이름은 `yomori-demo`이고, Funnel로 443을 내보내 `http://127.0.0.1:8710`으로 넘긴다(`serve.json`)
- `yomori`: 서버와 빌드한 화면(`web/dist`)만 담은 이미지. `network_mode: service:tailscale`로 tailscale 컨테이너의 네트워크를 함께 쓰고, 그 안의 `127.0.0.1:8710`에만 연다. `YOMORI_READ_ONLY=1`이라 `/api`의 쓰기 요청은 모두 403 `read_only`이고, 넣기의 줄도 돌지 않는다. 작업꾼과 Hermes는 없다. 루트가 아닌 사용자(uid 10001)로 돈다
- 호스트에는 포트를 열지 않는다(`ports:` 없음). 호스트의 Tailscale과 다른 서비스는 건드리지 않는다

## 커널 모드가 아니라 userspace 모드

`TS_USERSPACE=true`(이 이미지의 기본값)다. `/dev/net/tun`과 `NET_ADMIN` 권한이 필요 없어서 sudo도, 컨테이너에 특별한 권한도 주지 않는다. Funnel과 serve의 프록시는 tailscaled가 직접 `127.0.0.1:8710`에 붙으므로 userspace 모드에서도 된다. 이 노드에서 tailnet의 다른 기기로 나가는 길은 쓰지 않는다.

## 데이터

저장소 밖의 데모 폴더를 `/data`에 읽기 전용(`:ro`)으로 붙인다. 기본은 `~/dev/yomori-v3-data/demo`이고 `YOMORI_DEMO_DATA`로 바꾼다.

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

## 키 없이 이미지만 시험하기

```bash
docker compose build
docker run --rm --name yomori-demo-test --network host -e YOMORI_PORT=18710 \
  -v ~/dev/yomori-v3-data/demo:/data:ro yomori-demo:latest
```

`--network host`여도 서버는 `127.0.0.1:18710`에만 연다. `http://127.0.0.1:18710/`이 첫 화면이고 `curl -X POST http://127.0.0.1:18710/api/kanji/x/confirm`은 403 `read_only`다. 다 보면 `docker stop yomori-demo-test`.
