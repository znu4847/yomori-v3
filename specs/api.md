---
type: spec
status: draft
---

[yomori](overview.md)의 서버가 여는 주소와 주고받는 내용을 정한다. 화면을 만드는 쪽, 서버를 만드는 쪽, 에이전트를 붙이는 쪽이 이 문서를 약속으로 삼는다. 필드 이름은 [yomori 데이터 모델](data-model.md)을, 처리의 순서는 [yomori 워크플로](workflow.md)를 따른다.

## 원칙

- 주소는 모두 `/api`로 시작하고, 주고받는 것은 JSON이다
- 로그인이 없다. Tailscale 안에서만 열려 있다
- 부르는 쪽은 셋이다. 화면, 에이전트, 그리고 넣기를 시작하는 나(Mac의 명령 `tools/yomori-sync`)
- 화면은 화면 하나에 필요한 것을 한 번에 받는다. 한자 상세를 그리려고 여러 번 부르지 않는다
- 에이전트는 데이터베이스를 직접 건드리지 않는다. 작업을 받아 가고 결과를 돌려줄 뿐이고, 결과를 데이터베이스에 넣는 것은 서버다
- 한자는 글자로, 단어와 고칠 후보는 숫자 id로 가리킨다

오류의 모양

```json
{ "code": "not_found", "message": "그런 단어가 없다" }
```

| 상태 | `code` | 언제 |
| --- | --- | --- |
| 400 | `invalid` | 받은 값의 형식이 맞지 않는다 |
| 404 | `not_found` | 가리킨 것이 없다. `/api` 아래에 그런 주소가 없을 때도 같다 |
| 405 | `method_not_allowed` | 그 주소에서 쓸 수 없는 메서드다 |
| 409 | `conflict` | 이미 있거나 지금 할 수 없는 상태다 |
| 500 | `server_error` | 그 밖의 오류 |

- 한자를 가리키는 자리에 한 글자가 아닌 것이 오거나 단어의 id 자리에 숫자가 아닌 것이 오면 400이다
- 틀(FastAPI)이 스스로 내는 오류도 `/api` 아래에서는 같은 모양이다(`server/yomori/main.py`). 없는 주소는 404이고 `message`는 "그런 주소가 없다", 쓸 수 없는 메서드는 405이고 "이 주소에서 쓸 수 없는 메서드다"(`Allow` 머리는 그대로 붙는다), JSON으로 읽을 수 없는 본문은 400 `invalid`이고 "JSON으로 읽을 수 없다"다. 틀이 422로 답하던 것이다. `/api` 밖의 주소는 틀이 주는 그대로다
- 예기치 않은 오류도 같은 모양의 500이다. `message`는 "서버에서 오류가 났다"이고 오류의 내용은 싣지 않는다

## 여러 곳에서 쓰는 모양

### 단어 칸

목록에 나오는 단어 하나다. 표기가 같고 읽기가 다른 단어는 한 칸으로 합쳐서 준다.

```json
{
  "surface": "明日",
  "readings": [
    { "id": 812, "reading": "あした" },
    { "id": 813, "reading": "あす" }
  ],
  "glosses": ["내일"],
  "kanji": [
    { "char": "明", "status": "등록" },
    { "char": "日", "status": "등록" }
  ],
  "needs_review": false,
  "processing": false
}
```

- `readings`는 보통 하나다. 칸의 뜻을 누르면 첫 읽기의 단어 상세로 간다
- `glosses`는 첫 읽기의 뜻이다
- `kanji`는 표기에 들어 있는 한자다. 화면이 밑줄을 긋고, 눌렀을 때 그 한자의 카드를 띄우는 데 쓴다. 가나만으로 된 단어는 비어 있다
- `processing`은 에이전트 처리가 끝나지 않았다는 뜻이다

### 한자 칸

```json
{ "char": "明", "status": "등록", "has_review": true }
```

- `has_review`는 그 한자나 그 한자를 쓰는 단어에 확인 필요가 있다는 뜻이다. 한자 칸의 점이다

## 화면이 부르는 것

| 방식 | 주소 | 하는 일 | 쓰는 화면 |
| --- | --- | --- | --- |
| GET | `/api/kanji` | 한자 전체의 목록 | 구체 |
| GET | `/api/kanji/{char}` | 한자 하나의 상세 | 한자 상세 |
| POST | `/api/kanji/{char}/confirm` | 확인 필요를 끈다 | 후보 없이 표시만 켜진 한자의 "맞음" |
| GET | `/api/words/{id}` | 단어 하나의 상세 | 단어 상세 |
| POST | `/api/words/{id}/confirm` | 확인 필요를 끈다 | 후보 없이 표시만 켜진 단어의 "맞음" |
| GET | `/api/fixes` | 열린 고칠 후보의 목록 | 확인 목록 |
| POST | `/api/fixes/{id}/apply` | 후보를 고친다 | 확인 필요 띠와 확인 목록의 "고침" |
| POST | `/api/fixes/{id}/confirm` | 후보를 맞다고 닫는다 | 확인 필요 띠와 확인 목록의 "맞음" |
| GET | `/api/status` | 오늘 쓴 토큰, 큐의 길이, 멈췄는지 | `tools/yomori-service`의 확인 |

### 한자 목록

`GET /api/kanji`

```json
{ "items": [ { "char": "巾", "status": "등록", "has_review": false } ] }
```

- 한자 칸을 ID 순으로 준다. 임시 한자는 맨 뒤다
- 나눠 받지 않는다. 2136자를 한 번에 받아도 작다

### 한자 상세

`GET /api/kanji/{char}`

```json
{
  "char": "明",
  "book_id": "0001",
  "meaning": "밝을 명",
  "status": "등록",
  "needs_review": true,
  "review_note": "훈 明らむ(あからむ)의 읽기가 맞는지 확인해 주세요",
  "fixes": [],
  "on": ["めい", "みょう"],
  "kun": [ { "surface": "明かり", "reading": "あかり" } ],
  "readings_filled_by": null,
  "word_count": 10,
  "groups": [
    { "reading_type": "음독", "words": [] },
    { "reading_type": "훈독", "words": [] },
    { "reading_type": "특", "words": [] },
    { "reading_type": "모름", "words": [] }
  ],
  "same_on": [
    { "reading": "めい", "kanji": [ { "char": "名", "status": "등록", "has_review": false } ] }
  ],
  "radical": "日",
  "similar": [ { "char": "朝", "status": "등록", "has_review": false } ],
  "same_part": [
    { "part": "明", "role": null, "kanji": [ { "char": "盟", "status": "등록", "has_review": true } ] }
  ],
  "same_sound": [
    { "phonetic": "明", "readings": ["メイ"], "kanji": [ { "char": "盟", "status": "등록", "has_review": true } ], "others": [] }
  ]
}
```

