"""단어장 테이블을 만든다."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'category',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_category')),
        sa.UniqueConstraint('name', name=op.f('uq_category_name')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'kanji',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('char', sa.String(), nullable=False),
        sa.Column('book_id', sa.String(), nullable=True),
        sa.Column('meaning', sa.Text(), nullable=True),
        sa.Column(
            'status',
            sa.Enum(
                '등록', '임시',
                name='status', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('source_hash', sa.String(), nullable=True),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('needs_review', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('review_note', sa.Text(), nullable=True),
        sa.CheckConstraint('length(char) = 1', name=op.f('ck_kanji_char_length')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_kanji')),
        sa.UniqueConstraint('char', name=op.f('uq_kanji_char')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'memo',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('slug', sa.String(), nullable=False),
        sa.Column('original', sa.Text(), nullable=False),
        sa.Column('source_hash', sa.String(), nullable=True),
        sa.Column(
            'kind',
            sa.Enum(
                '같은 훈 다른 한자', '비슷한 말 비교', '설명', '단어 자료',
                name='kind', native_enum=False, create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('additions', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_memo')),
        sa.UniqueConstraint('slug', name=op.f('uq_memo_slug')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'run',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('updated', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('skipped', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('tokens', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('report', sa.JSON(none_as_null=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_run')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'suggested_category',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('examples', sa.JSON(none_as_null=True), nullable=False),
        sa.Column(
            'status',
            sa.Enum(
                '대기', '추가함', '버림',
                name='status', native_enum=False, create_constraint=True,
            ),
            server_default='대기',
            nullable=False,
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_suggested_category')),
        sa.UniqueConstraint('name', name=op.f('uq_suggested_category_name')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'kanji_reading',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('kanji_id', sa.Integer(), nullable=False),
        sa.Column(
            'kind',
            sa.Enum(
                '음', '훈',
                name='kind', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('reading', sa.String(), nullable=False),
        sa.Column('surface', sa.String(), server_default=sa.text("''"), nullable=False),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind != '음' OR surface = ''", name=op.f('ck_kanji_reading_on_reading_surface')),
        sa.ForeignKeyConstraint(
            ['kanji_id'], ['kanji.id'],
            name=op.f('fk_kanji_reading_kanji_id_kanji'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_kanji_reading')),
        sa.UniqueConstraint(
            'kanji_id', 'kind', 'reading', 'surface',
            name=op.f('uq_kanji_reading_kanji_id_kind_reading_surface'),
        ),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'word',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('surface', sa.String(), nullable=False),
        sa.Column('reading', sa.String(), nullable=False),
        sa.Column(
            'source',
            sa.Enum(
                '책', '어휘 노트', '메모', '화면 입력', '추천',
                name='source', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('source_memo_id', sa.Integer(), nullable=True),
        sa.Column('pos', sa.Text(), nullable=True),
        sa.Column('agent_done', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('needs_review', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('review_note', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ['source_memo_id'], ['memo.id'],
            name=op.f('fk_word_source_memo_id_memo'), ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_word')),
        sa.UniqueConstraint('surface', 'reading', name=op.f('uq_word_surface_reading')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'intake',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('surface', sa.String(), nullable=False),
        sa.Column('reading', sa.String(), nullable=True),
        sa.Column('categories', sa.JSON(none_as_null=True), server_default='[]', nullable=False),
        sa.Column('in_dict', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column(
            'step',
            sa.Enum(
                '뜻 쓰기', '한자 연결', '임시 한자', '카테고리', '메모', '관련 단어',
                name='step', native_enum=False, create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column(
            'status',
            sa.Enum(
                '진행 중', '대기', '불가', '끝남',
                name='status', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('word_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['word_id'], ['word.id'],
            name=op.f('fk_intake_word_id_word'), ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_intake')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'memo_link',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('memo_id', sa.Integer(), nullable=False),
        sa.Column('kanji_id', sa.Integer(), nullable=True),
        sa.Column('word_id', sa.Integer(), nullable=True),
        sa.Column(
            'linked_by',
            sa.Enum(
                '카드 링크', '다루는 것',
                name='linked_by', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('(kanji_id IS NULL) != (word_id IS NULL)', name=op.f('ck_memo_link_one_target')),
        sa.ForeignKeyConstraint(
            ['kanji_id'], ['kanji.id'],
            name=op.f('fk_memo_link_kanji_id_kanji'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['memo_id'], ['memo.id'],
            name=op.f('fk_memo_link_memo_id_memo'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['word_id'], ['word.id'],
            name=op.f('fk_memo_link_word_id_word'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_memo_link')),
        sa.UniqueConstraint(
            'memo_id', 'kanji_id', 'linked_by',
            name=op.f('uq_memo_link_memo_id_kanji_id_linked_by'),
        ),
        sa.UniqueConstraint(
            'memo_id', 'word_id', 'linked_by',
            name=op.f('uq_memo_link_memo_id_word_id_linked_by'),
        ),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'word_category',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('word_id', sa.Integer(), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column(
            'assigned_by',
            sa.Enum(
                '나', '에이전트',
                name='assigned_by', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['category_id'], ['category.id'],
            name=op.f('fk_word_category_category_id_category'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['word_id'], ['word.id'],
            name=op.f('fk_word_category_word_id_word'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_word_category')),
        sa.UniqueConstraint('word_id', 'category_id', name=op.f('uq_word_category_word_id_category_id')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'word_gloss',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('word_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('gloss', sa.Text(), nullable=False),
        sa.Column('gloss_key', sa.Text(), nullable=False),
        sa.Column(
            'written_by',
            sa.Enum(
                '옮겨 적음', '에이전트',
                name='written_by', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['word_id'], ['word.id'],
            name=op.f('fk_word_gloss_word_id_word'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_word_gloss')),
        sa.UniqueConstraint('word_id', 'gloss_key', name=op.f('uq_word_gloss_word_id_gloss_key')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'word_kanji',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('word_id', sa.Integer(), nullable=False),
        sa.Column('kanji_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column(
            'reading_type',
            sa.Enum(
                '음독', '훈독', '특', '모름',
                name='reading_type', native_enum=False, create_constraint=True,
            ),
            server_default='모름',
            nullable=False,
        ),
        sa.Column('card_order', sa.Integer(), nullable=True),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('position >= 1', name=op.f('ck_word_kanji_positive_position')),
        sa.ForeignKeyConstraint(
            ['kanji_id'], ['kanji.id'],
            name=op.f('fk_word_kanji_kanji_id_kanji'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['word_id'], ['word.id'],
            name=op.f('fk_word_kanji_word_id_word'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_word_kanji')),
        sa.UniqueConstraint('word_id', 'position', name=op.f('uq_word_kanji_word_id_position')),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'word_relation',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('word_a_id', sa.Integer(), nullable=False),
        sa.Column('word_b_id', sa.Integer(), nullable=False),
        sa.Column(
            'kind',
            sa.Enum(
                '동의', '유의', '반의',
                name='kind', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column(
            'created_by',
            sa.Enum(
                '에이전트', '나',
                name='created_by', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('edited', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('word_a_id < word_b_id', name=op.f('ck_word_relation_ordered_words')),
        sa.ForeignKeyConstraint(
            ['word_a_id'], ['word.id'],
            name=op.f('fk_word_relation_word_a_id_word'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['word_b_id'], ['word.id'],
            name=op.f('fk_word_relation_word_b_id_word'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_word_relation')),
        sa.UniqueConstraint(
            'word_a_id', 'word_b_id', 'kind',
            name=op.f('uq_word_relation_word_a_id_word_b_id_kind'),
        ),
        sqlite_autoincrement=True,
    )
    op.create_table(
        'task',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('target', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('input', sa.JSON(none_as_null=True), nullable=False),
        sa.Column('output', sa.JSON(none_as_null=True), nullable=True),
        sa.Column(
            'status',
            sa.Enum(
                '대기', '진행 중', '끝남', '실패',
                name='status', native_enum=False, create_constraint=True,
            ),
            server_default='대기',
            nullable=False,
        ),
        sa.Column(
            'origin',
            sa.Enum(
                '넣기', '화면 입력',
                name='origin', native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column('run_id', sa.Integer(), nullable=True),
        sa.Column('intake_id', sa.Integer(), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('tokens', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ['intake_id'], ['intake.id'],
            name=op.f('fk_task_intake_id_intake'), ondelete='SET NULL',
        ),
        sa.ForeignKeyConstraint(
            ['run_id'], ['run.id'],
            name=op.f('fk_task_run_id_run'), ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_task')),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table('task')
    op.drop_table('word_relation')
    op.drop_table('word_kanji')
    op.drop_table('word_gloss')
    op.drop_table('word_category')
    op.drop_table('memo_link')
    op.drop_table('intake')
    op.drop_table('word')
    op.drop_table('kanji_reading')
    op.drop_table('suggested_category')
    op.drop_table('run')
    op.drop_table('memo')
    op.drop_table('kanji')
    op.drop_table('category')
