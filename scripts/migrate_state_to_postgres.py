"""
Миграция состояния GeNA из SQLite в PostgreSQL.

Переносит таблицы пользователей, архива, настроек, расписаний, задач
и Telegram-каталога. Исходные данные не изменяются.

Использование:
    python scripts/migrate_state_to_postgres.py --target "postgresql+psycopg2://..."
    python scripts/migrate_state_to_postgres.py --target "sqlite:///tmp/migrated.db"  # проверка

Целевая БД должна быть пустой или совместимой; по умолчанию используется merge.
"""

import argparse
import os
import sys

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from web.database import (
    AppSettings,
    FewShotExample,
    Job,
    ParserRun,
    ParserSchedule,
    ParserSource,
    ReportArchive,
    Schedule,
    TgChannel,
    TgPost,
    User,
    _ensure_schema,
    db,
)

# Порядок важен для внешних ключей.
MODELS = [
    User,
    AppSettings,
    FewShotExample,
    ReportArchive,
    Schedule,
    Job,
    ParserSource,
    ParserSchedule,
    ParserRun,
    TgChannel,
    TgPost,
]


def row_to_dict(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def reset_sequences(engine):
    """После переноса явных id сдвигаем SERIAL-последовательности PostgreSQL."""
    if engine.dialect.name != 'postgresql':
        return
    from sqlalchemy import text

    with engine.begin() as conn:
        rows = conn.execute(text(
            "select table_name from information_schema.columns "
            "where table_schema='public' and column_name='id' "
            "and data_type in ('integer','bigint') order by table_name"
        )).fetchall()
        for (table,) in rows:
            sequence = conn.execute(text(
                "select pg_get_serial_sequence(:t, 'id')"
            ), {'t': table}).scalar()
            if not sequence:
                continue
            conn.execute(text(
                f'select setval(cast(:seq as regclass), '
                f'coalesce((select max(id) from "{table}"), 0) + 1, false)'
            ), {'seq': sequence})
            print(f'  sequence: {table} -> {sequence}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', default='sqlite:///' + os.path.abspath('web/gena.db'))
    parser.add_argument('--target', default=os.environ.get('GENA_STATE_DB', ''))
    parser.add_argument('--skip-telegram', action='store_true')
    args = parser.parse_args()

    if not args.target:
        raise SystemExit('Укажите --target или GENA_STATE_DB')

    source_engine = create_engine(args.source)
    target_engine = create_engine(args.target)
    source_tables = set(inspect(source_engine).get_table_names())

    print(f'Источник: {args.source}')
    print(f'Цель:     {args.target}')

    base = db.Model
    base.metadata.create_all(target_engine)
    _ensure_schema(target_engine)

    total = 0
    with Session(source_engine) as source, Session(target_engine) as target:
        for model in MODELS:
            table = model.__tablename__
            if table not in source_tables:
                print(f'  {table}: нет в источнике, пропуск')
                continue
            if args.skip_telegram and model in (TgChannel, TgPost):
                print(f'  {table}: пропущено (--skip-telegram)')
                continue

            rows = source.query(model).all()
            for row in rows:
                target.merge(model(**row_to_dict(row)))
            target.commit()
            total += len(rows)
            print(f'  {table}: {len(rows)}')

    reset_sequences(target_engine)
    print(f'Готово: {total} строк перенесено.')


if __name__ == '__main__':
    main()
