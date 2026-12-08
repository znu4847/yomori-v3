# yomori-v3

손으로 옮겨 적은 일본어 한자 카드 노트를 넣으면, 에이전트가 사전과 단어장 도구를 스스로 골라 쓰며 오타를 찾고, 단어를 잇고, 예문을 붙이는 학습 단어장이다. AX School 과제("에이전트 활용 방안 개선")로 만들었다.

## 무엇인가

yomori-v3은 yomori-v2의 코드를 이어 쓴다. v2의 에이전트는 판단만 했다. 사전 찾기, 한자 연결, 관련어 후보 찾기는 코드가 먼저 해서 입력에 담아 넘기고, Hermes Agent는 한 번 불려 JSON을 돌려줬다. v3은 같은 일을 Hermes Agent가 MCP 도구를 직접 골라 쓰며 하게 바꾸고, 그것이 실제로 나아졌는지 같은 카드로 비교한다.

방식은 셋이다. 노트를 넣을 때 고른다.

| 방식 | 하는 일 |
| --- | --- |
| v2 (기준) | 코드가 미리 찾아 차려 주고 에이전트는 판단만 한다 |
| A. 작업마다 도구 | v2의 작업 큐를 그대로 두고, `check_words`(오타 찾기), `relate`(관련어), `example`(예문) 작업 안에서 에이전트가 읽기 도구를 부른다. 순서는 코드가 정한다 |
| B. 카드 한 장에 에이전트 하나 | `card_agent` 작업 하나가 카드 한 장을 처음부터 끝까지 맡는다. 읽기 도구에 더해 쓰기 도구로 결과를 직접 올린다. 순서는 에이전트가 정한다 |

도구는 MCP 서버 하나(`python -m yomori.mcp`)가 준다. 도구는 서버의 `/api/tools/*`를 부를 뿐이고 데이터베이스를 직접 건드리지 않는다.

- 읽기 도구: `lookup_word`(사전의 읽기, 품사, 뜻), `lookup_kanji`(한자의 음과 훈), `find_related`(관련어 후보와 단어장의 뜻), `check_example`(예문 검사)
- 쓰기 도구(B만): `read_card`, `propose_fix`(고칠 후보), `set_reading_type`(음독·훈독), `add_relation`(관련어), `add_example`(예문). 서버는 `card_agent` 작업에서 부른 것만 받는다

범위는 한자 카드의 단어다. 문법 노트, 퀴즈, 추천 같은 v2의 다른 기능은 v2 그대로 두었고, OCR은 하지 않는다.

- 기획안: [docs/plan.md](docs/plan.md)
- 설계: [docs/design.md](docs/design.md)
- 구현 계획: [docs/superpowers/plans/2026-12-08-yomori-v3.md](docs/superpowers/plans/2026-12-08-yomori-v3.md)
- 비교 실험의 결과: [docs/experiment.md](docs/experiment.md)
- 노트의 형식: [specs/note-format.md](specs/note-format.md), 에이전트 페이지: [specs/screens/agent.md](specs/screens/agent.md), API: [specs/api.md](specs/api.md)
- v2를 서버에 띄워 쓰던 때의 안내: [docs/v2-guide.md](docs/v2-guide.md)

## 설치

Python 3.13, Node.js와 npm, Hermes Agent가 있어야 한다. 저장소 루트에서 한다.

```bash
python3.13 -m venv server/.venv
server/.venv/bin/pip install -e 'server[dev]'
```

데이터 폴더를 하나 정한다(git 밖). 단어장(`yomori.sqlite3`), 사전(`jmdict.sqlite3`), 사전 원본(`jmdict/`), 노트 폴더가 여기에 든다.

```bash
export YOMORI_DATA_DIR=~/yomori-v3-data/main
cd server && .venv/bin/alembic upgrade head && cd ..
tools/install-dictionaries ~/yomori-v3-data/main
```

`tools/install-dictionaries <데이터 폴더>`는 `server/.venv`의 파이썬으로 JMdict, KANJIDIC2, 한자 관계(구성 요소가 같은 한자, 형태가 비슷한 한자), 소리가 비슷한 한자를 차례로 받아(`yomori.*.download`) 넣는다(`yomori.*.load`). 받은 원본은 `<데이터 폴더>/jmdict/`, 사전은 `<데이터 폴더>/jmdict.sqlite3`이다. 마지막에 `勘案`을 찾아 보아 사전이 들었는지 확인한다. 인터넷에 닿아야 한다.