- `groups`의 `words`는 단어 칸이다. 순서는 [yomori 한자 상세](screens/kanji-detail.md)의 "묶음 안의 순서"대로 서버가 맞춰서 준다
- 단어가 없는 묶음은 주지 않는다. "모름"은 읽기 종류를 아직 판별하지 못한 단어다
- 같은 묶음 안에서 표기가 같은 단어는 단어 칸 하나로 합친다. 한 단어에 이 한자가 두 번 들어 있으면 묶음에 한 번만 나온다
- `word_count`는 단어 칸의 수가 아니라 단어의 수다
- `on`, `kun`은 임시 한자에도 준다. 임시 한자의 음훈은 옮겨 적은 것이 아니라 채운 것이다(35). `readings_filled_by`는 채운 음훈의 출처로 `사전`(상용한자표) 또는 `에이전트`이고, 채운 음훈이 없으면 `null`이다. 둘이 섞여 있으면 `에이전트`다
- `same_on`은 이 한자의 음마다 한 묶음이고, 한자 목록과 같은 순서다. 같은 음의 다른 한자가 없는 묶음은 주지 않는다
- `similar`는 형태가 비슷한 한자다. 한자 칸이고 닮은 순서다. `same_part`는 구성 요소가 같은 한자다. 부품(`part`)마다 한 묶음이고, 이 한자를 부품으로 쓰는 한자의 묶음(`part`가 이 한자다)이 맨 앞, 그 뒤는 이 한자의 부품의 순서다. 묶음 안은 한자 목록과 같은 순서다. `role`은 "소리", "뜻"이거나 없다(`null`). 清이면 `[ { "part": "青", "role": "소리", "kanji": [ 青, 静, 精, 請, 情의 한자 칸 ] } ]`이다. 明은 日과 月이 어디에나 있는 부품이어서 明을 부품으로 쓰는 한자의 묶음만 있다. 계산은 [yomori 데이터 모델](data-model.md)의 "사전"의 "한자 관계"에 있다
- `radical`은 부수의 글자다(변경 36). 한자가 맨 위에서 갈라지는 부품 가운데 부수인 것이고(清이면 氵), 그런 부품이 없는 한자는 다른 한자에서 부수로 쓰이면 그 한자 자신이다(日, 言, 音). 둘 다 아니거나 사전 파일, 한자 관계가 없으면 `null`이다. 임시 한자도 같다
- 둘 다 단어장에 있는 한자만 준다. 임시 한자도 같다. 한자가 없는 묶음은 주지 않는다. 사전 파일이 없거나 사전에 한자 관계를 넣지 않았으면 둘 다 빈 목록이다
- `same_sound`는 소리가 비슷한 한자다(변경 30). 음부(`phonetic`)마다 한 묶음이고, 이 한자를 음부로 쓰는 한자의 묶음이 맨 앞, 그 뒤가 이 한자의 음부의 묶음이다. `readings`는 이 한자의 음독 가운데 묶음의 한자와 비슷한 것으로 사전의 가타카나다. `kanji`는 단어장에 있는 한자의 한자 칸이고 한자 목록과 같은 순서다. `others`는 사전에만 있는 상용한자의 글자이고 흔한 순서다. 構이면 `[ { "phonetic": "冓", "readings": ["コウ"], "kanji": [ 講의 한자 칸 ], "others": ["購", "溝"] } ]`이다. `kanji`가 비어도 `others`가 있으면 묶음을 준다. 사전 파일이 없거나 사전에 음부를 넣지 않았으면 빈 목록이다. 계산은 [yomori 데이터 모델](data-model.md)의 "사전"의 "소리가 비슷한 한자"에 있다
- 임시 한자는 `book_id`, `on`, `kun`이 비어 있다. `meaning`은 에이전트가 채우기 전까지 비어 있다
- `fixes`는 이 한자의 열린 고칠 후보다. 모양은 "고칠 후보"에 있다. 단어 상세도 같다

### 단어 상세

`GET /api/words/{id}`

```json
{
  "id": 812,
  "surface": "明日",
  "reading": "あした",
  "pos": "명사",
  "source": "책",
  "glosses": [ { "gloss": "내일", "written_by": "에이전트" } ],
  "needs_review": false,
  "review_note": null,
  "fixes": [],
  "processing": null,
  "pattern": null,
  "examples": [
    { "sentence": "明日は朝から雨が降るそうだ。", "reading": "あしたはあさからあめがふるそうだ。",
      "korean": "내일은 아침부터 비가 온다고 한다.", "form": "明日", "written_by": "에이전트", "unsure": false }
  ],
  "similar": [],
  "kanji": [
    { "char": "明", "meaning": "밝을 명", "status": "등록", "reading_type": "특" }
  ],
  "other_readings": [ { "id": 813, "reading": "あす", "glosses": ["내일"] } ],
  "same_reading": [],
  "relations": {
    "동의": [],
    "유의": [ { "word": {}, "note": "그날을 기준으로 다음 날" } ],
    "반의": [ { "word": {}, "note": null } ]
  }
}
```

- `same_reading`과 `relations` 안의 `word`는 단어 칸이다
- `examples`는 그 단어의 예문이다. 단어마다 셋까지이고(29) 표현은 노트에 적은 만큼이다. 표현 노트의 예문이 노트의 순서로 먼저이고 그 밖의 것(에이전트의 것)이 만든 차례로 뒤다. 없으면 빈 배열이다. 예문이 없는 것은 처리 중이라는 뜻이 아니다(`processing`과 따로다). `form`은 문장에서 그 단어가 차지하는 글자이고, 화면은 문장에서 처음 나오는 그 글자를 표시한다. 표현 노트의 예문은 `reading`이 빈 글이다. `unsure`가 켜진 예문에는 화면이 표시를 붙인다. 모양은 [yomori 데이터 모델](data-model.md)의 "예문"에 있다. 21 전에는 예문 하나짜리 `example`이었다
- `pattern`은 표현의 붙는 꼴이다. 표현이 아니거나 적지 않았으면 `null`이다. 표현인지는 `source`가 `표현 노트`나 `표현 입력`인지로 본다
- `similar`는 표현 노트의 "비슷한 것"이다. 노트에 적은 순서로 `{ "text": "〜しかない", "words": [단어 칸] }`이다. 단어장에 표기가 같은 단어(`〜`와 괄호 안의 설명은 빼고 견준다)가 있으면 `words`에 그 단어 칸이 들고, 없으면 빈 배열이다. 이어진 단어는 `relations`의 `유의`에도 나온다
- `relations`에서는 표기가 같은 단어를 합치지 않는다. 관계 하나에 칸 하나다. 차이를 적은 `note`가 관계마다 따로 있기 때문이다
- 관계는 한 줄로 저장되어 있고 두 단어 어느 쪽에서 불러도 나온다. `note`는 양쪽에서 같은 글이다. 종류 안에서는 이어진 순서다
- `other_readings`는 id 순, `same_reading`은 표기 순이다
- `processing`은 처리가 끝났으면 `null`이고, 처리 중이면 `{ "step": null, "step_index": 0, "status": "진행 중" }`이다
- 처리 중인 단어는 아직 채워지지 않은 자리가 비어서 온다. 화면은 그 자리에 "처리 중"을 적는다

### 확인 필요 끄기

`POST /api/kanji/{char}/confirm`, `POST /api/words/{id}/confirm`

- 받는 것은 없다. 그 한자나 단어의 열린 후보를 모두 "맞음"으로 닫고 `needs_review`를 끈 뒤 204를 돌려준다. 이미 꺼져 있어도 204다. `review_note`와 `edited`는 건드리지 않는다
- 화면은 후보마다 닫는 주소(`/api/fixes/{id}/confirm`)를 쓴다. 이 주소는 후보 없이 표시만 켜진 것을 끌 때 쓴다
- 화면은 그 뒤에 한자 목록을 다시 받아 점을 맞춘다

