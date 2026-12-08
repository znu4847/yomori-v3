import json

from fastapi import FastAPI
from sqladmin import Admin, ModelView
from sqladmin.fields import JSONField
from sqladmin.filters import BooleanFilter
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from yomori import models


class EditableJSONField(JSONField):
    def _value(self) -> str:
        if self.raw_data:
            return self.raw_data[0]
        # 빈 목록과 값이 없는 칸을 구분한다.
        return "" if self.data is None else json.dumps(self.data, ensure_ascii=False)


class TableAdmin(ModelView):
    form_excluded_columns = ["created_at", "updated_at"]
    can_export = False


class EditedAdmin(TableAdmin):
    form_excluded_columns = [*TableAdmin.form_excluded_columns, "edited"]

    async def on_model_change(self, data, model, is_created, request) -> None:
        data["edited"] = not is_created


class KanjiAdmin(EditedAdmin, model=models.Kanji):
    name = name_plural = "한자"
    column_list = ["char", "book_id", "meaning", "status", "needs_review", "edited"]
    column_searchable_list = ["char", "meaning"]
    column_filters = [BooleanFilter(models.Kanji.needs_review)]


class KanjiReadingAdmin(EditedAdmin, model=models.KanjiReading):
    name = name_plural = "한자 읽기"
    column_list = ["kanji", "kind", "reading", "surface", "written_by", "edited"]


class WordAdmin(EditedAdmin, model=models.Word):
    name = name_plural = "단어"
    column_list = ["surface", "reading", "pos", "source", "needs_review", "edited"]
    column_searchable_list = ["surface", "reading", "review_note"]
    column_filters = [BooleanFilter(models.Word.needs_review)]
    # 표현 노트의 "비슷한 것". 글의 목록이다.
    form_overrides = {"similar": EditableJSONField}

    def search_query(self, stmt, term):
        pattern = f"%{term}%"
        gloss_matches = select(models.WordGloss.id).where(
            models.WordGloss.word_id == models.Word.id,
            models.WordGloss.gloss.ilike(pattern),
        ).exists()
        return stmt.where(or_(
            models.Word.surface.ilike(pattern),
            models.Word.reading.ilike(pattern),
            models.Word.review_note.ilike(pattern),
            gloss_matches,
        ))


class WordGlossAdmin(EditedAdmin, model=models.WordGloss):
    name = name_plural = "단어 뜻"
    column_list = ["word", "position", "gloss", "written_by", "edited"]
    form_excluded_columns = [*EditedAdmin.form_excluded_columns, "gloss_key"]


class ExampleAdmin(EditedAdmin, model=models.Example):
    name = name_plural = "예문"
    column_list = ["word", "sentence", "korean", "written_by", "note_order", "unsure", "edited"]
    column_searchable_list = ["sentence", "korean"]
    column_filters = [BooleanFilter(models.Example.unsure)]
    form_excluded_columns = [*EditedAdmin.form_excluded_columns, "source_hash"]

    async def on_model_change(self, data, model, is_created, request) -> None:
        await super().on_model_change(data, model, is_created, request)
        # 관리 화면에서 새로 만든 예문은 내가 쓴 것이다. 에이전트가 덮지 않는다.
        if is_created:
            data["written_by"] = "나"


class CategoryAdmin(EditedAdmin, model=models.Category):
    name = name_plural = "카테고리"
    column_list = ["name", "edited"]


class MemoAdmin(EditedAdmin, model=models.Memo):
    name = name_plural = "메모"
    column_list = ["slug", "kind", "edited"]
    form_overrides = {"additions": EditableJSONField}


class WordKanjiAdmin(EditedAdmin, model=models.WordKanji):
    name = name_plural = "단어-한자 연결"
    column_list = ["word", "kanji", "position", "reading_type", "card_order", "edited"]


class WordCategoryAdmin(EditedAdmin, model=models.WordCategory):
    name = name_plural = "단어-카테고리 연결"
    column_list = ["word", "category", "assigned_by", "edited"]


class MemoLinkAdmin(EditedAdmin, model=models.MemoLink):
    name = name_plural = "메모 연결"
    column_list = ["memo", "kanji", "word", "linked_by", "edited"]


class WordRelationAdmin(EditedAdmin, model=models.WordRelation):
    name = name_plural = "단어-단어 관계"
    column_list = ["word_a", "word_b", "kind", "created_by", "edited"]


class RunAdmin(TableAdmin, model=models.Run):
    name = name_plural = "실행 기록"
    column_list = ["id", "started_at", "finished_at", "created", "updated", "skipped", "tokens"]
    form_overrides = {"report": EditableJSONField}


class TaskAdmin(TableAdmin, model=models.Task):
    name = name_plural = "작업"
    column_list = ["id", "kind", "mode", "target", "status", "origin", "attempts", "created_at"]
    form_overrides = dict.fromkeys(["target", "input", "output"], EditableJSONField)


class IntakeAdmin(TableAdmin, model=models.Intake):
    name = name_plural = "화면 입력"
    column_list = ["surface", "reading", "status", "step", "word", "created_at"]
    form_overrides = {"categories": EditableJSONField}


class SuggestedCategoryAdmin(TableAdmin, model=models.SuggestedCategory):
    name = name_plural = "추천된 카테고리"
    column_list = ["name", "examples", "status"]
    form_overrides = {"examples": EditableJSONField}


