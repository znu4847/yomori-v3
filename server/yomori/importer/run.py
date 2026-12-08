from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from yomori import values
from yomori.config import Settings
from yomori.db import utc_now
from yomori.importer.categorize import enqueue_categorize
from yomori.importer.cards import (
    add_provisional, card_positions, link_missing_kanji, load_readings, reading_candidates, save_cards,
    sync_card_links,
)
from yomori.importer.example import enqueue_examples
from yomori.importer.expressions import link_similar
from yomori.importer.grammar import enqueue_check_grammar, save_grammar
from yomori.importer.grammar_detail import enqueue_details
from yomori.importer.grammar_example import enqueue_example_checks, enqueue_grammar_examples
from yomori.importer.grammar_parse import read_grammar
from yomori.importer.memos import enqueue_memo_tasks
from yomori.importer.parse import Notes, read_notes
from yomori.importer.relate import enqueue_relate, refresh_pending
from yomori.importer.report import ImportReport
from yomori.importer.tasks import BACKGROUND_KINDS, enqueue_tasks
from yomori.importer.words import Source, WordKey, collect_words, save_words
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.models import Category, Kanji, Memo, MemoLink, Run, Word, WordCategory
from yomori.notefix import pending_texts
from yomori.review import scan_misplaced


class ImportUnavailable(Exception):
    pass


def save_categories(session: Session, notes: Notes, report: ImportReport) -> dict[str, Category]:
    categories = {row.name: row for row in session.scalars(select(Category))}
    names = [*notes.categories, *(note.category for note in [*notes.vocabulary, *notes.expressions])]
    for name in dict.fromkeys(names):
        if name in categories:
            report.count("category", "skipped")
        else:
            row = categories[name] = Category(name=name)
            session.add(row)
            report.count("category", "created")
    return categories


def save_memos(session: Session, notes: Notes, report: ImportReport) -> dict[str, Memo]:
    memos = {row.slug: row for row in session.scalars(select(Memo))}
    for note in notes.memos:
        row = memos.get(note.slug)
        if row is None:
            row = memos[note.slug] = Memo(slug=note.slug, original=note.original, source_hash=note.source_hash)
            session.add(row)
            report.count("memo", "created")
        elif row.source_hash == note.source_hash:
            report.count("memo", "skipped")
        else:
            row.original, row.source_hash = note.original, note.source_hash
            report.count("memo", "updated")
            if row.edited:
                report.keep("memo", note.slug, "원본이 바뀌었다. 정리본은 다시 만들지 않는다")
    return memos


def link_categories(
    session: Session, groups: dict[WordKey, dict[str, Source]], words: dict[WordKey, Word],
    categories: dict[str, Category],
) -> None:
    links = {(row.word_id, row.category_id): row for row in session.scalars(select(WordCategory))}
    for key, sources in groups.items():
        word = words[key]
        for source in sources.values():
            if source.category is None:
                continue
            category = categories[source.category]
            pair = word.id, category.id
            row = links.get(pair)
            if row is None:
                row = links[pair] = WordCategory(word=word, category=category, assigned_by="나")
                session.add(row)
            elif row.assigned_by == "에이전트" and not row.edited:
                row.assigned_by = "나"


def link_memos(
    session: Session, notes: Notes, kanji: dict[str, Kanji], memos: dict[str, Memo], report: ImportReport,
) -> None:
    links = set(session.execute(
        select(MemoLink.memo_id, MemoLink.kanji_id).where(MemoLink.linked_by == "카드 링크")
    ))
    memo_names = {note.slug for note in notes.memos}
    for card in notes.cards:
        for link in card.links:
            if link.name not in memo_names:
                report.missing_memos.append({"file": card.file, "line": link.line, "name": link.name})
            memo = memos.get(link.name)
            if memo is None:
                continue
            pair = memo.id, kanji[card.char].id
            if pair not in links:
                session.add(MemoLink(memo_id=pair[0], kanji_id=pair[1], linked_by="카드 링크"))
                links.add(pair)