### 고칠 후보

검사가 남긴 후보를 보고, 고치고, 닫는다. 처리의 규칙은 [yomori 워크플로](workflow.md)의 "검사에서 나온 것을 고치는 과정"에, 필드는 [yomori 데이터 모델](data-model.md)의 "고칠 후보"에 있다.

`GET /api/fixes`

```json
{
  "items": [
    { "id": 31, "kind": "word", "word": { "id": 49, "surface": "波及", "reading": "がきゅう" }, "kanji": null,
      "grammar": null, "grammar_note": null,
      "field": "읽기", "current": "がきゅう", "suggestion": "はきゅう", "reason": "사전의 읽기: はきゅう",
      "found_by": "코드", "status": "대기", "fixable": true }
  ]
}
```

- 열린 후보를 올린 순서로 모두 준다. 나눠 받지 않는다
- `kind`는 `word`나 `kanji`다. `word`이면 `word`가, `kanji`이면 `kanji`(`{ "char": "収" }`)가 있고 나머지는 `null`이다. `grammar`와 `grammar_note`는 v3에서 늘 `null`이다
- `current`는 그 칸의 지금 값이다. 뜻은 쉼표로 이은 것이고 비어 있으면 빈 글자다. 붙는 꼴은 비어 있으면 빈 글자다. 예문은 그 후보가 가리키는 예문(`日本語 / 한국어`)이고, 그 예문이 노트에서 바뀌어 없어졌으면 빈 글자다. 값이 없는 칸은 줄이면 지금의 섹션, 그 밖이면 `null`이다
- `suggestion`은 제안이 없으면 `null`이다
- `fixable`은 값을 고칠 수 있는 칸(읽기, 뜻, 표기, 붙는 꼴, 예문)인가이다. 꺼져 있으면 "맞음"만 된다
- 같은 단어의 같은 칸을 의심한 후보가 둘일 수 있다(코드와 에이전트). 화면이 한 줄로 모은다. 예문은 같은 예문(`current`가 같다)끼리만 모인다

`POST /api/fixes/{id}/apply`

```json
{ "value": "はきゅう" }
```

```json
{ "id": 31, "status": "고침", "kind": "word", "word_id": 49, "merged": false,
  "note_status": "대기", "note_reason": null, "needs_review": true }
```

- `value`는 고쳐 넣을 값이다. 앞뒤의 공백을 떼고 이어진 공백을 한 칸으로 줄인다. 읽기는 가나만, 표기는 한자와 가나만 받는다(표현의 표기는 `〜`도 받고 물결을 `〜`로 맞춘다). 뜻은 쉼표로 나눈다. 예문은 `일본어 / 한국어`이고 표현 노트의 예문과 같은 규칙으로 읽어 `일본어 / 한국어`의 꼴로 다시 적는다
- 비어 있거나 형식이 맞지 않거나 지금 값과 같으면 400이다. 지금 값과 같으면 "맞음"으로 닫을 일이다
- 이미 닫힌 후보, 값을 고칠 수 없는 칸의 후보, 노트의 줄을 고칠 수 없는 것은 409다. 409이면 아무것도 고치지 않는다. 노트의 줄을 고칠 수 없는 경우는 [yomori 워크플로](workflow.md)의 "노트에 적용할 줄"에 있다. `message`가 까닭을 적고 화면이 그대로 보여 준다
- `word_id`는 고친 뒤의 단어다. 이미 있는 단어와 같아져 합쳐졌으면 `merged`가 켜지고 `word_id`가 남은 단어의 것이다. 화면은 열어 둔 옛 단어를 그 단어로 바꾼다. 한자이면 `word_id` 대신 `char`가 온다
- `note_status`는 노트의 상태다. 노트에 적용할 줄이 있으면 `대기`, 없으면 `해당 없음`이고 `note_reason`에 까닭이 있다
- `needs_review`는 그 뒤에도 열린 후보가 남았는가이다

`POST /api/fixes/{id}/confirm`

```json
{ "id": 31, "status": "맞음", "needs_review": false }
```

- 받는 것은 없다. 후보를 닫는다. 값이 있는 칸이면 같은 칸을 의심한 다른 열린 후보도 함께 닫힌다. 예문은 같은 예문의 후보만 닫힌다
- 이미 "맞음"이면 같은 답을 준다. 이미 "고침"이면 409다

화면은 고치거나 닫은 뒤에 후보의 목록, 열어 본 한자와 단어의 상세, 한자 목록을 다시 받는다.

### 상태

`GET /api/status`

```json
{ "tokens_today": 1830000, "token_limit": 10000000, "token_pause_at": 5000000,
  "resets_at": "09:00", "queue_length": 42, "paused": false }
```

- `tokens_today`는 서버의 시각으로 가장 가까운 지난 `resets_at`부터 이 앱이 쓴 토큰이다. 실패한 시도가 쓴 것도 든다
- `token_limit`은 하루 한도(`YOMORI_TOKEN_LIMIT`), `token_pause_at`은 큐를 멈추는 선(`YOMORI_TOKEN_PAUSE_AT`)이다
- `queue_length`는 대기와 진행 중인 작업의 수다
- `paused`는 `tokens_today`가 `token_pause_at`에 닿았다는 뜻이다. `resets_at`이 지나면 저절로 풀린다

## 넣기를 시작할 때 부르는 것

Mac의 명령(`tools/yomori-sync`)이 부른다. 승인한 고침을 노트에 적용하고, 옵시디언 폴더를 서버로 보낸 뒤 넣기를 시작한다. 서버는 `127.0.0.1`에만 열려 있으므로 `ssh`로 들어가 서버 쪽에서 부른다.

| 방식 | 주소 | 하는 일 |
| --- | --- | --- |
| GET | `/api/fixes/pending` | 노트에 적용할 고침의 목록 |
| POST | `/api/fixes/applied` | 노트에 적용한 결과를 알린다 |
| POST | `/api/imports` | 넣기를 시작한다 |
| GET | `/api/imports/latest` | 가장 최근 넣기의 실행 기록 |
| GET | `/api/imports/{id}` | 넣기 하나의 실행 기록 |

`GET /api/fixes/pending`

```json
{
  "items": [
    { "id": 31, "label": "波及 はきゅう", "field": "읽기", "from": "がきゅう", "to": "はきゅう", "note_status": "대기",
      "lines": [ { "file": "0001~0008.md", "line": 113, "before": "波及 がきゅう 파급", "after": "波及 はきゅう 파급" } ] }
  ]
}
```

- "고침"으로 닫은 후보 가운데 노트의 상태가 대기이거나 적용 못 함인 것을 승인한 순서로 준다. 이 순서대로 적용해야 한다. 같은 줄을 두 번 고쳤으면 뒤의 것의 `before`가 앞의 것의 `after`다
- `lines`는 고칠 줄이다. `file`은 노트 폴더에서 본 이름(NFC), `line`은 승인할 때의 줄 번호(1부터), `before`와 `after`는 줄바꿈을 뺀 줄 전체다. 줄을 찾는 것은 `before`의 글이고 줄 번호는 보여 주는 데만 쓴다. 줄바꿈이 든 줄은 서버가 만들지 않고, 명령도 받지 않는다
- 고침 하나는 `lines`의 줄이 모두 글자까지 같을 때만 적용한다. 같은 파일에 `before`와 같은 줄이 `lines`에 적힌 수만큼 있어야 한다

