from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from yomori import routes, values
from yomori.config import Settings
from yomori.db import utc_now
from yomori.importer.cards import (
    add_provisional, blank_meanings, card_positions, link_missing_kanji, load_readings, reading_candidates,
    save_cards, sync_card_links,
)
from yomori.importer.example import enqueue_examples
from yomori.importer.parse import Notes, exclude_kana_words, read_notes
from yomori.importer.relate import enqueue_relate, refresh_pending
from yomori.importer.report import ImportReport
from yomori.importer.tasks import BACKGROUND_KINDS, enqueue_tasks
from yomori.importer.words import Source, WordKey, collect_words, save_words
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.models import Kanji, Run, Word
from yomori.notefix import pending_texts
from yomori.review import propose_meaning, scan_misplaced


class ImportUnavailable(Exception):
    pass


def save_notes(session: Session, run: Run, notes: Notes, connection: Connection) -> ImportReport:
    report = ImportReport(unreadable=notes.unreadable, fixed=notes.fixed, excluded=notes.excluded)
    kanji, changed_cards, proposals = save_cards(session, notes.cards, report)
    groups = collect_words(notes)
    words, changed_words = save_words(session, groups, connection, report)
    add_provisional(session, kanji, changed_words, report)

    readings = load_readings(session) if changed_words else {}
    provisional = {
        char for item in changed_words for char in item.word.surface
        if char in kanji and kanji[char].status == "임시"
    }
    # 카드에도 뜻이 없어 빈 한자. 단어에서 생긴 한자처럼 에이전트가 사전을 참고해 채운다.
    blank = blank_meanings(kanji, changed_cards)
    dictionary = lookup_kanji({*provisional, *blank, *(char for char, _ in proposals)}, connection)
    for char, meaning in proposals:
        entry = dictionary.get(char)
        if propose_meaning(session, kanji[char], meaning, entry.korean if entry else None):
            report.needs_review.append({"kind": "kanji", "label": char, "note": kanji[char].review_note})
    positions = card_positions(notes.cards)
    unknown = link_missing_kanji(
        session, changed_words, kanji, reading_candidates(kanji, readings, dictionary), positions,
    )
    reading_changed = sync_card_links(session, changed_cards, kanji, positions, report)
    scan_misplaced(session)
    if changed_words or reading_changed or report.promoted_kanji or blank:
        imported_words = {key: words[key] for key in groups}
        enqueue_tasks(
            session, run, imported_words, changed_words, unknown, reading_changed, kanji, readings,
            dictionary, report, blank,
        )
    # v3 방식 B와 C: 에이전트(`card_agent`, `word_agent`)가 맡은 단어는 관련어와 예문도 에이전트가 쓴다.
    # 그 단어에는 뒤따르는 파이프라인을 올리지 않는다.
    if run.mode in routes.AGENT_ROUTE_MODES:
        # 앞의 넣기가 올려 둔 대기 중인 `relate`는 지금의 노트에 맞춘다. 바뀐 단어는 빼고 후보의 뜻은 새로 적는다.
        if changed_words:
            refresh_pending(session, {item.word.id for item in changed_words})
        # B는 한자 카드 전용이다. 어휘나 표현이 섞여 온 넣기(노트 폴더, 실험실)에서 그 단어는 표에 없어 v2의 길로 간다.
        # 검사와 읽기 종류는 `enqueue_tasks`가 올렸다. 관련어와 예문이 빠지지 않게 여기서 올린다.
        # 이번에 새로 넣거나 바뀐 단어만이다. 전부터 있던 어휘는 건드리지 않아, 카드만 바뀐 넣기는 전과 같다.
        # 단어의 묶음은 처음 적힌 곳이 정한다(`enqueue_tasks`와 같다).
        rest = [
            item for item in changed_words
            if not routes.agents_for(run.mode, next(iter(item.sources.values())).format)
        ]
        if rest:
            rest_words = [item.word for item in rest]
            enqueue_relate(session, run, rest_words, rest, report)
            enqueue_examples(session, rest_words, run=run, report=report)
        return report
    enqueue_relate(session, run, [words[key] for key in groups], changed_words, report)
    # 예문은 노트의 단어만이 아니라 단어장 전체를 본다.
    enqueue_examples(session, run=run, report=report)
    return report


def kanji_dictionary_missing(settings: Settings) -> bool:
    try:
        with open_dictionary(settings.dictionary_path) as connection:
            return not has_kanji_dictionary(connection)
    except SQLAlchemyError:
        # 읽을 수 없는 사전 파일은 넣다가 난 오류로 다룬다. 실행 기록에 남는다.
        return False


def run_import(
    session: Session, settings: Settings, mode: str = "v2", *,
    model: str | None = None, provider: str | None = None, memo: str | None = None, run: Run | None = None,
) -> Run:
    """`model`, `provider`, `memo`는 v3 실험실의 것이다. 모델과 공급자는 이 넣기의 작업을 부를 때 쓴다(큐가 내준다).

    `run`은 v3 노트 넣기의 줄이 이미 만들어 둔 실행 기록이다. 주면 새로 만들지 않고 그것으로 넣는다(방식도 그것의 것).
    """
    if not settings.notes_dir.is_dir():
        raise ImportUnavailable(f"노트 폴더가 없습니다: {settings.notes_dir}")
    if not settings.dictionary_path.is_file():
        raise ImportUnavailable(f"사전 파일이 없습니다: {settings.dictionary_path}")
    if kanji_dictionary_missing(settings):
        raise ImportUnavailable("사전 파일에 한자 사전이 없습니다. python -m yomori.kanjidic.load를 실행해야 합니다")

    # 넣기의 코드는 조회하기 전에 고친 것을 저절로 내보내는 세션을 전제로 한다.
    # 앱의 세션은 sqladmin이 그것을 꺼 두므로 넣는 동안만 켠다.
    autoflush, session.autoflush = session.autoflush, True
    if run is not None:
        mode = run.mode
    if mode not in values.AGENT_MODES:
        raise ValueError(f"모르는 방식: {mode}")
    if run is None:
        run = Run(mode=mode, model=model, provider=provider, memo=memo)
        session.add(run)
        session.commit()
    try:
        texts = pending_texts(session, settings.notes_dir)
        notes = read_notes(settings.notes_dir, texts)
        # 표기에 한자가 없는 단어와 표현은 넣지 않는다. 등록도, 검사·관련어·예문 작업도 없다. 명세 "v3 워크플로"
        exclude_kana_words(notes)
        with open_dictionary(settings.dictionary_path) as connection:
            report = save_notes(session, run, notes, connection)
        run.created = report.total("created")
        run.updated = report.total("updated")
        run.skipped = report.total("skipped")
        run.report = asdict(report)
        # 뒤에서 도는 종류(예문)만 올린 넣기는 그 자리에서 끝난 것이다.
        if not any(count for kind, count in report.tasks.items() if kind not in BACKGROUND_KINDS):
            run.finished_at = utc_now()
        session.commit()
    except Exception as exc:
        session.rollback()
        run.report = {"error": str(exc)}
        session.commit()
        raise
    finally:
        session.autoflush = autoflush
    return run
