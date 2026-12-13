KANJI_STATUS = ("등록", "임시")
KANJI_READING_KIND = ("음", "훈")
# 한자 읽기를 누가 적었는가. 사전과 에이전트는 임시 한자의 음훈을 채운 것이다(35, 2026-12-05).
# 사전은 상용한자표에서 코드가 옮긴 것, 에이전트는 상용한자가 아닌 한자의 것을 한자 사전의 후보에서 고른 것이다.
KANJI_READING_WRITTEN_BY = ("옮겨 적음", "에이전트", "사전")
WORD_SOURCE = ("책", "어휘 노트", "메모", "화면 입력", "추천", "표현 노트", "표현 입력")
# 표현인 단어의 출처. 표현 노트에 적은 것과 화면에서 표현으로 넣은 것이다. 표현인지는 이것으로만 가린다.
EXPRESSION_SOURCES = ("표현 노트", "표현 입력")
GLOSS_WRITTEN_BY = ("옮겨 적음", "에이전트")
MEMO_KIND = ("같은 훈 다른 한자", "비슷한 말 비교", "설명", "단어 자료")
WORD_KANJI_READING_TYPE = ("음독", "훈독", "특", "모름")
CATEGORY_ASSIGNED_BY = ("나", "에이전트")
MEMO_LINKED_BY = ("카드 링크", "다루는 것")
WORD_RELATION_KIND = ("동의", "유의", "반의")
RELATION_CREATED_BY = ("에이전트", "나")
TASK_STATUS = ("대기", "진행 중", "끝남", "실패")
TASK_ORIGIN = ("넣기", "화면 입력")
# v3: 넣기와 작업이 어느 방식으로 도는가. v2는 판단만, A는 작업 안에서 도구를, B는 카드당 에이전트다.
# C는 형식에 따라 길이 갈린다(`yomori/routes.py`). 한자 카드는 B와 같고, 어휘와 표현은 한자 에이전트와 단어 에이전트다.
AGENT_MODES = ("v2", "A", "B", "C")
# v3 노트 넣기: 넣기(워크플로)가 어디서 왔나. 화면에서 올린 파일, 붙여넣은 글, 노트 폴더 전체(Mac의 명령, 실험실)다
RUN_SOURCE = ("file", "paste", "folder")
# v3 노트 넣기: 화면에서 넣은 노트의 형식. 판별기(jev)의 선택지에는 이것과 "not_study"(학습 노트가 아님)가 있다
NOTE_FORMAT = ("kanji_card", "vocab", "expression")
# v3 노트 넣기: 형식을 누가 정했나. 판별기의 확률이 선을 넘어 서버가 정한 것, 사람이 고른 것
FORMAT_DECIDED_BY = ("auto", "person")
# v3 노트 넣기: 줄의 상태. 노트 폴더의 넣기는 줄을 거치지 않아 비어 있다
RUN_QUEUE = ("queued", "started", "canceled")
# v3: 에이전트 흐름의 줄. 지시문, 에이전트의 말, 도구 호출, 도구 결과, 서버 거절, 마지막 답, 시도의 오류
AGENT_EVENT_TYPE = ("prompt", "speech", "call", "result", "refused", "final", "error")
# v3: 판정의 대상과 답
JUDGMENT_TARGET = ("fix", "relation", "example")
# 애매: 맞다 틀리다 가르기 어려운 것. 성공률(맞음 / 맞음+틀림)에는 들지 않고 따로 센다
JUDGMENT_VERDICT = ("맞음", "틀림", "애매")
INTAKE_STEP = ("뜻 쓰기", "한자 연결", "임시 한자", "카테고리", "메모", "관련 단어")
INTAKE_STATUS = ("진행 중", "대기", "불가", "끝남")
SUGGESTED_CATEGORY_STATUS = ("대기", "추가함", "버림")
FIX_FIELD = ("읽기", "뜻", "표기", "줄", "그 밖", "붙는 꼴", "예문", "문형")
FIX_FOUND_BY = ("코드", "에이전트")
FIX_STATUS = ("대기", "고침", "맞음")
FIX_NOTE_STATUS = ("대기", "적용함", "적용 못 함", "해당 없음")
QUIZ_TYPE = (
    "reading", "meaning", "surface", "category", "synonym", "antonym", "kanji", "blank", "underline",
    "listening", "arrange", "pattern",
)
EXAMPLE_WRITTEN_BY = ("에이전트", "나")