`POST /api/fixes/applied`

```json
{ "results": [ { "id": 31, "applied": true }, { "id": 32, "applied": false, "reason": "줄이 승인할 때와 다르다: 0009~0016.md 31줄" } ] }
```

```json
{ "applied": 1, "failed": 1, "skipped": 0 }
```

- 적용한 것은 노트의 상태가 적용함이 되고, 적용하지 못한 것은 적용 못 함이 되어 `reason`이 남는다. 적용하지 못한 것은 목록에 남아 다음에 다시 해 본다
- 없는 후보, 기다리는 상태가 아닌 후보는 건너뛰고 `skipped`에 센다. 같은 결과를 두 번 알려도 된다
- `results`가 목록이 아니거나 줄에 `id`와 `applied`가 없으면 400이고 아무것도 적지 않는다

`POST /api/imports`

- 받는 것은 없거나 `{"mode": "v2"|"A"|"B"}`(v3)다. 없으면 `v2`이고 그 밖의 값이면 400 `bad_mode`이며 실행 기록을 만들지 않는다. 실험실: `model`, `provider`, `memo`도 받는다. 뜻과 검사(400 `bad_model`, `bad_field`)는 `POST /api/imports/upload`와 같다. `tools/experiment lab new`가 부른다. 방식은 실행 기록과 이 넣기의 작업에 적힌다. 서버의 정해진 폴더(`YOMORI_NOTES_DIR`)를 읽는다. 승인했지만 아직 노트에 없는 고침은 적용한 것으로 치고 읽는다. 고칠 줄이 노트에 하나도 남지 않은 고침은 이때 닫는다
- 읽기, 코드의 검사, 합치기, 한자 연결까지 그 자리에서 하고, 에이전트가 할 일을 큐에 올린 뒤 돌아온다
- 이미 도는 넣기가 있으면 409다. v3: 앞 넣기의 작업이 대기나 진행 중으로 남아 있어도(예문 같은 뒤에서 도는 종류까지) 409이고 메시지에 그 넣기의 번호가 있다. 비교 실험은 넣기의 결과를 시각 구간으로 가르므로 넣기가 겹치면 뒤 넣기가 앞 넣기의 결과를 가져간다. 노트 폴더나 사전 파일이 없어도, 사전 파일에 한자 사전이 없어도 409이고, 이때는 실행 기록을 만들지 않는다
- 넣다가 오류가 나면 500이다. 넣던 것은 모두 되돌리고, 실행 기록의 `report`에 `error`만 남긴다
- `queued_tasks`는 이번에 큐에 올린 작업의 수다

```json
{ "id": 12, "started_at": "2026-11-30T10:02:00+09:00", "created": 31, "updated": 4, "skipped": 437, "queued_tasks": 58 }
```

`GET /api/imports/{id}`는 실행 기록을 준다. 에이전트의 일이 남아 있으면 `finished_at`이 비어 있고 `queued_tasks`에 남은 수가 온다. `report`에는 읽지 못한 부분, 고쳐서 넣은 형식 오류, 확인 필요로 표시한 항목, `edited` 때문에 덮지 않은 항목이 담긴다. 모양은 [yomori 데이터 모델](data-model.md)의 "실행 기록"에 있다.

```json
{ "id": 12, "started_at": "2026-11-30T10:02:00+09:00", "finished_at": null,
  "created": 31, "updated": 4, "skipped": 437, "tokens": 0, "queued_tasks": 58, "report": {} }
```

- `queued_tasks`는 그 넣기의 작업 가운데 대기와 진행 중인 것의 수다
- 시각은 서버의 시간대로 준다
- `GET /api/imports/latest`는 가장 최근 것을 같은 모양으로 준다. 넣은 적이 없으면 404다

## 비교 실험 (v3)

에이전트 페이지(`?view=agent`)가 부른다. 카드 파일을 올려 방식을 골라 넣고, 넣기마다의 숫자를 견주고, 결과의 표본을 판정한다.

| 방식 | 주소 | 하는 일 |
| --- | --- | --- |
| POST | `/api/imports/upload` | 카드 파일 하나를 노트 폴더에 두고 넣기를 시작한다 |
| GET | `/api/experiment/runs` | 넣기마다의 숫자 |
| GET | `/api/experiment/runs/{run_id}/sample` | 판정할 표본 |
| POST | `/api/experiment/judgments` | 판정 하나를 저장한다 |

`POST /api/imports/upload`

- multipart. `file`은 `.md`나 `.txt`(UTF-8, BOM 허용), `mode`는 `v2`/`A`/`B`이고 없으면 `v2`다
- 실험실: `model`, `provider`, `memo`는 없어도 된다. 빈칸을 줄이고 비었으면 넣지 않는다(모델과 공급자는 작업꾼의 기본값). 모델과 공급자는 Hermes의 인자로 가므로 영문자나 숫자로 시작하고 빈칸이 없는 100자 안쪽의 이름이어야 하고, 아니면 400 `bad_model`이다. 메모는 200자까지이고 넘으면 400 `bad_field`다. 둘 다 파일을 두지 않고 실행 기록을 만들지 않는다
- 파일에 카드가 하나도 없으면 400 `no_cards`이고 파일을 두지 않는다. 확장자가 다르거나 UTF-8이 아니면 400 `bad_file`, 방식이 다르면 400 `bad_mode`
- 노트 폴더(`YOMORI_NOTES_DIR`) 맨 위에 NFC 이름으로 둔다. 넣기는 숫자로 시작하는 `.md`만 카드 파일로 읽으므로 `.txt`는 `.md`로 바꾸고, 숫자로 시작하지 않는 이름은 앞에 `0000-`을 붙인다. 같은 이름이 있으면 덮어쓴다
- 그 뒤는 `POST /api/imports`와 같다. 응답 모양도, 409와 500도 같다. 앞 넣기가 남아 나는 409의 메시지는 "넣기 #4 B가 아직 돌고 있다(남은 작업 12개). 끝난 뒤에 넣는다"의 꼴이다. 앞 넣기의 작업이 남아 409가 나면 파일을 두지 않는다. 사전 파일이 없어 409가 나면 파일은 이미 두었다
- 파일 쓰기와 넣기는 이벤트 루프 밖(스레드)에서 한다. 넣는 동안에도 도구 호출(`/api/tools/*`)이 멈추지 않는다

`GET /api/experiment/runs`

```json
{ "runs": [
  { "run_id": 3, "mode": "A", "model": "gpt-6-luna", "provider": null, "models_used": ["gpt-6-luna"],
    "prompt_version": "A-1", "memo": "모델만 바꿔 본다",
    "started_at": "2026-12-08T20:00:00+09:00", "finished_at": null,
    "active_tasks": 4, "error": null,
    "cards": 20, "tokens": 412000, "seconds": 1830, "tool_calls": 512, "tool_refused": 9,
    "fixes": 13, "examples": 120, "examples_rejected": 7, "relations": 44,
    "judged": { "fix": [9, 13], "relation": [7, 10], "example": [10, 10] } }
] }
```