class TokenUseAdmin(TableAdmin, model=models.TokenUse):
    name = name_plural = "쓴 토큰"
    column_list = ["id", "task", "kind", "tokens", "used_at"]
    column_default_sort = ("id", True)


class FixAdmin(TableAdmin, model=models.Fix):
    name = name_plural = "고칠 후보"
    column_list = [
        "id", "word", "kanji", "grammar_item", "grammar_note", "field", "current", "suggestion", "found_by",
        "status", "note_status",
    ]
    column_default_sort = ("id", True)
    form_overrides = {"note_lines": EditableJSONField}


class GrammarNoteAdmin(EditedAdmin, model=models.GrammarNote):
    name = name_plural = "문법 노트"
    column_list = ["id", "title", "file", "needs_review", "edited"]


class GrammarItemAdmin(EditedAdmin, model=models.GrammarItem):
    name = name_plural = "문형"
    column_list = ["id", "note", "theme", "position", "pattern", "meaning", "needs_review", "edited"]
    column_default_sort = [("note_id", False), ("position", False)]
    # 체크(44)는 문법 페이지의 것이다. 관리 화면에서 고쳐 저장해도 그대로 둔다
    form_excluded_columns = [*EditedAdmin.form_excluded_columns, "marked", "marked_at"]


class GrammarExampleAdmin(EditedAdmin, model=models.GrammarExample):
    name = name_plural = "문형의 예문"
    column_list = ["id", "item", "sentence", "korean", "written_by", "unsure", "checked", "edited"]
    column_default_sort = ("id", True)
    form_overrides = {"pieces": EditableJSONField}
    form_excluded_columns = [*EditedAdmin.form_excluded_columns, "source_hash"]

    async def on_model_change(self, data, model, is_created, request) -> None:
        await super().on_model_change(data, model, is_created, request)
        # 관리 화면에서 새로 만든 예문은 내가 쓴 것이다. 에이전트가 지우거나 덮지 않는다.
        if is_created:
            data["written_by"] = "나"


class QuizMissAdmin(TableAdmin, model=models.QuizMiss):
    name = name_plural = "퀴즈에서 틀린 답"
    column_list = ["id", "word", "type", "picked", "cleared", "created_at"]
    column_default_sort = ("id", True)


class QuizTallyAdmin(TableAdmin, model=models.QuizTally):
    name = name_plural = "퀴즈의 기록"
    column_list = ["id", "word", "type", "asked", "right", "updated_at"]
    column_default_sort = ("updated_at", True)


class ReviewStateAdmin(TableAdmin, model=models.ReviewState):
    name = name_plural = "복습 상태"
    column_list = ["id", "word", "stage", "due", "reviewed_on", "updated_at"]
    column_default_sort = ("due", False)


class ReviewSettingAdmin(TableAdmin, model=models.ReviewSetting):
    name = name_plural = "복습 설정"
    column_list = ["id", "new_per_day", "daily_cap", "updated_at"]


class ReviewNewWordAdmin(TableAdmin, model=models.ReviewNewWord):
    name = name_plural = "들인 새 단어"
    column_list = ["id", "word", "day"]
    column_default_sort = ("id", True)


class RecommendationAdmin(TableAdmin, model=models.Recommendation):
    name = name_plural = "추천"
    column_list = ["id", "seed_key", "seeds", "task", "created_at"]
    column_default_sort = ("id", True)
    form_overrides = {"seeds": EditableJSONField, "dropped": EditableJSONField}


class RecommendationItemAdmin(TableAdmin, model=models.RecommendationItem):
    name = name_plural = "받은 추천"
    column_list = ["id", "recommendation", "surface", "reading", "reason", "word", "registered_at"]
    column_default_sort = ("id", True)
    form_overrides = {"glosses": EditableJSONField}


class ToolCallAdmin(TableAdmin, model=models.ToolCall):
    name = name_plural = "도구 호출"
    column_list = ["id", "task_id", "tool", "ok", "message", "created_at"]
    column_default_sort = ("id", True)
    form_overrides = {"arguments": EditableJSONField}


class JudgmentAdmin(TableAdmin, model=models.Judgment):
    name = name_plural = "판정"
    column_list = ["id", "run_id", "target", "target_id", "verdict", "created_at"]
    column_default_sort = ("id", True)


def mount_admin(app: FastAPI, sessions: sessionmaker[Session]) -> None:
    admin = Admin(app, session_maker=sessions, title="yomori 관리")
    for view in (
        KanjiAdmin, KanjiReadingAdmin, WordAdmin, WordGlossAdmin, ExampleAdmin, CategoryAdmin, MemoAdmin,
        WordKanjiAdmin, WordCategoryAdmin, MemoLinkAdmin, WordRelationAdmin,
        RunAdmin, TaskAdmin, IntakeAdmin, SuggestedCategoryAdmin, TokenUseAdmin, FixAdmin,
        QuizMissAdmin, QuizTallyAdmin, ReviewStateAdmin, ReviewSettingAdmin, ReviewNewWordAdmin, RecommendationAdmin, RecommendationItemAdmin,
        GrammarNoteAdmin, GrammarItemAdmin, GrammarExampleAdmin, ToolCallAdmin, JudgmentAdmin,
    ):
        # sqladmin은 세션을 클래스에 붙이므로 앱마다 클래스를 나눈다.
        admin.add_view(type(view.__name__, (view,), {}))
