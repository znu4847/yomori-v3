# yomori-v3

yomori(よもり)는 読む(yomu, 읽다)와 森(mori, 숲)을 합친 이름으로, "읽기의 숲"이라는 뜻이다.

일본어를 공부하며 적은 노트를 넣으면, 에이전트가 사전과 단어장 도구를 스스로 골라 쓰며 오타를 찾고, 단어를 잇고, 예문을 붙이는 학습 단어장이다. AX School 과제("에이전트 활용 방안 개선")로 만들었다.

## 누구를 위한 에이전트이고, 어떤 업무를 대신하나

**누구를 위한 것인가.** 일본어를 공부하며 자기 단어장이 필요한 사람을 위한 에이전트다. 공부하며 노트에 적은 한자와 단어를 넣으면, 에이전트가 검사하고 서로 잇고 예문을 붙여 단어장으로 만든다. 처음에는 내가 쓰려고 만들었다. 누구나 받아서 자기 노트와 자기 API 키로 쓸 수 있고, 설치 하나를 한 사람이 쓴다. 지금 넣기 화면은 한자 카드 형식의 노트만 받는다([samples/](samples/README.md) 참고). 단어, 후리가나, 뜻만 적은 노트는 아래 "아직 안 되는 것"에 있다.

**대신하는 업무.** 노트를 검사하고, 서로 잇고, 단어장에 넣는 일이다.
- 검사: 학습자가 적은 읽기와 뜻을 사전과 견주어, 어긋난 곳을 사전의 값과 이유가 붙은 "고칠 후보"로 올린다. 값을 직접 바꾸지 않는다. 고칠지는 학습자가 확인 화면에서 정한다
- 잇기: 한자와 단어, 단어와 단어(동의어, 유의어, 반의어)를 이유와 함께 잇는다. 손으로 하기에는 시간이 많이 드는 일이다
- 예문: 단어마다 예문을 세 개까지 쓰고, 올리기 전에 도구로 스스로 검사한다

**공개 데모(읽기 전용)**: https://yomori-demo.tail39fcf5.ts.net — 구체 메뉴의 "관리" > 노트 넣기에서 넣기를 열면 에이전트가 부른 도구와 그 입력·출력을 볼 수 있다.

노트를 적는 것은 그 자체가 공부라서 학습자가 한다. 에이전트는 Hermes Agent이고, 사전과 단어장을 MCP 도구로 직접 찾아 쓴다. 자세한 것은 [기획안](docs/plan.md)에 있다.

## 진행 상황

### 되는 것

- 노트 넣기: 화면(메뉴의 "노트 넣기", `?view=agent`)에서 카드 파일을 고르고 방식(v2, A, B)과 모델을 정해 넣는다. 작업꾼이 큐의 작업마다 Hermes를 부른다
- MCP 도구 서버: 읽기 도구 5개와 B와 C의 에이전트만 쓰는 도구 9개. Hermes의 `yomori` 전용 프로필에만 등록한다
- 워크플로 + 에이전트(A)와 에이전트 주도가 끝까지 돈다. 에이전트 주도는 노트의 형식에 따라 에이전트 주도 · 카드(B, 한자 카드)나 에이전트 주도 · 단어(C, 어휘·표현 노트)로 간다
- 비교 실험: 같은 노트 3개(한자 카드 20장)를 v2, A, B로 넣고 판정했다. 판정한 것은 세 방식 모두 전부 맞음이었다. 도구를 쓰는 방식이 고칠 후보를 더 찾았고(v2 2개, A 5개, B 7개), 서버가 거절한 예문은 줄었다(v2 3개, A 1개, B 0개). 숫자는 [기획안 섹션 5](docs/plan.md)와 [비교 실험](docs/experiment.md)에 있다
- 결과 보기: 구체 단어장에서 한자와 단어의 상세(이어진 한자, 예문, 관련어), 되돌아보기(지나온 길의 그래프), 확인(고칠 후보에 "고침"이나 "맞음"), 넣기마다의 비교 표와 판정(맞음, 애매, 틀림), 실험실(방식과 모델을 바꿔 같은 노트를 다시 넣고 한 표로 견주기)
- 시험: 서버 807개, 화면 292개가 통과한다

### 아직 안 되는 것