- 최근 넣기가 위다
- 실험실: `model`, `provider`, `memo`는 넣을 때 적은 것이고 없으면 `null`이다. `models_used`는 그 넣기의 작업이 실제로 부른 모델(작업꾼이 알린 것)이고, 모델을 정하지 않은 넣기에서 기본값이 무엇이었는지 보인다. `prompt_version`은 그 넣기의 작업이 쓴 지시문의 판이다. 방식의 판(`A-1`, `B-2`)이 있으면 그것들을 쉼표로 잇고, 없으면 `v2`, 아직 판이 적힌 작업이 없으면 `null`이다. B 넣기의 `kanji_meaning` 같은 v2로 도는 종류는 빼고 보인다
- `cards`는 그 넣기가 새로 넣거나 고친 한자 카드의 수(보고의 한자 수에서 단어 때문에 생긴 임시 한자를 뺀 것), `seconds`는 끝난 때까지(안 끝났으면 지금까지) 걸린 초다
- `finished_at`은 그 넣기의 작업이 예문(뒤에서 도는 종류)까지 모두 끝났을 때만 있고, 작업이 끝난 가장 늦은 때다. 실행 기록의 `finished_at`(`GET /api/imports/{id}`)은 예문을 기다리지 않으므로 다르다. 그래야 v2/A의 시간에 B처럼 예문의 시간이 든다. `active_tasks`는 그 넣기의 대기와 진행 중인 작업의 수, `error`는 넣다가 멈춘 넣기의 까닭이다
- `tool_calls`는 그 넣기의 작업이 부른 도구의 수, `tool_refused`는 그 가운데 거절된 것이다
- 고칠 후보, 관련어, 예문에는 넣기의 id가 없다. 그 넣기가 시작한 때부터 다음 넣기가 시작한 때 전까지 만들어진 것을 그 넣기의 것으로 센다. 고칠 후보는 단어와 한자의 것(찾은 쪽은 가리지 않는다), 관련어와 예문은 에이전트가 쓴 것이다
- `examples_rejected`: v2와 A는 그 넣기의 끝난 예문 작업의 답 가운데 서버의 검사에 어긋나 넣지 않은 문장의 수, B는 거절된 `add_example`의 수
- `judged`는 대상마다 `[맞음, 맞음과 틀림의 수, 애매]`다. 지금 그 넣기의 구간에 드는 대상의 판정만 센다. 성공률은 앞의 둘이고 애매는 따로 센다. 예전 서버(0022 전)는 애매 없이 둘만 준다

`GET /api/experiment/runs/{run_id}/sample`

```json
{ "run_id": 3, "mode": "A", "finished": true,
  "fix": [ { "target_id": 41, "label": "波及 がきゅう", "field": "읽기", "current": "がきゅう", "suggestion": "はきゅう",
             "reason": "...", "found_by": "에이전트", "verdict": null } ],
  "relation": [ { "target_id": 7, "label": "勘案 かんあん ↔ 考慮 こうりょ", "kind": "유의", "note": "...", "verdict": "맞음" } ],
  "example": [ { "target_id": 12, "label": "勘案 かんあん", "sentence": "...", "reading": "...", "korean": "...",
                 "unsure": false, "verdict": null } ] }
```

- 고칠 후보는 전부, 관련어와 예문은 열 개씩이다. `random.Random(run_id)`로 종류마다 따로 골라 id 순으로 준다. 다시 불러도 같다. 넣기가 안 끝났으면(예문 작업이 남았으면) 결과가 늘어 표본이 바뀔 수 있다(`finished`)
- `verdict`는 지금의 판정(맞음/틀림/애매)이고 없으면 `null`이다
- 없는 넣기는 404

`POST /api/experiment/judgments`

```json
{ "run_id": 3, "target": "example", "target_id": 12, "verdict": "맞음" }
```

- 받은 것을 그대로 돌려준다. 같은 넣기와 대상이면 덮어쓴다
- `target`이 `fix`/`relation`/`example`이 아니거나 `verdict`가 맞음/틀림/애매가 아니거나 id가 정수가 아니면 400 `bad_request`, 넣기나 대상이 없으면 404

## 실험실 허브 (v3)

실험실의 허브(127.0.0.1:8761)의 페이지(`?view=lab`)가 부른다. 여러 서버(피어)의 넣기를 한 표로 모으고, 표본과 판정을 그 피어로 넘긴다. 피어의 `GET /api/experiment/runs`, `.../sample`, `POST /api/experiment/judgments`를 서버끼리 127.0.0.1로 부른다.

피어는 피어 파일(`YOMORI_LAB_PEERS_FILE`, JSON)에서 읽는다. 요청마다 다시 읽는다. 파일이 없으면(환경 변수가 없으면) `YOMORI_LAB_PEERS`(쉼표로 이은 주소, id는 `p<포트>`, 이름은 포트)다. 둘 다 없으면 피어가 없다.

```json
{ "peers": [
  { "id": "exp-B", "label": "실험 #1 B", "url": "http://127.0.0.1:8753" },
  { "id": "run-1", "label": "실험실 #1", "url": "http://127.0.0.1:8771" }
] }
```

- `url`은 `http://127.0.0.1:<포트>`나 `http://localhost:<포트>`만 받는다. 다른 호스트, https, 경로가 붙은 주소, 포트가 없는 주소의 줄은 건너뛴다. 허브가 이 기계 밖으로 요청을 넘기지 않게 한다
- `id`는 영문, 숫자, `_`, `-`의 40자까지다. 틀리거나 앞 줄과 겹치는 줄은 건너뛴다. `label`이 비면 `id`다. 파일이 깨졌으면 피어가 없다
- `"hidden": true`인 피어는 확인용으로 숨긴 서버다(`tools/experiment lab hide`가 적는다). 허브는 그대로 모으고 그 피어와 넣기에 `"hidden": true`를 붙인다. 없거나 true가 아니면 `false`다

`GET /api/lab/runs`

```json
{ "peers": [
    { "id": "exp-B", "label": "실험 #1 B", "url": "http://127.0.0.1:8753", "port": 8753, "state": "꺼짐",
      "message": "닿지 않는다: ..." },
    { "id": "run-1", "label": "실험실 #1", "url": "http://127.0.0.1:8771", "port": 8771, "state": "켜짐", "message": null,
      "hidden": false } ],
  "runs": [
    { "run_id": 1, "mode": "B", "model": "gpt-6-luna", "...": "...", "peer": "run-1", "peer_label": "실험실 #1", "port": 8771,
      "hidden": false } ] }
```

- `peers`는 피어 파일의 차례다. 닿지 않거나 200과 넣기 목록으로 답하지 않는 피어는 `state`가 `꺼짐`이고 넣기가 없다. 오류 페이지를 내지 않는다
- `runs`는 피어의 차례대로 각 피어의 `GET /api/experiment/runs`(최근 것이 위)에 `peer`, `peer_label`, `port`를 붙인 것이다
- 피어를 함께 부른다. 피어 하나는 5초까지 기다린다