화면을 빌드한다.

```bash
cd web
npm install
npm run build
```

## Hermes 준비

v3의 도구를 쓰는 호출은 전용 프로필 `yomori`로 부른다. 기본 프로필은 건드리지 않는다.

```bash
hermes profile create yomori --clone --no-alias
hermes -p yomori config set tools.tool_search.enabled off
```

- `--clone`은 지금의 프로필에서 설정과 키를 베껴 온다. API 키와 공급자는 평소 Hermes에 넣던 대로 넣는다. 작업꾼은 `--provider openai-api`와 모델 `gpt-5.6-luna`(메모와 한자 음훈은 `gpt-5.6-terra`)로 부른다. 다른 공급자나 모델을 쓰려면 작업꾼에 `YOMORI_HERMES_PROVIDER`, `YOMORI_HERMES_MODEL`(가벼운 작업과 카드 에이전트), `YOMORI_HERMES_HEAVY_MODEL`(메모와 한자 음훈)을 준다. 비우면 위의 값이다
- `tools.tool_search.enabled`는 이 프로필에서만 끈다. 켜 두면 Hermes가 MCP 도구를 tool_search 다리를 거쳐 찾아 부르는데, 예문 작업 하나에 토큰이 약 190k 들었다. 끄고 도구를 바로 실으니 약 25.8k였다

MCP 서버를 방식마다 등록한다. 이름은 A가 `yomori-a`, B가 `yomori-b`이고, `YOMORI_SERVER`에 그 방식을 넣을 v3 서버의 주소를 준다. 묻는 것에 답하도록 `printf 'Y\n' |`를 앞에 붙인다.

```bash
printf 'Y\n' | hermes -p yomori mcp add yomori-a --command <저장소>/server/.venv/bin/python --env YOMORI_SERVER=http://127.0.0.1:<포트> --args -m yomori.mcp
printf 'Y\n' | hermes -p yomori mcp add yomori-b --command <저장소>/server/.venv/bin/python --env YOMORI_SERVER=http://127.0.0.1:<포트> --args -m yomori.mcp
```

- `<저장소>`는 이 체크아웃의 절대 경로, `<포트>`는 서버의 `YOMORI_PORT`다
- 다른 이름으로 등록했으면 작업꾼에 `YOMORI_MCP_SERVER=<이름>`을 준다. 작업꾼 하나는 등록 하나를 쓴다
- v2 방식의 작업은 MCP 없이 기본 프로필로 부른다

환경 변수의 본은 [deploy/env-v3.example](deploy/env-v3.example)이다. 베껴서(git 밖) 값을 바꾼다.

## 띄우기와 넣기

서버와 작업꾼에 같은 환경을 준다. 노트 폴더(`YOMORI_NOTES_DIR`, 기본은 데이터 폴더 아래 `notes/N1`)가 있어야 넣기를 받는다.

```bash
set -a; . ~/.config/yomori/env-v3; set +a
mkdir -p "$YOMORI_NOTES_DIR"
cd server
YOMORI_WEB_DIR=../web/dist .venv/bin/python -m yomori
```

다른 터미널에서 같은 환경으로 작업꾼을 띄운다. 큐의 작업을 하나씩 받아 Hermes를 부른다. Ctrl-C로 내리면 하던 작업은 끝내고 내려간다.

```bash
cd server
.venv/bin/python -m yomori.worker
```

`YOMORI_WEB_DIR`를 주면 서버가 빌드한 화면도 준다. 브라우저에서 `http://127.0.0.1:<포트>/?view=agent`를 연다. 화면을 고치며 볼 때는 `web/`에서 `npm run dev`로 띄우고 `http://127.0.0.1:8711/?view=agent`를 연다(`/api`는 `YOMORI_PORT`의 서버로 넘긴다).