def save_notes(session: Session, run: Run, notes: Notes, connection: Connection) -> ImportReport:
    report = ImportReport(unreadable=notes.unreadable, fixed=notes.fixed)
    categories = save_categories(session, notes, report)
    memos = save_memos(session, notes, report)
    kanji, changed_cards = save_cards(session, notes.cards, report)
    groups = collect_words(notes)
    words, changed_words = save_words(session, groups, connection, report)
    add_provisional(session, kanji, changed_words, report)

    readings = load_readings(session) if changed_words else {}
    provisional = {
        char for item in changed_words for char in item.word.surface
        if char in kanji and kanji[char].status == "임시"
    }
    dictionary = lookup_kanji(provisional, connection)
    positions = card_positions(notes.cards)
    unknown = link_missing_kanji(
        session, changed_words, kanji, reading_candidates(kanji, readings, dictionary), positions,
    )
    reading_changed = sync_card_links(session, changed_cards, kanji, positions, report)
    link_categories(session, groups, words, categories)
    link_similar(session)
    link_memos(session, notes, kanji, memos, report)
    scan_misplaced(session)
    if changed_words or reading_changed or report.promoted_kanji:
        imported_words = {key: words[key] for key in groups}
        enqueue_tasks(
            session, run, imported_words, changed_words, unknown, reading_changed, kanji, readings,
            dictionary, report,
        )
    enqueue_categorize(session, run, [words[key] for key in groups], changed_words, report)
    enqueue_memo_tasks(session, run, memos, report)
    # v3 방식 B의 넣기는 관련어와 예문을 카드의 에이전트(`card_agent`)가 쓴다. 뒤따르는 파이프라인은 올리지 않는다.
    if run.mode == "B":
        # 앞의 넣기가 올려 둔 대기 중인 `relate`는 지금의 노트에 맞춘다. 바뀐 단어는 빼고 후보의 뜻은 새로 적는다.
        if changed_words:
            refresh_pending(session, {item.word.id for item in changed_words})
        return report
    enqueue_relate(session, run, [words[key] for key in groups], changed_words, report)
    # 예문은 노트의 단어만이 아니라 단어장 전체를 본다. 화면에서 넣은 단어와 메모에서 옮긴 단어도 여기서 채워진다.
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
    model: str | None = None, provider: str | None = None, memo: str | None = None,
) -> Run:
    """`model`, `provider`, `memo`는 v3 실험실의 것이다. 모델과 공급자는 이 넣기의 작업을 부를 때 쓴다(큐가 내준다)."""
    if not settings.notes_dir.is_dir():
        raise ImportUnavailable(f"노트 폴더가 없다: {settings.notes_dir}")
    if not settings.dictionary_path.is_file():
        raise ImportUnavailable(f"사전 파일이 없다: {settings.dictionary_path}")
    if kanji_dictionary_missing(settings):
        raise ImportUnavailable("사전 파일에 한자 사전이 없다. python -m yomori.kanjidic.load를 실행한다")

    # 넣기의 코드는 조회하기 전에 고친 것을 저절로 내보내는 세션을 전제로 한다.
    # 앱의 세션은 sqladmin이 그것을 꺼 두므로 넣는 동안만 켠다.
    autoflush, session.autoflush = session.autoflush, True
    if mode not in values.AGENT_MODES:
        raise ValueError(f"모르는 방식: {mode}")
    run = Run(mode=mode, model=model, provider=provider, memo=memo)
    session.add(run)
    session.commit()
    try:
        texts = pending_texts(session, settings.notes_dir)
        notes = read_notes(settings.notes_dir, texts)
        grammar = read_grammar(settings.notes_dir, texts)
        with open_dictionary(settings.dictionary_path) as connection:
            report = save_notes(session, run, notes, connection)
        save_grammar(session, grammar, report)
        enqueue_check_grammar(session, run, report)
        # 검사를 마친 문형의 한자 표기와 후리가나. 이번에 검사에 올린 노트는 검사가 끝날 때 올린다.
        enqueue_details(session, run_id=run.id, report=report)
        # 예문(40). 오류를 다 고치고 한자 표기를 받은 문형에 쓰고, 넣은 예문을 다시 본다.
        enqueue_grammar_examples(session, run_id=run.id, report=report)
        enqueue_example_checks(session, run_id=run.id, report=report)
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
