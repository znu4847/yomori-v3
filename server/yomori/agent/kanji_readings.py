"""임시 한자의 음훈 `kanji_readings`의 모양 검사와 결과 넣기. 지시문은 `kanji_readings_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `kanji_readings`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list
from yomori.config import get_settings
from yomori.importer.kanji_readings import KIND
from yomori.models import Kanji, KanjiReading, Task

WRITTEN_BY = "에이전트"


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"readings"}, "출력")
    expect_list(output["readings"], "readings")
    for index, answer in enumerate(output["readings"], 1):
        where = f"readings의 {index}번째"
        expect(isinstance(answer, dict), f"{where}: 객체가 아니다")
        expect_keys(answer, {"char", "on", "kun"}, where)
    rows = task.input["kanji"]
    wanted = [row["char"] for row in rows]
    got = [answer["char"] for answer in output["readings"]]
    expect(got == wanted, f"readings: 한자가 입력의 순서와 다르다. 입력은 {''.join(wanted)}")
    for index, (answer, row) in enumerate(zip(output["readings"], rows), 1):
        where = f"readings의 {index}번째({row['char']})"
        expect_list(answer["on"], f"{where}의 on")
        expect_list(answer["kun"], f"{where}의 kun")
        for reading in answer["on"]:
            expect(reading in row["on"], f"{where}: on의 {reading!r}이 후보에 없다")
        expect(len(set(answer["on"])) == len(answer["on"]), f"{where}: on에 같은 것이 두 번 나온다")
        seen: list[Any] = []
        for kun in answer["kun"]:
            expect(isinstance(kun, dict), f"{where}: kun의 항목이 객체가 아니다")
            expect_keys(kun, {"surface", "reading"}, f"{where}의 kun")
            expect(kun in row["kun"], f"{where}: kun의 {kun['surface']!r} {kun['reading']!r}이 후보에 없다")
            expect(kun not in seen, f"{where}: kun에 같은 것이 두 번 나온다")
            seen.append(kun)


def apply(session: Session, task: Task, output: Any) -> None:
    # 설정을 끈 뒤에 끝난 작업은 넣지 않는다. 끈 동안은 큐가 이 종류를 내주지 않는다(`queue.claim`).
    if not get_settings().provisional_readings:
        return
    chars = [answer["char"] for answer in output["readings"]]
    found = {row.char: row for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))}
    for answer in output["readings"]:
        kanji = found.get(answer["char"])
        # 그 사이에 카드가 들어와 등록이 된 한자는 카드의 음훈이 정본이다.
        if kanji is None or kanji.status != "임시":
            continue
        existing = list(session.scalars(select(KanjiReading).where(KanjiReading.kanji_id == kanji.id)))
        # 옮겨 적은 읽기나 내가 고친 읽기가 있으면 그 한자는 건드리지 않는다.
        if any(row.written_by != WRITTEN_BY or row.edited for row in existing):
            continue
        wanted = [("음", reading, "") for reading in answer["on"]]
        wanted += [("훈", kun["reading"], kun["surface"]) for kun in answer["kun"]]
        current = {(row.kind, row.reading, row.surface): row for row in existing}
        for key, row in current.items():
            if key not in wanted:
                session.delete(row)
        for kind, reading, surface in wanted:
            if (kind, reading, surface) not in current:
                session.add(KanjiReading(kanji=kanji, kind=kind, reading=reading, surface=surface, written_by=WRITTEN_BY))
        session.flush()


HANDLERS[KIND] = Handler(check, apply)
