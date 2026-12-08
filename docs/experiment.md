# v3 비교 실험

같은 카드 노트(한자 카드 20장 안팎, 노트 세 개)를 방식마다 빈 단어장에 넣고 잰 숫자다. 노트와 카드의 내용은 책의 것이라
여기에 적지 않는다. 판정은 에이전트 페이지(`?view=agent`)에서 znu가 한다.

- v2: 코드가 미리 찾아 주고 에이전트는 판단만 한다
- A: 작업마다 에이전트가 MCP 도구를 부른다
- B: 카드 한 장을 에이전트 하나가 도구로 처음부터 끝까지 맡는다
- 끝남은 예문 같은 뒤에서 도는 작업까지 모두 끝난 것이다. 시간은 넣기를 시작한 때부터 마지막 작업이 끝난 때까지다
- 물린 예문: v2와 A는 서버의 검사가 넣지 않은 예문, B는 거절된 `add_example`
- 판정은 `맞음/판정한 수 (n%)`이다. 고칠 후보는 전부, 관련어와 예문은 넣기마다 무작위 10개다

## 띄우는 법

`tools/experiment`가 한다. 데이터는 `YOMORI_EXP_ROOT`(기본 `~/dev/yomori-v3-data`)의 `exp-v2`, `exp-A`, `exp-B`이고 git 밖이다.
서버는 127.0.0.1의 8751(v2), 8752(A), 8753(B)이고 빌드한 화면도 준다. 작업꾼은 방식마다 하나(모두 셋, Hermes 동시 호출 4개 안쪽)이고
Hermes 한 번을 599초까지 기다린다. 토큰은 단어장마다 센다. v2와 A는 1,000,000, B는 한자 카드마다 약 52k를 써서 2,000,000에서 멈춘다.

1. 한 번만: A와 B의 작업꾼이 실험 서버를 부르도록 프로필 `yomori`에 MCP 등록 둘을 더한다. 명령은 `tools/experiment mcp`가 보여 준다.
   이미 있는 `yomori-a`(8732), `yomori-b`(8733)와 기본 프로필은 건드리지 않는다. 작업꾼은 `YOMORI_MCP_SERVER`로 이 등록을 고른다
2. `cd web && npm run build`
3. `tools/experiment setup <카드 노트...>`: 빈 단어장(마이그레이션), 사전 사본, 노트 사본을 방식마다 만든다. 이미 있으면 멈추고, `--reset`이면 예전 것을 옆(`exp-A.old-…`)으로 치운다
4. `tools/experiment start`: 서버와 작업꾼을 띄운다. pid는 `experiment-pids.json`에, 기록은 `exp-*/logs/`에 남는다
5. `tools/experiment import`: 방식마다 넣기를 하나 시작한다
6. `tools/experiment status`: 방식마다 남은 작업. 셋 다 끝남이 될 때까지 기다린다
7. `tools/experiment report`: 아래 표를 다시 모은다. 판정한 뒤에도 다시 돌린다
8. `tools/experiment stop`: 띄운 것만 내린다. 작업꾼은 하던 Hermes 호출을 끝내고 내려간다

## 결과

<!-- experiment:begin -->
아직 모으지 않았다.
<!-- experiment:end -->