- 비용 기준을 못 맞췄다. 카드 한 장의 토큰이 A는 v2의 3.5배, B는 9.7배다(기준은 2배). 돈으로는 1.5배, 2.3배다. 도구 호출의 67%가 예문 검사와 넣기라서, 예문 여럿을 한 번에 검사하고 넣는 도구로 줄이려 한다
- A의 예문 작업이 가끔 멈춘다. 예문을 모두 검사한 뒤 답을 내지 않다가 10분 제한에 걸린다. 원인은 아직 모른다
- 판정에 걸리는 시간을 재지 못했다
- 로컬 모델(Gemma 4 12B)로는 품질이 모자랐다. 답의 형식이 자주 깨지고, 고칠 후보에 틀린 것이 많았다
- 동의어에는 쓰임의 차이를 설명하지 않는다(예 牛舎와 牛小屋)
- 단어, 후리가나, 뜻만 적은 노트(`急きょ きゅうきょ 급히` 같은 줄)를 넣기 화면에서 받지 않는다. 서버는 노트 폴더의 `어휘/`에 둔 이런 노트를 읽어 단어장에 넣고 v2식 작업(오타 검사 등)을 돌리지만, 화면의 올리기는 한자 카드가 없는 파일을 거절한다. 관리 화면의 넣기에서 에이전트 주도를 고르면 이런 노트는 에이전트 주도 · 단어(C)가 맡는다(한자마다 `kanji_agent`, 단어 다섯 개 묶음마다 `word_agent`). 다만 한자마다 에이전트를 하나씩 부르는 값이 크다. 단어 20개 노트에서 토큰이 v2의 22배였고 넣은 한자 뜻은 v2와 같았다([비교 실험](docs/experiment.md)의 "어휘 노트의 에이전트 주도 · 단어(C)")
- 손글씨 사진 인식, 로그인과 여러 사용자는 하지 않는다
- 공개 데모는 읽기 전용이다: https://yomori-demo.tail39fcf5.ts.net . 시험 노트를 넣은 단어장과 그 넣기의 에이전트 흐름(도구 호출, 인자, 결과)을 볼 수 있고, 넣기·판정·고침은 막혀 있다. 직접 노트를 넣으려면 받아서 자기 Hermes와 API 키로 돌린다(아래 "설치"와 "Hermes 준비"). 데모를 띄우는 법은 [deploy/demo/](deploy/demo/README.md)
- v2에서 가져온 퀴즈, 문법, 메모, 카테고리, 추천, 검색 같은 기능은 코드에서 지웠다. 데이터베이스 마이그레이션에는 그 표가 남아 있다

## 무엇인가

yomori-v3은 yomori-v2의 코드를 이어 쓴다. v2의 에이전트는 판단만 했다. 사전 찾기, 한자 연결, 관련어 후보 찾기는 코드가 먼저 해서 입력에 담아 넘기고, Hermes Agent는 한 번 불려 JSON을 돌려줬다. v3은 같은 일을 Hermes Agent가 MCP 도구를 직접 골라 쓰며 하게 바꾸고, 그것이 실제로 나아졌는지 같은 카드로 비교한다.

넣는 사람이 고르는 방식은 셋이다. 노트를 넣을 때 고른다. 화면과 문서에는 이름을 쓰고, 코드(`v2`, `A`, `B`, `C`)는 API와 데이터에 쓴다.

| 방식 | 코드 | 하는 일 |
| --- | --- | --- |
| 워크플로 (기준) | `v2` | 코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보낸다. 코드가 미리 찾아 차려 주고 모델은 도구 없이 판단만 한다 |
| 워크플로 + 에이전트 | `A` | 흐름은 코드가 정한다. v2의 작업 큐를 그대로 두고, `check_words`(오타 찾기), `relate`(관련어), `example`(예문) 작업 안에서 에이전트가 읽기 도구를 부른다. 순서는 코드가 정한다 |
| 에이전트 주도 | 요청의 `agent` | 흐름 없이 에이전트가 노트를 맡아 무엇을 찾고, 무엇을 수정 제안하고, 어떤 도구를 쓸지 스스로 정한다. 읽기 도구에 더해 쓰기 도구로 결과를 직접 올린다. 워크플로는 노트의 형식으로 정해진다(아래) |

에이전트 주도를 고르면 판별기(jev)가 가린 형식으로 워크플로가 정해진다. jev가 하는 일은 형식 판별이고, 형식에서 워크플로로 가는 길은 서버의 정해진 표(`server/yomori/routes.py`)다. 선을 넘지 못해 사람이 형식을 고른 넣기도 같다.