`GET /api/lab/{peer}/runs/{run_id}/sample`

- 그 피어의 `GET /api/experiment/runs/{run_id}/sample`을 부르고 상태와 본문을 그대로 준다

`POST /api/lab/{peer}/judgments`

```json
{ "run_id": 3, "target": "example", "target_id": 12, "verdict": "맞음" }
```

- 그 피어의 `POST /api/experiment/judgments`로 넘기고 상태와 본문을 그대로 준다. 본문의 검사는 피어가 한다. 본문이 JSON 객체가 아니면 허브가 400 `bad_request`다
- 피어 파일에 없는 피어는 404 `not_found`, 닿지 않는 피어는 502 `peer_down`("실험 #1 A(8752)에 닿지 않는다. 꺼져 있다")이다. 표본과 판정은 15초까지 기다린다

## 에이전트가 부르는 것

에이전트에게 맡기는 일은 모두 "작업"으로 큐에 쌓인다. 에이전트 쪽은 작업을 하나 받아 가서 처리하고 결과를 돌려준다. 작업의 종류와, 종류마다의 입력과 출력은 [yomori 에이전트 지시문](agent-prompts.md)에 있다.

| 방식 | 주소 | 하는 일 |
| --- | --- | --- |
| POST | `/api/agent/tasks/claim` | 다음 작업 하나를 받아 간다 |
| POST | `/api/agent/tasks/{id}/result` | 결과를 돌려준다 |
| POST | `/api/agent/tasks/{id}/fail` | 하지 못했다고 알린다 |

### 작업 받아 가기

`POST /api/agent/tasks/claim`

할 일이 있을 때

```json
{ "task": { "id": 5512, "kind": "merge_glosses", "input": {},
            "mode": "v2", "model": null, "provider": null } }
```

할 일이 없거나 멈췄을 때

```json
{ "task": null, "wait_seconds": 30, "reason": "empty" }
```

- `reason`은 `empty`(큐가 비었다) 또는 `token_limit`(오늘 쓴 양이 멈춤 선에 닿았다)이다. `wait_seconds`는 `empty`이면 30, `token_limit`이면 300이고 09:00까지 남은 시간이 그보다 짧으면 그 시간이다
- 주는 순서는 들어온 순서다
- 예문(`example`), 관련 단어 다시 보기(`recheck_relations`), 임시 한자의 음훈(`kanji_readings`)은 맨 뒤다. 다른 종류의 작업이 대기 중이면 주지 않는다. 이것들끼리는 들어온 순서다
- v3 실험실: `model`과 `provider`는 그 작업의 넣기에 정해 둔 모델과 공급자다. 없으면 `null`이고 작업꾼이 자기 기본값으로 부른다. 작업꾼은 이것을 자기 환경보다 앞세운다. 그래서 작업꾼 하나가 모델이 다른 넣기들의 작업을 차례로 받을 수 있다
- 받아 간 작업은 "진행 중"이 된다. 10분이 지나도 결과가 오지 않으면 다시 큐로 돌린다. 실패한 시도로 센다. 세 번째에는 실패로 둔다. 되돌리는 일은 누가 `claim`을 부를 때 한다
- 받는 것은 없어도 된다. `{ "kinds": ["kanji_meaning"] }`을 주면 그 종류의 작업만 받는다. 일부만 돌려 볼 때 쓴다
- 종류마다 내주기 직전에 할 일은 `HANDLERS`의 `prepare`에 둔다(`check_words`)
- 서버가 결과를 넣을 줄 아는 종류만 준다. 지금은 `check_words`, `reading_type`, `merge_glosses`, `kanji_meaning`, `relate`, `example`, `recheck_relations`, `kanji_readings`, `card_agent`이다. 다른 종류의 작업은 큐에 그대로 있다. 종류를 더하는 곳은 `server/yomori/agent/kinds.py`의 `HANDLERS`다

### 결과 돌려주기

`POST /api/agent/tasks/{id}/result`

```json
{ "output": { "glosses": ["감안", "고려"], "unsure": false }, "tokens": 412 }
```

- `output`의 모양은 작업의 종류마다 정해져 있다. 서버가 모양을 검사한다. 키가 더 있거나 빠진 것, 입력에 없는 `ref`, 입력과 다른 한자의 순서도 모양이 틀린 것이다
- 모양이 맞으면 서버가 결과를 데이터베이스에 넣고 `{ "status": "끝남" }`으로 답한다.
- 모양이 맞지 않으면 400으로 답하고 작업을 다시 큐로 돌린다. `message`에 무엇이 틀렸는지 적는다. 세 번 틀리면 실패로 둔다
- v3 실험실: `model`(없어도 된다)은 작업꾼이 실제로 부른 모델이다. 작업의 `model`에 적는다. 문자열이 아니거나 200자를 넘으면 400이다. 실패 알리기도 같다
- `tokens`는 이 시도에 쓴 토큰이다. 작업꾼이 Hermes의 사용량 기록에서 읽어 싣는다. 서버가 오늘 쓴 양에 더한다. 모양이 틀려 돌려보낸 시도의 것도 더한다
- 같은 작업의 결과가 두 번 와도 한 번만 넣는다. 이미 끝난 작업의 결과에는 `{ "status": "끝남", "duplicate": true }`로 답하고 아무것도 하지 않는다. 토큰도 다시 세지 않는다
- 결과를 넣다가 서버에서 오류가 나면 500이다. 넣던 것은 되돌리고, 그 시도의 토큰과 시도한 수는 남기고, 작업을 다시 큐로 돌린다
- 받아 간 상태(진행 중)가 아닌 작업의 결과는 409다. 10분이 지나 큐로 돌아간 작업의 늦은 결과가 여기에 든다. 넣지 않고 토큰도 세지 않는다
- 작업이 끝나면 `target`의 단어 가운데 남은 작업이 없는 단어의 `agent_done`을 켜고, 그 넣기의 작업이 모두 끝났으면 실행 기록을 닫는다. 실패로 굳을 때도 같다
- 에이전트의 결과는 내가 고친 줄(`edited`)을 고치지 않는다. 확인 필요도 붙이지 않는다

### 실패 알리기

`POST /api/agent/tasks/{id}/fail`

```json
{ "reason": "Hermes가 시간 안에 끝나지 않았다", "tokens": 120, "retry": true }
```

- `retry`가 켜져 있으면 다시 큐로 돌린다. 세 번째에는 실패로 둔다. `retry`가 꺼져 있으면 바로 실패로 둔다
- 모양이 틀린 결과, 실패 알림, 10분 안에 돌아오지 않은 것을 한데 세어 세 번이다
- `{ "status": "대기", "attempts": 1 }`처럼 그 뒤의 상태로 답한다. 받아 간 상태가 아닌 작업이면 409다
- `tokens`는 그 시도에 쓴 토큰이다. 오늘 쓴 양에 더한다

### 누가 부르는가