에이전트 페이지에서 하는 것
- 가져오기: 카드 파일(`.md`나 `.txt`, UTF-8) 하나를 고르고 방식(v2, A, B)과 모델(비우면 기본값), 메모를 적어 넣는다. 파일에 `## 한자 뜻`으로 시작하는 카드가 하나는 있어야 한다. 파일은 노트 폴더에 놓이고 넣기가 시작된다(`POST /api/imports/upload`). 앞 넣기의 작업이 남아 있으면 새 넣기를 받지 않는다
- 비교: 넣기마다 방식, 모델, 프롬프트 버전, 카드 수, 토큰, 걸린 시간, 도구 호출과 거절된 호출, 고칠 후보, 예문과 거절된 예문, 관련어, 판정한 성공률, 메모를 한 표로 본다(`GET /api/experiment/runs`). 끝남은 예문 같은 뒤에서 도는 작업까지 모두 끝난 것이다
- 판정: 넣기를 골라 표본을 보고 줄마다 "맞음", "애매", "틀림"을 누른다. 성공률은 맞음 / (맞음 + 틀림)이고 애매는 따로 센다. 고칠 후보는 전부, 관련어와 예문은 넣기마다 무작위 10개다(`GET /api/experiment/runs/{id}/sample`, `POST /api/experiment/judgments`)

토큰은 단어장마다 하루치를 센다. `YOMORI_TOKEN_PAUSE_AT`에 닿으면 큐가 멈추고 `YOMORI_TOKEN_LIMIT`이 하루 한도다.

## 비교 실험

같은 카드 노트를 방식마다 빈 단어장에 따로 넣고 숫자를 모으는 것은 `tools/experiment`가 한다. 결과를 시각 구간으로 가르므로 방식마다 서버와 단어장을 따로 둔다.

| 명령 | 하는 일 |
| --- | --- |
| `tools/experiment mcp` | 실험 서버를 가리키는 MCP 등록 명령(`yomori-exp-a`, `yomori-exp-b`)을 보여 준다. 실행하지 않는다 |
| `tools/experiment setup <카드 노트...>` | `exp-v2`, `exp-A`, `exp-B`에 빈 단어장(마이그레이션), 사전 사본, 노트 사본을 만든다 |
| `tools/experiment start` | 방식마다 서버(빌드한 화면도 준다)와 작업꾼을 띄운다 |
| `tools/experiment import` | 방식마다 넣기를 하나 시작한다 |
| `tools/experiment status` | 방식마다 남은 작업 |
| `tools/experiment report` | 세 서버의 숫자를 [docs/experiment.md](docs/experiment.md)의 표로 모은다 |
| `tools/experiment stop` | 이 명령이 띄운 것만 내린다 |

- 서버는 127.0.0.1의 8751(v2), 8752(A), 8753(B)이다. 데이터는 `YOMORI_EXP_ROOT`(기본 `~/dev/yomori-v3-data`) 아래이고 git 밖이다
- 토큰은 단어장마다 센다. 멈춤 선은 v2 1M, A 1M, B 2M이고(B는 카드 한 장에 약 52k를 쓴다), 하루 한도는 3M이다
- 먼저 `tools/install-dictionaries <YOMORI_EXP_ROOT>`로 사전을 실험 폴더 맨 위에 넣고 `web/`에서 `npm run build`를 해 둔다. `setup`이 사전을 방식마다 베낀다. 카드 노트는 숫자로 시작하는 `.md`여야 한다
- 판정은 각 서버의 `?view=agent`에서 한다. 판정한 뒤 `report`를 다시 돌린다
- 실험에 쓴 카드 노트는 내가 책을 보고 옮겨 적은 것이라 저장소에 넣지 않았다. 자기 카드 노트로 돌린다. 형식은 [specs/note-format.md](specs/note-format.md)에 있다

## 실험실

넣기마다 새 단어장, 자기 서버, 자기 작업꾼으로 방식(v2, A, B)과 모델을 골라 돌린다. 모든 넣기는 허브의 한 페이지에서 견주고 판정한다.
넣기의 모델은 서버가 작업과 함께 작업꾼에게 준다. 작업꾼의 환경 변수보다 앞선다.

| 명령 | 하는 일 |
| --- | --- |
| `tools/experiment lab mcp` | 넣기마다의 서버를 가리키는 MCP 등록 명령(`yomori-lab-8771`~`yomori-lab-8780`)을 보여 준다. 실행하지 않는다 |
| `tools/experiment lab setup` | 허브의 폴더 `lab`(빈 단어장, 사전 사본)과 피어 파일을 만든다. 있으면 마이그레이션과 피어 파일만 한다 |
| `tools/experiment lab start` | 허브(127.0.0.1:8761)만 띄운다. 작업꾼은 없다 |
| `tools/experiment lab new --mode B [--model M] [--provider P] [--memo T] <노트...>` | `lab/run-<n>`에 새 단어장을 만들고 8771부터 빈 포트에 서버, 작업꾼, 넣기를 시작한다 |
| `tools/experiment lab status` | 허브와 넣기마다 한 줄 |
| `tools/experiment lab stop [--run n]` | 넣기 하나, 또는 허브까지 모두 내린다. 단어장은 남는다 |
| `tools/experiment lab restart` | 재부팅 뒤에. 허브와 넣기마다의 서버를 다시 띄운다(작업꾼 없음) |