| 형식 | 워크플로 | 코드 | 하는 일 |
| --- | --- | --- | --- |
| 한자 카드 | 에이전트 주도 · 카드 | `B` | `card_agent` 작업 하나가 카드 한 장을 처음부터 끝까지 맡는다 |
| 어휘, 표현 | 에이전트 주도 · 단어 | `C` | 뜻이나 음훈이 빈 한자마다 `kanji_agent` 하나가 사전과 단어장을 보고 먼저 채우고, 그다음 단어 다섯 개 묶음마다 `word_agent` 하나가 검사, 읽기 종류, 관련어, 예문을 맡는다 |
| 학습 노트가 아님 | 거절 | | 넣지 않는다 |

- 넣기의 방식(`run.mode`)에는 정해진 워크플로(`B`나 `C`)가 적힌다. `agent`는 요청에만 있는 값이다. 사람이 형식을 고르기를 기다리는 동안은 "에이전트 주도(형식 대기)"이고, 형식을 고를 때 함께 정해진다
- B는 카드 전용, C는 단어 노트 전용이다. 다른 형식에 B나 C를 직접 고르면 서버가 거절한다(400 `mode_not_allowed`). 직접 고르기는 관리자의 실험용이고, 넣기 화면에서는 관리자에게만 보인다(관문의 `/auth/me`가 관리자라고 답하거나, 관문 없이 자기 컴퓨터에서 쓰는 설치)
- 노트 폴더 넣기(`POST /api/imports`)와 실험실은 `B`, `C`를 직접 받는다. 형식이 섞인 노트 폴더에서 표에 없는 항목(B의 어휘·표현, C의 한자 카드)은 워크플로 작업(v2의 길)으로 간다
- 워크플로 탭의 jev 칩 옆에 정해진 워크플로가 보인다(`jev · 어휘 0.97 → 에이전트 주도 · 단어`). 그 아래 한 줄에 올린 에이전트 작업의 수가 있다


도구는 MCP 서버 하나(`python -m yomori.mcp`)가 준다. 도구는 서버의 `/api/tools/*`를 부를 뿐이고 데이터베이스를 직접 건드리지 않는다.

- 읽기 도구: `lookup_word`(사전의 읽기, 품사, 뜻), `lookup_kanji`(한자의 음과 훈), `kanji_words`(단어장에서 그 한자가 쓰인 단어), `find_related`(관련어 후보와 단어장의 뜻), `check_example`(예문 검사)
- 단어를 보는 에이전트의 도구(에이전트 주도 · 카드(B)의 `card_agent`, 에이전트 주도 · 단어(C)의 `word_agent`): `read_card`, `read_words`, `propose_fix`(고칠 후보), `propose_example_fix`(표현의 예문에 고칠 후보), `set_reading_type`(음독·훈독), `add_relation`(관련어), `add_other`(후보에 없는 관련어, 단어장에 없으면 그 단어에 남긴다), `add_example`(예문). 카드의 에이전트는 그 카드의 단어에만, 단어 에이전트는 자기 묶음의 단어에만 올린다
- 한자 에이전트의 도구(에이전트 주도 · 단어(C)의 `kanji_agent`): `set_kanji_meaning`(한국어 훈과 음), `set_kanji_readings`(음과 훈). 자기 한자의 빈칸만 채운다. 뜻이 이미 있으면 서버가 그대로 두고 고칠 후보로 올리고, 내가 고친 값은 건드리지 않는다. 음훈은 카드가 없는 한자에만, 한자 사전의 후보에 있는 것만 받는다. 상용한자의 음훈은 상용한자표에서 코드가 채운다
- 서버는 도구마다 그것을 쓰는 종류의 작업에서 부른 것만 받고(다른 작업이면 403), 작업마다 도구 호출 수에 위를 둔다(`kanji_agent` 12번, `word_agent`는 단어마다 15번에 10번을 더한 수, `card_agent` 150번, 그 밖은 60번)

범위는 한자 카드와 어휘·표현 노트의 단어다. 문법 노트, 퀴즈, 추천 같은 v2의 다른 기능은 이 저장소에서 지웠고, OCR은 하지 않는다.