작업꾼이 부른다. 서버와 따로 도는 작은 프로세스이고, 한 번에 작업 하나를 한다. 서버 하나에 하나만 띄운다. `claim`은 둘이 동시에 부르는 경우를 막지 않는다(고르고 고치는 사이에 잠금이 없어 둘이 같은 작업을 받을 수 있다). 실험실은 넣기마다 서버와 작업꾼이 하나씩이다. `python -m yomori.worker`로 띄우고 Ctrl-C나 SIGTERM으로 내린다. 하던 작업은 끝내고 내려간다. 실제 단어장의 작업꾼은 사용자 단위의 서비스 하나로 띄워 둔다(README의 "띄워 두기"). 죽으면 다시 뜨지만, Hermes가 잇달아 세 번 안 돼 스스로 내려간 것은 저절로 다시 뜨지 않는다.

1. `claim`으로 작업을 받는다. 없으면 `wait_seconds`만큼 쉬고 다시 부른다
2. Hermes에 줄 글을 만든다. 순서는 공통 지시문, 그 종류의 지시문, "출력"과 출력의 예, "입력"과 작업의 `input`이다. 지시문과 예는 [yomori 에이전트 지시문](agent-prompts.md)의 것이다
3. Hermes를 대화 없이 한 번 부른다
4. 표준 출력에 나온 답을 그대로 JSON으로 읽어 `result`로 보낸다. JSON이 아니거나 Hermes가 0이 아닌 코드로 끝나거나 시간 안에 끝나지 않으면 `fail`을 `retry`를 켜서 보낸다

```
hermes -z "<글>" -m <모델> --provider openai-api -t todo --ignore-rules --usage-file <파일>
```

`relate`에는 끝에 `--reasoning medium`이 더 붙는다.

- `-z`는 한 번 부르고 답만 표준 출력에 낸다. 끝까지 했으면 0으로 끝난다
- `-m`으로 모델을 고른다. `gpt-5.6-luna`와 `gpt-5.6-terra`를 부를 수 있다
- `-t`는 그 호출에 실을 도구 묶음이다. 가장 작은 `todo`를 준다(MCP 도구를 쓰는 작업은 아래의 v3). 비워 두면 모든 도구가 실려 토큰이 늘어난다
- `--ignore-rules`는 Hermes의 기억과 작업 폴더의 규칙 파일을 싣지 않게 한다. 빈 폴더에서 부른다
- `tokens`는 `--usage-file`이 남기는 JSON의 `total_including_auxiliary.total_tokens`다. 입력과 출력을 더한 값이고, 한 작업에서 모델을 여러 번 부른 것도 들어 있다
- Hermes의 설정은 바꾸지 않는다. 필요한 것은 호출마다 인자로 준다
- v3 실험실: 받아 간 작업에 `model`이나 `provider`가 있으면 종류와 환경 변수에 상관없이 그것으로 부르고, 실제로 부른 모델을 결과나 실패에 실어 보낸다. 작업 한 줄의 기록에도 모델을 적는다. 넣기가 정한 모델로 부른 작업의 Hermes 실패는 아래의 "잇달아 세 번"에 세지 않는다. 모델 이름이 틀리면 Hermes가 2로 끝나는데(2026-12-08 확인), 작업꾼이 내려가면 그 넣기가 대기로 남아 다음 넣기를 받지 못한다. 세지 않으면 그 넣기의 작업이 세 번씩 실패로 굳고 넣기가 끝난다
- 모델은 종류마다 고른다(`server/yomori/agent/prompts.py`의 `MODELS`와 `model()`). `kanji_readings`는 `gpt-5.6-terra`이고, 거기에 없는 종류는 `gpt-5.6-luna`다
- `--reasoning`은 그 호출의 추론의 세기다. 주지 않으면 Hermes의 설정대로 돈다. `relate`에만 `medium`을 준다(`server/yomori/agent/prompts.py`의 `REASONING`). 설정대로 돌리면 토큰의 절반 넘게가 추론에 들어서다. 잰 값은 [yomori 에이전트 지시문](agent-prompts.md)의 "돌려 보며 확인할 것"에 있다
- 내리라는 신호를 받으면 하던 작업을 끝내고 결과를 보낸 뒤 내려간다. Hermes는 따로 떼어 띄우므로 Ctrl-C가 Hermes까지 가지 않는다
- Hermes 한 번을 기다리는 시간은 300초다(`--timeout`, `YOMORI_HERMES_TIMEOUT`). 서버가 작업을 되돌리는 10분보다 짧아야 한다. 넘으면 Hermes를 죽이고 `fail`을 보낸다
- 죽은 Hermes는 사용량 기록을 남기지 않는다. 2026-11-29에 2.5초 뒤 SIGKILL, SIGTERM, SIGINT로 멈춰 보았고 셋 다 파일이 없었다. 보낸 글은 이미 모델에 갔으므로 0으로 세지 않고 어림해 싣는다. 늘 실리는 2,500에 글의 글자 수를 더한 값이다. 글자 하나를 토큰 하나로 친 넉넉한 값이다(실제로는 3,900자가 1,800 토큰쯤이었다)
- 서버에 닿지 않으면 죽지 않고 30초 뒤에 다시 부른다. 끝난 작업의 결과를 보낼 때 서버에 닿지 않으면 10초씩 쉬며 여섯 번까지 다시 보낸다. 서버를 내렸다 올리는 사이의 결과와 토큰을 버리지 않으려는 것이다. 끝내 보내지 못한 작업은 10분 뒤 큐로 돌아가고, 그 시도의 토큰은 세지 못한다
- Hermes가 잇달아 세 번 답을 내지 못하면(0이 아닌 종료, 시간 초과) 작업꾼이 스스로 내려간다. 한도가 떨어졌거나 모델에 닿지 않는 동안 큐의 작업이 차례로 세 번씩 실패로 굳는 것을 막으려는 것이다. 되돌아간 작업은 들어온 순서대로 다시 맨 앞에 서므로, 그때 실패로 굳는 것은 맨 앞의 작업 하나다. 모양이 틀린 답이나 JSON이 아닌 답은 여기에 세지 않는다
- 띄울 때 hermes를 찾지 못하면 작업을 받지 않고 끝난다
- `--kinds check_words,merge_glosses`는 그 종류만 받고, `--max-tasks 10`은 열 개를 하고 내려가고, `--until-empty`는 받을 것이 없으면 내려간다. 서버의 주소는 `--server`(기본은 `YOMORI_HOST`, `YOMORI_PORT`), hermes의 자리는 `--hermes`(`YOMORI_HERMES_BIN`)로 준다
- 작업 하나에 한 줄을 표준 출력에 적는다. 파일로 남기지 않는다
- v3: MCP 서버의 도구를 쓰는 작업(방식 A의 도구 종류, 방식 B의 `card_agent`)은 프로필 `yomori`(`-p yomori`)로 부르고 `-t`에 그 방식의 MCP 서버(`yomori-a`, `yomori-b`)를 준다. `YOMORI_MCP_SERVER`를 주면 그 등록 이름을 대신 쓴다. 비교 실험(`tools/experiment`)의 작업꾼이 실험 서버(8752, 8753)를 가리키는 `yomori-exp-a`, `yomori-exp-b`를 쓸 때다. 작업꾼 하나는 서버 하나만 받고 MCP 서버는 방식과 상관없이 같은 도구를 내므로 이름 하나면 된다. 실험실의 넣기마다의 작업꾼은 그 서버의 포트를 가리키는 `yomori-lab-<포트>`(8771~8780)로 부른다

