# yomori-v3

yomori-v2(`ebec88f`)의 코드를 기록 없이 옮겨 시작했다. v2의 에이전트는 코드가 미리 차려 준 입력을 보고 판단만 했다. v3은 같은 단어 카드 넣기에서 Hermes Agent가 MCP 도구(사전 찾기, 단어장 찾기, 예문 검사, 결과 올리기)를 직접 골라 쓴다. 방식은 둘이다. A는 지금의 작업 큐 안에서 작업마다 도구를 쓰고, B는 카드 한 장을 에이전트 하나가 맡는다. 세 방식(v2, A, B)을 같은 카드로 돌려 비교한다. 설계는 [docs/design.md](docs/design.md), 기획안은 [docs/plan.md](docs/plan.md), 구현 계획은 [docs/superpowers/plans/2026-12-08-yomori-v3.md](docs/superpowers/plans/2026-12-08-yomori-v3.md)에 있다. 사전은 `tools/install-dictionaries <데이터 폴더>`로 받는다. 손으로 띄울 때의 환경은 [deploy/env-v3.example](deploy/env-v3.example)이다.

아래는 v2에서 온 설명이다.

내가 옵시디언에 쓴 일본어 노트를 서로 연결해 넘겨보고 퀴즈로 확인하는 개인 학습노트.

- 무엇을 만드는가: [specs/overview.md](specs/overview.md)
- 어떻게 일하는가: [AGENTS.md](AGENTS.md)

```
옵시디언 (생각) ──제안──▶ changes/ ──구현──▶ specs/ (정본)
     ▲                                          │
     └────── 체크포인트: 회고와 결정 기록 ◀───────┘
```

## 서버

저장소 루트에서 가상 환경을 준비한다. 시스템 `python3`에는 pip가 없다.

```bash
~/.local/bin/python3.13 -m venv server/.venv
server/.venv/bin/pip install -e 'server[dev]'
```

- `YOMORI_DATA_DIR`의 기본은 저장소 루트의 `data/`다.
- `YOMORI_NOTES_DIR`는 옵시디언 노트 폴더이며 기본은 데이터 폴더 아래 `notes/N1`이다.
- `YOMORI_HOST`의 기본은 `127.0.0.1`이고 `YOMORI_PORT`의 기본은 `8710`이다. 서버를 `0.0.0.0`에 열지 않는다.