- 기획안: [docs/plan.md](docs/plan.md)
- 설계: [docs/design.md](docs/design.md)
- 구현 계획: [docs/superpowers/plans/2026-12-08-yomori-v3.md](docs/superpowers/plans/2026-12-08-yomori-v3.md)
- 비교 실험의 결과: [docs/experiment.md](docs/experiment.md)
- 명세(화면, API, 데이터, 작업 흐름, 지시문, 노트 형식)는 만든 사람의 노트에 있고 이 저장소에는 두지 않는다. 노트의 형식은 [samples/](samples/README.md)의 노트가 예다

## 폴더 구조

```
yomori-v3/
├── server/            서버, 작업꾼, MCP 서버 (Python, FastAPI, SQLite)
│   ├── yomori/
│   │   ├── main.py        API 서버
│   │   ├── worker.py      작업꾼. 작업 큐에서 하나씩 꺼내 Hermes를 CLI로 부른다
│   │   ├── mcp/           MCP 서버. 에이전트가 쓰는 도구를 준다
│   │   ├── agent/         작업 종류(card_agent, kanji_agent, word_agent, example 등)와 프롬프트, 작업 큐, 토큰 기록
│   │   ├── api/           화면과 도구가 부르는 HTTP API
│   │   ├── importer/      노트를 읽어 단어장에 넣고 작업을 만든다
│   │   ├── jmdict/ kanjidic/ kanjirel/ kanjisound/   사전과 한자 관계 자료를 받아 넣는다
│   │   ├── models.py      데이터베이스 표
│   │   └── experiment.py lab.py   비교 실험의 숫자와 판정, 실험실 허브
│   ├── alembic/       데이터베이스 마이그레이션
│   └── tests/         서버 테스트 (pytest)
├── web/               화면 (React, TypeScript, Vite)
│   └── src/
│       ├── sphere/        한자 구체 (WebGL)
│       ├── frame/         구체 틀, 메뉴, 모달
│       ├── screens/       한자 상세, 단어 상세, 확인, 노트 넣기, 실험실
│       ├── parts/         화면들이 같이 쓰는 조각
│       ├── graph/         되돌아보기 그래프의 자리 잡기
│       ├── state/         지나온 길 등 이 기기에 저장하는 상태
│       ├── api/           서버 API 호출
│       └── styles/
├── tools/             명령 도구
│   ├── install-dictionaries   사전을 받아 데이터 폴더에 넣는다
│   ├── experiment             비교 실험과 실험실을 띄우고 숫자를 모은다
│   ├── yomori-service         사용자 단위 systemd 서비스로 띄운다
│   └── yomori-sync            옵시디언 노트를 서버로 보내고 승인한 고침을 노트에 적용한다
├── deploy/            환경 파일 예시와 서비스 단위 파일 틀 (값은 git 밖에 둔다)
├── docs/              기획안, 설계, 구현 계획, 비교 실험 결과
├── samples/           넣어 볼 카드 노트 (옵시디언 노트 4개, 틀린 곳을 넣은 시험 노트와 정답표)
└── spikes/hermes/     본 구현 전에 작업 큐와 Hermes 호출을 시험한 코드
```

단어장, 사전, 노트 같은 실행 데이터는 저장소 밖의 데이터 폴더에 둔다. `.gitignore`가 `data/`와 `*.sqlite3`를 막는다.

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

사전에는 JMdict의 참조와 반의어(`dict_ref`)도 든다. 이것이 없는 옛 사전은 받은 원본으로 다시 만들고(`server/`에서 `YOMORI_DATA_DIR=<데이터 폴더> .venv/bin/python -m yomori.jmdict.load`, 십여 초), 이미 있는 단어에 사전의 참조와 반의어를 한 번 남긴다(`python -m yomori.outside`, 몇 번 돌려도 같다). 서버와 작업꾼은 그동안 멈춰 둔다.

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
- 작업꾼은 Hermes를 부를 때 응답 스트림의 유휴 기준 `HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS`를 120초로 준다. Hermes의 기본값(작은 요청은 12초)은 모델이 추론하는 동안 조용한 정상 응답을 끊고 다시 보낸다. 값은 작업꾼의 `YOMORI_HERMES_STREAM_IDLE`로 바꾼다. 작업꾼의 환경에 `HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS`가 이미 있으면 그것을 따른다. Hermes의 설정 파일은 바꾸지 않는다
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

넣어 볼 노트는 [samples/](samples/README.md)에 있다. 옵시디언에 옮겨 적은 노트 4개(한자 28자)와, 틀린 곳을 일부러 넣은 시험 노트 하나(한자 3자)다. 시험 노트는 정답표가 있고 그중 하나(除雪 재설→제설)는 한국어 오타라 일본어를 몰라도 확인할 수 있다.