Hermes가 세 주소를 직접 부르는 방식은 쓰지 않는다. 2026-11-29에 둘 다 돌려 보았다(`changes/archive/01-hermes-spike`). 직접 부르면 같은 작업 하나에 토큰이 네 배쯤 들고, 쓴 토큰을 Hermes가 스스로 알 수 없어 `tokens`를 채우지 못하고, Hermes에 터미널을 열어 주거나 다른 프로젝트와 함께 쓰는 설정에 도구를 등록해야 한다.

04에서 실제 노트로 잰 것(2026-11-29, 21번 모두 처음에 모양이 맞았다)

| 작업 | 한 번에 | 토큰 | 시간 |
| --- | --- | --- | --- |
| `check_words` | 카드 한 장(단어 2~18개). 23부터는 다섯 장을 묶는다(아래) | 3.6k~4.9k | 3~8초 |
| `reading_type` | 단어 20개 | 10k~12k | 43~54초 |
| `merge_glosses` | 단어 하나 | 3.3k~3.7k | 3~5초 |
| `kanji_meaning` | 한자 20자 | 5.3k~5.4k | 6~7초 |

23에서 같은 카드 스무 장(단어 126개)을 묶음 크기만 바꿔 잰 `check_words`(2026-11-29). 다섯 장을 쓴다. 표와 견준 의심은 `changes/archive/23-polish/proposal.md`의 "결과"에 있다

| 묶음 | 호출 | 토큰 | 호출마다 | 시간 |
| --- | --- | --- | --- | --- |
| 한 장 | 20 | 79,447 | 3.5k~4.6k | 2~6초 |
| 다섯 장 | 4 | 27,943 | 5.9k~9.7k | 6~39초 |
| 열 장 | 2 | 42,816 | 9.3k, 33.5k | 22초, 49초 |

### 에이전트의 도구 (v3)

MCP 도구 층(`python -m yomori.mcp`)이 부르는 주소다. 본체는 `server/yomori/tools.py`에 있다.

`POST /api/tools/{name}`

- 본문은 `{"task_id": 정수, ...그 도구의 인자}`다. 응답은 `{"ok": bool, "result": ..., "message": str|null}`이다
- 도구가 일을 하지 않으면(인자가 없거나 종류가 틀렸다, 그런 단어가 없다, 예문이 검사에 어긋났다) 200에 `ok: false`이고 `message`에 이유가 있다. 도구가 오류를 내도(사전 파일이 없다 따위) 같다. 그때까지 쓴 것은 되돌리고 `message`는 `도구가 오류를 냈다: ...`다
- 작업이 `진행 중`이 아니거나 방식이 A, B가 아니면(v2의 작업) 409 `task_not_active`이고 아무것도 쓰지 않는다. 다른 작업의 번호를 잘못 대어도 그 작업에 쓰지 않으려는 것이다. 없는 작업은 404 `not_found`, 없는 도구는 404 `unknown_tool`, `task_id`가 없으면 400 `bad_request`다. 이때도 응답에 `ok: false`, `code`, `message`가 있다
- 부를 때마다 `tool_call`에 한 줄을 남긴다(거절도). 한 작업의 호출이 60번(`TOOL_CALL_LIMIT`, B의 `card_agent`는 150번, `TOOL_CALL_LIMITS`)을 넘으면 429 `too_many_calls`이고 그 작업을 실패로 닫는다. 이유는 `도구 호출이 60번을 넘었다`(B는 150번)다
  - 호출 수는 이번 시도의 것만 센다. 작업을 받아 간 때(`claimed_at`)부터의 호출이다. 다시 시킨 작업은 앞 시도의 호출을 물려받지 않는다
  - 호출은 먼저 그 작업의 줄에 쓰기 잠금을 잡고 센다. 같은 작업에 동시에 온 호출도 차례로 세어져 위를 넘지 않고, 실패로 닫는 것도 한 번이다
- 읽기 도구(A와 B가 함께 쓴다)
  - `lookup_word(surface)` → `{"dictionary": [{reading, pos, en}], "words": [{id, reading, glosses}]}`. `words`는 단어장에 같은 표기가 있을 때
  - `lookup_kanji(char)` → `{on, kun, meaning_en, korean, card}`. `card`는 단어장의 한자(`{meaning, status, readings: [{kind, reading, surface?}]}`)이고 없으면 null이다. 한자 사전의 영어 뜻은 사전 파일에 넣지 않아서 `meaning_en`은 비어 있다
  - `find_related(word_id)` → `relate`의 후보와 같은 모양 `[{id, surface, reading, glosses, why}]`. 이미 이어진 짝만 뺀다
  - `check_example(word_id, sentence, reading)` → `{passes, reasons}`. `example`의 예문 거르기와 같은 규칙이다. 사전에 없는 읽기여서 확신하지 못하는 것은 통과하되 `reasons`에 그렇다고 적는다
- 쓰기 도구(B만 쓴다). 작업의 종류가 `card_agent`가 아니면 403 `not_allowed`다. 대상 단어는 그 작업의 카드(`input.kanji`)에 적힌 단어여야 하고 아니면 거절한다. 내가 적은 값(표기, 읽기, 뜻)을 바꾸는 도구는 없다
  - `read_card()` → `{kanji, meaning, words: [{id, surface, reading, glosses, reading_type, unknown_kanji}]}`. `reading_type`은 그 카드의 한자의 연결의 것이다. `unknown_kanji`는 그 단어의 한자 가운데 읽기 종류가 아직 `모름`인 것이다(案内의 内). 카드의 한자는 카드의 칸으로 정해지므로 `set_reading_type`으로 정할 것은 대개 이쪽이다
  - `propose_fix(word_id, field, suggestion, reason)` → `{fix_id}`. `field`는 읽기, 뜻, 표기다. 넣기의 검사와 같은 중복 규칙(`review.suspect`)으로 올리고 값은 바꾸지 않는다. 올리지 않았으면 거절한다
  - `set_reading_type(word_id, kanji, type)` → `{updated}`. `type`은 음독, 훈독, 특이다. 그 한자의 연결이 `모름`일 때만 받는다
  - `add_relation(word_a, word_b, kind, note)` → `{relation_id}`. `word_a`는 카드의 단어, `word_b`는 아무 단어다. 같은 단어, 이미 이어진 짝(종류를 가리지 않는다)은 거절한다. `created_by`는 에이전트다
  - `add_example(word_id, sentence, reading, korean, unsure)` → `{example_id, count}`. `check_example`을 통과하고 `korean`이 한글이어야 넣는다. 단어마다 셋까지이고 표현에는 넣지 않는다. 넣을 때의 표기, 읽기, 뜻의 지문(`source_hash`)을 함께 적는다

## 화면이 기기에 저장하는 것

서버를 거치지 않고 브라우저에 두는 것이다. API가 없다.

- 지나온 길의 나무 (`localStorage`의 `yomori.trail`)
- 마지막에 쓰던 고르는 화면 (`yomori.picker`)

## 미정

- 넣기를 화면에서도 시작할 수 있게 할 것인가. 지금은 Mac의 명령이 부른다. 노트가 Mac에 있어서 아이패드에서는 새 노트를 보낼 수 없다