- 페이지는 `http://127.0.0.1:8761/?view=lab`이다. 피어 파일(`lab/peers.json`)의 서버들(실험 #1의 8751~8753, 허브, 넣기마다의 서버)의 넣기를 한 표로 보이고, 고른 넣기를 판정한다. 꺼진 서버는 "꺼짐" 한 줄이다
- 넣기마다 단어장이 따로라 같은 카드를 방식이나 모델을 바꿔 몇 번이고 다시 넣는다. 넣기끼리 결과가 섞이지 않는다
- 로컬 모델: `--provider yomori-gemma`는 프로필 `yomori`의 `providers:`에 적어 둔 OpenAI 호환 주소(로컬 Ollama, `http://127.0.0.1:11500/v1`)다. 이 공급자로 부르면 도구를 쓰지 않는 v2 작업도 프로필 `yomori`로 부른다. 기본 프로필에는 이 공급자가 없다. 자세한 것은 [docs/experiment.md](docs/experiment.md)의 "로컬 모델"
- 작업꾼은 할 것이 없으면 내려가고 서버는 판정을 위해 남는다. 토큰 멈춤 선은 넣기마다 3M이다
- 포트는 8771~8780의 열 자리다. 떠 있는 서버가 열 자리를 다 쥐면 `lab new`가 멈춘다. 판정을 마친 넣기를 `lab stop --run n`으로 내리면 그 자리를 다시 쓴다. 새 넣기는 내려가 있는 넣기의 포트를 먼저 피하고, 다른 자리가 없을 때만 가져온다. 포트를 넘긴 넣기는 허브의 표에서 빠지고 `lab restart`가 새 포트를 준다
- `tools/experiment report`가 허브의 표를 [docs/experiment.md](docs/experiment.md)에 모은다(메모는 옮기지 않는다)

## 시험

```bash
cd server && .venv/bin/python -m pytest -q
cd web && npm test
```

## 지키는 것

- 서버와 화면은 `127.0.0.1`에만 붙인다. `0.0.0.0`에 열지 않는다
- 학습 데이터, 사전, SQLite 파일, 노트는 git에 넣지 않는다. 데이터 폴더는 저장소 밖에 둔다
- API 키와 Hermes 설정은 Hermes의 프로필에 두고 저장소에 넣지 않는다

## 라이선스와 출처

사전 자료는 저장소에 들어 있지 않다. `tools/install-dictionaries`가 아래 곳에서 받아 데이터 폴더에 넣는다.

- JMdict/EDICT와 [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project): Electronic Dictionary Research and Development Group(EDRDG)의 자료이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다([EDRDG 라이선스](https://www.edrdg.org/edrdg/licence.html)). JSON은 [scriptin/jmdict-simplified](https://github.com/scriptin/jmdict-simplified)의 릴리스에서 받는다
- 한자의 부품: [KanjiVG](https://kanjivg.tagaini.net/)(Ulrich Apel, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)). [KanjiVG/kanjivg](https://github.com/KanjiVG/kanjivg/releases)의 릴리스에서 받는다
- 형태가 비슷한 한자: Uros O.의 [Kanjium](https://github.com/mifunetoshiro/kanjium)의 `lookalikes.txt`([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/))와 Lars Yencken의 [Kanji confusion](https://lars.yencken.org/datasets/kanji-confusion/) 자료([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). Yencken, Lars (2010) *Orthographic support for passing the reading hurdle in Japanese*. PhD Thesis, University of Melbourne.
- 소리가 비슷한 한자의 음부와 상용 음독: Kanjium의 `kanjidict.txt`([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)). 음부가 적혀 있지 않은 한자는 KanjiVG의 부품과 KANJIDIC2의 음독으로 코드가 고른다. "The pitch accent notation, verb particle data, phonetics, homonyms and other additions or modifications to EDICT, KANJIDIC or KRADFILE were provided by Uros O. through his free database."
