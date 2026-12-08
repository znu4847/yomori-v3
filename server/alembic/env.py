from alembic import context

from yomori import models
from yomori.db import UTCDateTime, make_engine


def render_item(kind, item, _autogen_context):
    if kind == "type" and isinstance(item, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations() -> None:
    engine = make_engine()
    options = {
        "target_metadata": models.Base.metadata,
        "render_as_batch": True,
        "compare_server_default": True,
        "render_item": render_item,
    }
    try:
        if context.is_offline_mode():
            context.configure(url=engine.url, literal_binds=True, **options)
            with context.begin_transaction():
                context.run_migrations()
        else:
            with engine.connect() as connection:
                # 배치 마이그레이션의 DROP이 자식 행의 외래 키 동작을 일으키지 않게 한다.
                connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
                connection.commit()
                context.configure(connection=connection, **options)
                with context.begin_transaction():
                    context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