토큰은 단어장마다 하루치를 센다. `YOMORI_TOKEN_PAUSE_AT`에 닿으면 큐가 멈추고 `YOMORI_TOKEN_LIMIT`이 하루 한도다.
작업꾼은 시도마다 입력(캐시 뺀 것), 출력(추론 포함), 캐시 읽기·쓰기 토큰과 모델을 함께 알린다. 서버에 단가표(`YOMORI_PRICES`, 모양은 [deploy/prices.example.json](deploy/prices.example.json))를 주면 관리 화면 맨 위 띠(`GET /api/usage/today`)와 넣기의 워크플로가 정가 기준 가격을 보인다. 단가표가 없으면 토큰만 보인다.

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
- 실험에 쓴 카드 노트 셋(`0085~0090`, `0364~0370`, `1121~1127`)은 [samples/](samples/README.md)에 있다. 자기 카드 노트로 돌려도 된다. 형식은 그 노트들이 예다

## 실험실

넣기마다 새 단어장, 자기 서버, 자기 작업꾼으로 방식(v2, A, B, C)과 모델을 골라 돌린다. 모든 넣기는 허브의 한 페이지에서 견주고 판정한다.
넣기의 모델은 서버가 작업과 함께 작업꾼에게 준다. 작업꾼의 환경 변수보다 앞선다.

| 명령 | 하는 일 |
| --- | --- |
| `tools/experiment lab mcp` | 넣기마다의 서버를 가리키는 MCP 등록 명령(`yomori-lab-8771`~`yomori-lab-8780`)을 보여 준다. 실행하지 않는다 |
| `tools/experiment lab setup` | 허브의 폴더 `lab`(빈 단어장, 사전 사본)과 피어 파일을 만든다. 있으면 마이그레이션과 피어 파일만 한다 |
| `tools/experiment lab start` | 허브(127.0.0.1:8761)만 띄운다. 작업꾼은 없다 |
| `tools/experiment lab new --mode B [--model M] [--provider P] [--memo T] <노트...>` | `lab/run-<n>`에 새 단어장을 만들고 8771부터 빈 포트에 서버, 작업꾼, 넣기를 시작한다. 방식은 v2, A, B(카드만), C(`어휘/`, `표현/` 폴더의 단어 노트만)를 직접 준다 |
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
- 학습 데이터, 사전, SQLite 파일, 노트는 git에 넣지 않는다. `samples/`의 노트 4개만 예외로 공개했다. 데이터 폴더는 저장소 밖에 둔다
- API 키와 Hermes 설정은 Hermes의 프로필에 두고 저장소에 넣지 않는다

## 라이선스와 출처

사전 자료는 저장소에 들어 있지 않다. `tools/install-dictionaries`가 아래 곳에서 받아 데이터 폴더에 넣는다.

- JMdict/EDICT와 [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project): Electronic Dictionary Research and Development Group(EDRDG)의 자료이며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)에 따라 사용한다([EDRDG 라이선스](https://www.edrdg.org/edrdg/licence.html)). JSON은 [scriptin/jmdict-simplified](https://github.com/scriptin/jmdict-simplified)의 릴리스에서 받는다
- 한자의 부품: [KanjiVG](https://kanjivg.tagaini.net/)(Ulrich Apel, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)). [KanjiVG/kanjivg](https://github.com/KanjiVG/kanjivg/releases)의 릴리스에서 받는다
- 형태가 비슷한 한자: Uros O.의 [Kanjium](https://github.com/mifunetoshiro/kanjium)의 `lookalikes.txt`([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/))와 Lars Yencken의 [Kanji confusion](https://lars.yencken.org/datasets/kanji-confusion/) 자료([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). Yencken, Lars (2010) *Orthographic support for passing the reading hurdle in Japanese*. PhD Thesis, University of Melbourne.
- 소리가 비슷한 한자의 음부와 상용 음독: Kanjium의 `kanjidict.txt`([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)). 음부가 적혀 있지 않은 한자는 KanjiVG의 부품과 KANJIDIC2의 음독으로 코드가 고른다. "The pitch accent notation, verb particle data, phonetics, homonyms and other additions or modifications to EDICT, KANJIDIC or KRADFILE were provided by Uros O. through his free database."