다음 명령은 `server/`에서 실행한다. 서버를 띄운 뒤 [관리 화면](http://127.0.0.1:8710/admin/)을 연다.

```bash
.venv/bin/alembic upgrade head
.venv/bin/python -m yomori.jmdict.download
.venv/bin/python -m yomori.jmdict.load
.venv/bin/python -m yomori.jmdict.lookup 勘案
.venv/bin/python -m yomori.kanjidic.download
.venv/bin/python -m yomori.kanjidic.load
.venv/bin/python -m yomori.kanjidic.lookup 叩
.venv/bin/python -m yomori.kanjirel.download
.venv/bin/python -m yomori.kanjirel.load
.venv/bin/python -m yomori.kanjirel.lookup 青
.venv/bin/python -m yomori.kanjirel.report
.venv/bin/python -m yomori.kanjisound.download
.venv/bin/python -m yomori.kanjisound.load
.venv/bin/python -m yomori.kanjisound.report
.venv/bin/python -m yomori
.venv/bin/python -m pytest -q
```

데이터 폴더에 단어장 `yomori.sqlite3`, 사전 `jmdict.sqlite3`, 사전 원본 `jmdict/`를 둔다. 모두 Git에 넣지 않는다.

- 39부터 사전 표에 표기마다의 태그(`rK`, `oK`, `sK` 같은 것)가 들어간다. 문법 문형의 한자 표기가 드문지를 가를 때 쓴다. 그 전에 만든 사전 파일은 `yomori.jmdict.load`로 다시 만들어야 한자 표기(`grammar_detail`)를 묻는다. 그 전에는 작업을 올리지 않는다. 다른 찾기는 옛 사전 파일에서도 돈다
- 한자 사전(KANJIDIC2)은 JMdict와 같은 파일 `jmdict.sqlite3`에 들어간다. `yomori.kanjidic.load`는 한자 사전의 표만 새로 만든다. `yomori.jmdict.load`는 파일을 통째로 새로 만들고, 받아 둔 한자 사전의 원본이 `jmdict/`에 있으면 함께 다시 넣는다. 한자 사전이 없으면 노트를 넣을 수 없다.
- 한자 관계(구성 요소가 같은 한자, 형태가 비슷한 한자)의 원본도 `jmdict/`에 받고 같은 파일 `jmdict.sqlite3`에 넣는다. `yomori.kanjirel.load`는 그 두 표만 새로 만든다. `yomori.jmdict.load`는 받아 둔 원본이 다 있으면 함께 다시 넣는다. 넣지 않아도 앱은 돌고 한자 상세에 두 영역이 나오지 않을 뿐이다. 서버를 다시 띄우지 않아도 된다. `yomori.kanjirel.report`는 지금의 단어장에서 두 관계가 얼마나 나오는지 보여 준다
- 소리가 비슷한 한자(음부가 같고 음독이 비슷한 한자)의 원본도 `jmdict/`에 받고 같은 파일에 넣는다. `yomori.kanjisound.load`는 그 표 하나만 새로 만들고, 한자 사전과 한자 관계의 표를 읽으므로 그 둘을 넣은 뒤에 돌린다. `yomori.jmdict.load`는 원본이 있으면 함께 다시 넣는다. 넣지 않아도 앱은 돌고 한자 상세에 영역이 나오지 않을 뿐이다. `yomori.kanjisound.report`는 등록 한자에서 얼마나 나오는지, `report 構 暑`는 그 한자들의 묶음을 보여 준다
- 노트를 넣는 것은 Mac에서 돌리는 `tools/yomori-sync`다. 아래 "Mac에서 노트 보내기"에 있다. 서버에 이미 있는 노트 폴더로 넣기만 다시 하려면 `curl -X POST http://127.0.0.1:8710/api/imports`다.

### 작업꾼

노트를 넣으면 에이전트가 할 일이 큐에 쌓인다. 작업꾼이 하나씩 받아 Hermes를 한 번 부르고 결과를 돌려준다. 서버를 띄워 둔 채 다른 터미널에서 `server/`에서 띄운다. Ctrl-C로 내린다. 하던 작업은 끝내고 내려간다. 하나만 띄운다. 실제 단어장의 작업꾼은 서비스로 떠 있다. 아래 "띄워 두기"에 있다.

```bash
.venv/bin/python -m yomori.worker
.venv/bin/python -m yomori.worker --kinds merge_glosses,kanji_meaning --max-tasks 10
.venv/bin/python -m yomori.worker --until-empty
curl http://127.0.0.1:8710/api/status
.venv/bin/python -m yomori.importer.agreement
.venv/bin/python -m yomori.importer.relate
.venv/bin/python -m yomori.importer.example
```

- `hermes`가 `PATH`에 없으면 `--hermes ~/.local/bin/hermes`나 `YOMORI_HERMES_BIN`으로 준다. 서버의 포트를 바꿨으면 작업꾼에도 같은 `YOMORI_PORT`를 주거나 `--server`로 주소를 준다.
- 오늘 쓴 토큰은 09:00(서버의 시각)부터 센다. `YOMORI_TOKEN_PAUSE_AT`(기본 5,000,000)에 닿으면 큐가 멈추고 09:00이 지나면 이어서 돈다. `YOMORI_TOKEN_LIMIT`(기본 10,000,000)은 하루 한도다. 둘 다 서버에 준다. 세는 것은 이 앱이 쓴 양뿐이다.
- `/api/status`가 오늘 쓴 양, 큐의 길이, 멈췄는지를 보여 준다.
- 화면의 "추가"로 넣은 단어도 같은 큐로 처리한다. 노트의 작업보다 먼저 나간다. 작업꾼이 떠 있지 않으면 단어는 저장된 채 "처리 중"으로 기다린다.
- 메모 정리(`memo`)만 `gpt-5.6-terra`로 부르고 나머지는 `gpt-5.6-luna`로 부른다. 메모 하나에 5천~1만 토큰쯤이다. 메모만 돌리려면 `--kinds memo`를 준다.
- 문법 노트의 문형의 한자 표기와 후리가나(`grammar_detail`)는 검사(`check_grammar`)가 끝난 노트의 문형을 40개씩 묻고, 다른 작업이 다 끝난 뒤에 돈다. `yomori.importer.grammar_detail`은 끝난 작업의 답을 지금의 사전으로 다시 보고 넣은 수와 넣지 않은 수를, `--rejected`는 넣지 않은 것과 그 까닭을 보여 준다
- `yomori.importer.agreement`는 코드의 읽기 종류 판별을 카드의 섹션과 대조해 일치율을 보여 준다. 판별을 고쳤을 때 돌린다.
- `yomori.importer.relate`는 지금의 단어장을 처음 넣는다고 치고 관련 단어 작업(`relate`)의 수와 어림 토큰을 보여 준다. `--candidates`, `--batch`로 값을 바꿔 볼 수 있다. 아무것도 고치지 않는다.
- 예문(`example`)은 단어마다 셋까지이고 모자란 만큼을 쓴다. 다른 작업이 다 끝난 뒤에 돈다. 단어를 "처리 중"으로 붙잡지 않는다. 예문만 돌리려면 `--kinds example`을 준다. `yomori.importer.example`은 지금 넣으면 올라갈 예문 작업의 수와 어림 토큰을, `--rejected`는 검사에 어긋나 넣지 않은 예문을 보여 준다.

## 노트 쓰는 법

노트는 옵시디언의 `Study/N1`에 쓴다. 형식의 전체와 코드가 읽는 규칙은 [specs/note-format.md](specs/note-format.md)에 있다.

- 한자 카드: `0001~0008.md`처럼 숫자로 시작하는 파일. `## 明 밝을 명` 제목 아래 섹션마다 `단어 읽기 뜻`의 줄
- 어휘 노트: `어휘/<카테고리>.md`. 한 줄에 `표기 읽기 뜻`. 가나만으로 된 단어는 읽기를 적지 않는다
- 메모: `notes/<이름>.md`. 형식은 자유다
- 표현 노트: `표현/<카테고리>.md`. 관용 표현과 문형을 아래의 블록으로 적는다

### 표현 노트의 본

파일 이름이 카테고리 이름이다(`표현/문형.md`, `표현/관용구.md`). 표현 하나가 블록 하나다. 아래를 그대로 베껴 고쳐 쓴다.

```markdown
## 〜ざるを得ない
읽기: ざるをえない
뜻: 하지 않을 수 없다
붙는 꼴: 동사 ない형 (する → せざる)
예문: 雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.
예문: 上司の頼みなら、引き受けざるを得ない。 / 상사의 부탁이라면 맡지 않을 수 없다.
비슷한 것: 〜ないわけにはいかない, 〜しかない

## 足を引っ張る
읽기: あしをひっぱる
뜻: 발목을 잡다, 방해하다
예문: チームの足を引っ張りたくない。 / 팀의 발목을 잡고 싶지 않다.

## 〜しかない
뜻: ~할 수밖에 없다
```

- `##` 제목이 표현이다. `〜`는 빈자리이고 표기에 그대로 둔다
- 꼭 적는 것은 제목과 `뜻:`이다. 한자가 든 표현은 `읽기:`도 적는다. 가나만으로 된 표현(`〜しかない`)은 읽기를 적지 않는다
- `뜻:`은 쉼표로 나눈다. `예문:`은 여러 줄 쓸 수 있고 ` / ` 앞이 일본어, 뒤가 한국어다. `붙는 꼴:`, `예문:`, `비슷한 것:`은 없어도 된다
- `비슷한 것:`은 쉼표로 잇는다. 단어장에 있는 표현이면 유의 관계로 이어지고, 없으면 글자로 보인다. 나중에 그 표현을 적으면 그때 이어진다
- 쌍점 앞뒤의 공백, 전각 쌍점 `：`, `～`나 `~`로 적은 물결, `붙는꼴`처럼 붙여 쓴 칸 이름, `##` 뒤의 공백, 빈 줄, `- ` 목록 표시는 그대로 읽는다. 읽지 못한 줄은 넣기의 "읽지 못한 부분"에 나온다
- 앱에서 "고침"을 승인하면 그 칸의 줄 하나만 고쳐진다. `뜻:`을 여러 줄로 나눠 적었거나, 다른 블록에 글자까지 같은 줄이 있거나, 블록에 그 칸의 줄이 없으면 앱에서 고치지 못하니 옵시디언에서 고친다
- 노트를 열지 않고 화면의 "추가"에서 "표현"으로 바꿔 같은 칸으로 넣을 수도 있다. 그렇게 넣은 표현은 노트에 적히지 않는다. 나중에 같은 표현을 표현 노트에 적으면 노트의 블록이 이어받는다(화면에서 적은 예문 가운데 블록에 없는 것은 남는다)

## Mac에서 노트 보내기

노트의 원본은 Mac의 옵시디언에 있다. Mac에서 명령 하나를 돌리면 차례로 한다.

1. 앱에서 "고침"으로 승인한 것을 옵시디언 노트에 적용한다. 무엇을 고칠지 보여 주고 물은 뒤에 고친다
2. `Study/N1` 폴더의 노트를 서버의 노트 폴더로 보낸다. 옵시디언과 서버는 폴더의 모양이 달라서 옮겨 보낸다(아래)
3. 넣기를 시작하고 요약을 보여 준다

고칠 것이 없어도 같은 명령이다. 책을 더 옮긴 뒤에도 이것을 돌린다. 파이썬 표준 라이브러리만 쓰고 Mac에 들어 있는 `python3`(3.9)로 돈다. 저장소를 Mac에 받아 두고 저장소 루트에서 돌린다.

```bash
python3 tools/yomori-sync --vault ~/Obsidian/Study/N1 --ssh ubuntu --remote-notes /srv/yomori-data/live/notes/N1 --dry-run
```

```bash
python3 tools/yomori-sync --vault ~/Obsidian/Study/N1 --ssh ubuntu --remote-notes /srv/yomori-data/live/notes/N1
```

- `--vault`는 옵시디언의 `Study/N1` 폴더다(`YOMORI_VAULT`). 위의 경로는 예다. iCloud의 옵시디언은 `~/Library/Mobile Documents/iCloud~md~obsidian/Documents/<보관함>/Study/N1`쯤에 있다. 카드 폴더(`한자카드`)를 주지 않는다. 주면 서버의 `notes/`가 통째로 사라지게 되어 멈춘다
- `--ssh`는 서버의 ssh 이름이다(`YOMORI_SSH`). `ssh <이름>`으로 암호 없이 들어갈 수 있어야 한다. 서버는 `127.0.0.1`에만 열려 있어서, 주소를 부르는 일은 ssh로 들어가 서버 쪽에서 한다
- `--remote-notes`는 서버의 노트 폴더다(`YOMORI_REMOTE_NOTES`). 서버에서 본 절대 경로이고 기본은 `/srv/yomori-data/live/notes/N1`이다. 서버의 `YOMORI_NOTES_DIR`와 같아야 한다
- `--server`는 서버에서 본 앱의 주소다(`YOMORI_SERVER`). 기본은 `http://127.0.0.1:8710`이다
- `--backup-dir`는 고치기 전의 파일을 두는 곳이다(`YOMORI_BACKUP_DIR`). 기본은 `~/.yomori-sync/backups`이고 돌릴 때마다 날짜와 시각의 폴더가 생긴다. 옵시디언 보관함(`.obsidian`이 있는 폴더) 안이면 시작하지 않는다
- `--dry-run`은 아무것도 쓰지 않는다. 노트도, 백업도, 서버도. 무엇을 고칠지, 파일을 몇 개 보낼지, 서버에서 무엇이 지워질지 보여 준다. 처음 돌릴 때와 폴더를 바꿨을 때는 이것부터 돌린다
- `--allow-delete`는 서버에서 파일을 5개보다 많이 지우거나 서버의 폴더가 통째로 사라지는데도 보낼 때 준다. 없으면 아무것도 쓰기 전에 멈춘다. `--dry-run`으로 지워질 파일을 먼저 본다
- `--local`은 ssh 없이 이 기기를 서버로 쓴다. 서버와 같은 기기에서 돌려 볼 때 쓴다
- 막히면 `멈췄다:` 줄에 무엇이 왜 안 됐는지, `다음에 할 일:` 줄에 할 일을 보여 주고 2로 끝난다. 옵시디언 폴더를 읽을 수 없으면 macOS의 "전체 디스크 접근 권한"에서 터미널 앱을 켠다. 서버의 노트 폴더에 쓸 수 없으면 쓰기 전에 멈추고 아무것도 바꾸지 않는다

지키는 것
- 노트는 승인한 고침의 그 줄만 고친다. 그 줄이 승인할 때와 글자까지 같을 때만 고친다. 다르면 건드리지 않고 "적용 못 함"으로 알리고, 명령은 1로 끝난다. 노트를 보내고 넣는 일은 그래도 한다
- 줄의 다른 칸, 줄 끝의 공백과 줄바꿈의 꼴, 파일의 나머지는 한 바이트도 바꾸지 않는다. 파일 이름도 바꾸지 않는다. 파일을 새로 만들어 바꿔치지 않고 그 자리에 쓴다
- 고칠 파일을 옵시디언에서 편집하는 중에는 돌리지 않는다. 옵시디언이 쥐고 있던 옛 글로 다시 덮을 수 있다. 확인해 보지 못한 것이다
- 물었을 때 `y`가 아니면 고치지 않는다. 고침은 서버에 남아 다음에 다시 묻는다
- 서버의 노트 폴더는 보낸 것과 같게 맞춘다. 보낸 것에 없는 파일은 지운다. 그 폴더 안에서만 지우고, 카드 파일이 없는 폴더에는 받지 않는다. 점으로 시작하는 파일(`.obsidian`, `.DS_Store`)은 보내지 않는다
- 지울 파일이 5개보다 많거나 서버의 폴더가 통째로 사라지면 `--allow-delete` 없이는 멈춘다. 서버 쪽은 미리 본 것보다 많이 지우게 되면 아무것도 바꾸지 않는다
- 서버의 파일 이름은 합친 꼴(NFC)이다. Mac의 이름이 풀어 쓴 꼴이어도 맞춰서 보낸다

옵시디언과 서버의 폴더 모양
- 옵시디언의 `Study/N1`에는 카드 파일이 든 폴더(`한자카드/`), `notes/`, `언어지식/`이 나란히 있다. 서버의 노트 폴더는 카드 파일이 맨 위에 있다
- 카드 파일(`0001~0008.md`)이 바로 든 아래 폴더를 찾는다. 이름은 보지 않는다. 그런 폴더가 둘 이상이면 멈춘다
- 카드 폴더의 내용(`_분류.md`와 그 밖의 파일도)은 서버의 맨 위로, `notes/`, `언어지식/문법/`, `어휘/`, `표현/`은 같은 이름의 자리로 보낸다
- 그 밖의 파일(`언어지식/一回目問題.md` 등)은 넣기가 읽지 않아서 보내지 않는다. "보내지 않는 파일"로 보여 준다. 옵시디언에서는 건드리지 않는다
- 카드 파일이 `--vault`에 바로 있으면(옛 모양) 폴더를 통째로 같은 모양으로 보낸다
- 고침은 옵시디언의 실제 자리(`한자카드/0001~0008.md`, `언어지식/문법/테마별 문법 정리.md`)에 적용하고, 고칠 줄을 그 자리로 보여 주고, 백업도 그 자리 그대로 둔다
- iCloud가 아직 내려받지 않은 노트가 있으면 멈춘다. Finder에서 `Study/N1`을 우클릭해 "지금 다운로드"를 누른 뒤 다시 돌린다

실제 옵시디언에 처음 돌리기 전에는 폴더의 사본으로 돌려 본다. 옵시디언 폴더를 다른 곳에 복사해 `--vault`로 주고, 서버 쪽은 실제 단어장이 아닌 것을 가리키게 한다(`--remote-notes`, `--server`).

```bash
cp -R ~/Obsidian/Study/N1 /tmp/N1-copy
```

```bash
python3 tools/yomori-sync --vault /tmp/N1-copy --ssh ubuntu --remote-notes /srv/yomori-data/verify/notes/N1 --server http://127.0.0.1:8760 --dry-run
```

고친 것을 되돌리려면 백업 폴더의 파일을 옵시디언 폴더의 같은 자리에 덮어쓴다. 데이터베이스는 되돌아가지 않는다.

## 화면

`web/`에 있다(React, Vite, TypeScript). `node`와 `npm`은 로그인 셸에서 잡힌다. 서버를 먼저 띄운 뒤 `web/`에서 실행한다.

```bash
npm install
npm run dev
npm run build
npm test
```

- `npm run dev`는 개발 서버다. 파일을 고치면 화면이 따라 바뀐다. 실제 단어장의 화면은 빌드한 것을 서비스로 띄운다. 아래 "띄워 두기"에 있다
- `npm run dev`가 화면을 [127.0.0.1:8711](http://127.0.0.1:8711/)에 연다. `/api`와 `/admin`은 서버(`YOMORI_HOST`, `YOMORI_PORT`. 기본 `127.0.0.1:8710`)로 넘긴다. 서버의 포트를 바꿨으면 화면을 띄울 때도 같은 값을 준다.
- `YOMORI_WEB_HOST`의 기본은 `127.0.0.1`이고 `YOMORI_WEB_PORT`의 기본은 `8711`이다. 아이패드에서 보려면 `YOMORI_WEB_HOST`에 이 기기의 Tailscale 주소를 준다. `0.0.0.0`에 열지 않는다. 서버는 `127.0.0.1`에 그대로 두어도 된다.
- 지나온 길, 바둑판의 칸 크기, 마지막에 쓰던 고르는 화면은 브라우저에 저장된다.
- 메뉴의 "확인"은 검사가 남긴 고칠 후보의 목록이다. 줄마다 "고침"이나 "맞음"을 누른다. "고침"은 데이터베이스를 바로 고치고, 노트에는 Mac에서 `tools/yomori-sync`를 돌릴 때 들어간다.
- 새 화면(검색, 카테고리, 메모, 단어 추가)은 `web/src/registry.tsx`에 등록한다. 방법은 그 파일 맨 위에 있다.

### 예시 자료로 보기

노트를 넣기 전에 화면을 볼 때 쓴다. 손으로 만든 작은 자료(한자 123, 단어 31)를 빈 단어장에 넣는다. 단어장에 한자나 단어가 있으면 넣지 않는다. 실제 단어장과 섞이지 않게 데이터 폴더를 따로 준다. `server/`에서 실행한다.

```bash
export YOMORI_DATA_DIR=../data/sample
.venv/bin/alembic upgrade head
.venv/bin/python -m yomori.sample
.venv/bin/python -m yomori
```

## 띄워 두기

실제 단어장의 서버, 작업꾼, 화면은 사용자 단위의 systemd 서비스 셋으로 띄워 둔다. 기기가 켜지면 로그인하지 않아도 뜨고(이 기기의 `znu`는 `Linger=yes`다) 죽으면 다시 뜬다. sudo를 쓰지 않는다. 단위 파일의 본은 `deploy/`에 있고 명령은 `tools/yomori-service` 하나다.

| 단위 | 띄우는 것 | 죽으면 |
| --- | --- | --- |
| `yomori-server` | `server/`에서 `.venv/bin/python -m yomori` | 3초 뒤에 다시 뜬다 |
| `yomori-worker` | `server/`에서 `.venv/bin/python -m yomori.worker`. 하나만 뜬다 | 10초 뒤에 다시 뜬다. 스스로 내려간 것(Hermes가 잇달아 세 번 안 됐을 때)은 다시 뜨지 않는다 |
| `yomori-web` | `web/`에서 빌드한 것(`web/dist`)을 `vite preview`로. `/api`와 `/admin`은 서버로 넘긴다 | 5초 뒤에 다시 뜬다. 켜진 직후 Tailscale 주소가 아직 없을 때도 열릴 때까지 다시 뜬다 |

경로와 주소는 단위 파일에 없고 환경 파일 `~/.config/yomori/env`(git 밖)에서 읽는다. 본은 `deploy/env.example`이고 실제 단어장의 값이 적혀 있다. `node`, `npm`, `hermes`의 자리도 여기의 `PATH`로 준다. 사용자 서비스에는 로그인 셸의 `PATH`가 들어오지 않는다.

### 처음 놓기

저장소 루트(`YOMORI_ROOT`에 적은 체크아웃)에서 한다. 가상 환경과 `web/node_modules`는 위의 "서버"와 "화면"대로 만들어 둔다.

```bash
mkdir -p ~/.config/yomori && cp deploy/env.example ~/.config/yomori/env
```

```bash
tools/yomori-service install
```

```bash
tools/yomori-service deploy
```

- `install`은 단위 파일 셋을 `~/.config/systemd/user/`에 놓고 켜질 때 뜨게 한다. 띄우지는 않는다. 단위 파일을 고친 뒤에도 이것을 다시 돌린다
- 처음 띄우는 것도 `deploy`다. 화면은 빌드한 것이 있어야 뜬다
- 손으로 띄운 서버, 작업꾼, 화면이 있으면 먼저 내린다. 서버나 화면이 같은 포트에 떠 있으면 `deploy`는 시작하지 않는다. 손으로 띄운 작업꾼은 `deploy`가 알아채지 못한다. 내리지 않으면 작업꾼이 둘이 된다

### 올리기

main에 머지한 것은 올려야 쓰는 것에 들어간다.

```bash
tools/yomori-service deploy
```

차례로 한다.

1. 준비 보기. 단위 파일, 가상 환경, `node_modules`, 단어장이 있는지
2. 서버의 코드 읽어 보기(`import yomori.main`). 서버가 떠 있는 채로 한다
3. 화면 빌드. 서버가 떠 있는 채로 한다. 여기까지는 안 되면 아무것도 멈추지 않고 끝난다
4. 작업꾼과 서버 멈추기. 작업꾼은 하던 작업을 끝내고 내려간다. 길면 몇 분을 기다린다
5. 단어장 백업. `YOMORI_DATA_DIR` 아래 `backups/yomori-날짜-시각.sqlite3`. 열 개만 남긴다. 백업이 안 되면 더 가지 않는다
6. `alembic upgrade head`. 안 되면 단어장을 방금의 백업으로 되돌리고, 멈춘 것은 `backups/failed-날짜-시각.sqlite3`로 치워 둔다
7. 화면 바꾸기. 화면을 멈추고 `web/dist`를 새로 빌드한 것으로 바꾼다
8. 띄우기. 서버와 화면을 띄우고, 서버가 답하면 작업꾼을 띄운다
9. 살아 있는지 보기. 서버와 화면이 답하는지, 화면이 `/api`를 넘기는지, 단위 셋이 떠 있는지

- 4부터는 무엇으로 멈추든(실패, Ctrl-C, ssh가 끊김) 셋을 다시 띄우고 끝난다. 멈춘 자리를 알리고 0이 아닌 값으로 끝난다
- 마이그레이션이 안 돼 되돌린 뒤에 뜨는 것은 새 코드와 옛 단어장이다. 새 열을 쓰는 화면은 오류가 난다. 마이그레이션을 고쳐 다시 올릴 때까지 그렇다
- 의존성이 바뀐 머지면 올리기 전에 `server/.venv/bin/pip install -e 'server[dev]'`와 `web/`의 `npm install`을 먼저 한다. `deploy`는 설치하지 않는다
- 머지하고 올리기 전에 서버나 작업꾼이 다시 뜨면(죽었거나 기기가 꺼졌다 켜졌을 때) 새 코드가 옛 단어장으로 뜬다. 화면은 올릴 때까지 옛것이다. 머지하면 곧 올린다
- 백업은 `yomori.sqlite3`만 한다. 사전(`jmdict.sqlite3`)과 노트는 하지 않는다

### 보기, 끄고 켜기

```bash
tools/yomori-service status
journalctl --user -u yomori-server -n 50
journalctl --user -u yomori-worker -f
systemctl --user restart yomori-worker
systemctl --user stop yomori-worker yomori-web yomori-server
systemctl --user start yomori-server yomori-web yomori-worker
```

- 로그는 파일로 남기지 않는다. `journalctl --user`로 본다
- `status`에서 `yomori-worker`가 `inactive`이면 스스로 내려간 것이다. 로그에서 까닭을 보고 `systemctl --user start yomori-worker`로 띄운다. 그동안 화면에서 넣은 단어는 "처리 중"으로 기다린다
- 작업꾼을 멈추거나 다시 띄우면 하던 Hermes 호출이 끝날 때까지 기다린다. 기기를 끄거나 다시 켤 때는 기다리지 않고 죽는다. 하던 작업은 서버가 10분 뒤에 되돌려 다시 나간다
- 환경 파일을 고쳤으면 그 단위를 다시 띄운다
- 서비스로 띄운 뒤에는 이름의 무늬로 프로세스를 죽이지 않는다(`pkill -f`). 작업꾼이 SIGTERM을 받으면 0으로 끝나 다시 뜨지 않는다

### 백업으로 되돌리기

올린 뒤에 단어장을 그 전으로 되돌릴 때 쓴다. 지금의 단어장은 덮어써진다. 남기려면 먼저 다른 이름으로 베껴 둔다. 서버를 멈춘 채로 덮어쓰고, `deploy`로 띄운다(백업이 옛 꼴이면 마이그레이션이 다시 돈다).

```bash
systemctl --user stop yomori-worker yomori-server
```

```bash
cp "$YOMORI_DATA_DIR/backups/yomori-날짜-시각.sqlite3" "$YOMORI_DATA_DIR/yomori.sqlite3"
```

```bash
tools/yomori-service deploy
```

### 지우기

```bash
tools/yomori-service uninstall
```

셋을 멈추고 단위 파일을 지운다. 환경 파일, 단어장, 백업은 남는다.

### 시험해 보기

`--name`을 주면 단위와 환경 파일의 이름 끝에 붙는다(`yomori-server-test.service`, `~/.config/yomori/env-test`). 실제 것과 따로 놓고 돌려 볼 수 있다. 환경 파일에 다른 포트와 단어장의 사본을 적고, `YOMORI_ROOT`에는 명령을 돌리는 체크아웃을 적는다. 작업꾼이 실제 Hermes를 부르지 않게 `YOMORI_HERMES_BIN`도 바꾼다.

```bash
tools/yomori-service install --name test
tools/yomori-service deploy --name test
tools/yomori-service status --name test
tools/yomori-service uninstall --name test
```

명령은 자기가 든 체크아웃이 띄운 것만 다룬다. 환경 파일의 `YOMORI_ROOT`가 다른 곳이면 하지 않는다. 환경 파일이 있는 동안에는 다른 worktree에서 `--name` 없이 돌려도 실제 것을 건드리지 않는다.

JMdict/EDICT는 Electronic Dictionary Research and Development Group(EDRDG)의 자료이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다. JSON은 [scriptin/jmdict-simplified](https://github.com/scriptin/jmdict-simplified)에서 받는다. [EDRDG 라이선스](https://www.edrdg.org/edrdg/licence.html)

[KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project)도 EDRDG의 자료이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다. JSON은 같은 곳(scriptin/jmdict-simplified)에서 받는다. [저작권과 사용 허락](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project#Copyright_and_Permissions)

한자의 부품은 [KanjiVG](https://kanjivg.tagaini.net/)의 자료이며 Ulrich Apel이 저작권을 가지고 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)에 따라 사용한다. 릴리스는 [KanjiVG/kanjivg](https://github.com/KanjiVG/kanjivg/releases)에서 받는다.

형태가 비슷한 한자는 두 곳의 자료를 쓴다. 사람이 고른 닮은 한자(`lookalikes.txt`)는 Uros O.의 [Kanjium](https://github.com/mifunetoshiro/kanjium)의 것이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다. 한자 카드의 닮은 한자와 획·부품으로 잰 닮은 정도는 Lars Yencken의 [Kanji confusion](https://lars.yencken.org/datasets/kanji-confusion/) 자료이며 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)에 따라 사용한다. Yencken, Lars (2010) *Orthographic support for passing the reading hurdle in Japanese*. PhD Thesis, University of Melbourne.

소리가 비슷한 한자의 음부와 상용 음독은 Uros O.의 [Kanjium](https://github.com/mifunetoshiro/kanjium)의 `kanjidict.txt`이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다. "The pitch accent notation, verb particle data, phonetics, homonyms and other additions or modifications to EDICT, KANJIDIC or KRADFILE were provided by Uros O. through his free database." 음부가 적혀 있지 않은 한자는 KanjiVG의 부품과 KANJIDIC2의 음독으로 코드가 고른다.
