from datetime import datetime, timedelta, timezone

from web.database import db, ParserSchedule, ParserSource
from web.services import parsers_service


def test_due_sources_compares_utc_last_run_with_local_slot(app):
    with app.app_context():
        source = ParserSource(
            name='TZ-test',
            path='parserbl_1/AiF/AiF.py',
            enabled=True,
            interval_min=60,
            schedule_times='12:00',
        )
        db.session.add(source)
        db.session.flush()
        db.session.add(ParserSchedule(source_id=source.id, time='12:00', enabled=True))
        db.session.commit()
        source_id = source.id

        local_now = datetime(2026, 12, 3, 12, 30)
        local_tz = datetime.now().astimezone().tzinfo
        slot_utc = (
            datetime(2026, 12, 3, 12, 0)
            .replace(tzinfo=local_tz)
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )

        # Отработал уже после слота 12:00 — повторно не нужен.
        source.last_run_at = slot_utc + timedelta(minutes=1)
        db.session.commit()
        due_ids = {row.id for row in parsers_service.due_sources(local_now, limit=100)}
        assert source_id not in due_ids

        # Отработал до слота — должен быть в очереди.
        source.last_run_at = slot_utc - timedelta(minutes=1)
        db.session.commit()
        due_ids = {row.id for row in parsers_service.due_sources(local_now, limit=100)}
        assert source_id in due_ids

        db.session.delete(source)
        db.session.commit()
