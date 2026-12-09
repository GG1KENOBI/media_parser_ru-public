"""
Планировщик автоматических сводок для Redis-режима.

Работает внутри worker-процесса. Расписания читаются из БД состояния,
задача ставится в Redis-очередь, поэтому рестарт web не прерывает сводку.
"""

import logging
import os
import threading
import time
import traceback
from datetime import datetime, timedelta

from sqlalchemy import or_

from .config import (
    TG_POSTS_INTERVAL_MIN,
    PARSER_BATCH,
    DELIVERY_SCHEDULER,
    EMAIL_CHECK_INTERVAL_MIN,
)
from .database import Job, ParserSource, Schedule, db
from .services.alerts import notify_alert
from .services.tasks import RedisTaskManager
from .services.report_service import resolve_user_id
from .services import (
    parsers_service, delivery_service, focus_report_service,
    uiml_export_service,
)


class Scheduler:
    def __init__(self, app, interval_seconds=30):
        self.app = app
        self.interval = interval_seconds
        self.manager = RedisTaskManager(os.environ['REDIS_URL'])
        self.manager.init_app(app)
        try:
            self.grace_hours = float(os.environ.get('SCHEDULE_GRACE_HOURS', '2'))
        except ValueError:
            self.grace_hours = 2.0
        self._last_parse_enqueue = None
        self._last_tg_enqueue = None
        self._last_email_check = None
        self._last_uiml_enqueue = None
        self._last_reconcile = None
        with app.app_context():
            parsers_service.seed_sources()
            parsers_service._apply_config_schedule()
            delivery_service.seed_sync_tasks()
            self._reconcile_stale_runs()
        uiml_export_service.reset_parser_activity()

    def start(self):
        thread = threading.Thread(target=self.run_forever, daemon=True, name='gena-scheduler')
        thread.start()
        return thread

    def run_forever(self):
        while True:
            time.sleep(self.interval)
            try:
                self.tick()
            except Exception:
                traceback.print_exc()

    def tick(self):
        with self.app.app_context():
            now = datetime.now()
            today = now.date().isoformat()
            for row in Schedule.query.filter_by(active=True).all():
                if row.last_fired_date == today:
                    continue
                try:
                    hh, mm = map(int, (row.run_time or '').split(':'))
                    due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                except (TypeError, ValueError):
                    continue
                if now < due:
                    continue
                if (now - due).total_seconds() > self.grace_hours * 3600:
                    continue

                # handle_scheduled ожидает вложенный 'schedule':
                # плоский dict терял тип сводки, hours_back и пороги.
                payload = {
                    'schedule': row.to_dict(),
                    'schedule_id': row.id,
                    'user_id': row.created_by,
                }

                # Атомарно забираем запуск: второй worker не продублирует.
                claimed = (
                    db.session.query(Schedule)
                    .filter(
                        Schedule.id == row.id,
                        or_(
                            Schedule.last_fired_date.is_(None),
                            Schedule.last_fired_date != today,
                        ),
                    )
                    .update(
                        {
                            Schedule.last_fired_date: today,
                            Schedule.last_fired_at: now,
                            Schedule.last_status: 'running',
                            Schedule.last_error: None,
                        },
                        synchronize_session=False,
                    )
                )
                db.session.commit()
                if not claimed:
                    continue

                try:
                    self.manager.create_task(
                        name=f'Авто-сводка «{row.report_type}»',
                        job_type='scheduled',
                        payload=payload,
                        user_id=resolve_user_id(row.created_by),
                    )
                except Exception as exc:
                    traceback.print_exc()
                    db.session.query(Schedule).filter(Schedule.id == row.id).update(
                        {
                            Schedule.last_status: 'error',
                            Schedule.last_error: str(exc),
                        },
                        synchronize_session=False,
                    )
                    db.session.commit()
                    notify_alert(
                        'GeNA: не удалось поставить сводку в очередь',
                        f'{row.report_type} (id={row.id}): {exc}',
                    )

            if (
                self._last_reconcile is None
                or (now - self._last_reconcile).total_seconds() >= 600
            ):
                self._reconcile_stale_runs()
                self._last_reconcile = now

            self._maybe_focus_reports(now)
            self._maybe_parse_news(now)
            self._maybe_tg_posts(now)
            self._maybe_delivery_email(now)
            self._maybe_delivery_sync(now)
            self._maybe_uiml_export(now)

    def _reconcile_stale_runs(self):
        """Помечает зависшие сводки/задачи, если worker был убит.

        RQ не вызывает обработчик завершения при жёстком рестарте, поэтому
        Schedule.last_status может навсегда остаться running, а Job — висеть
        в очереди. Считаем такие записи прерванными через 3 часа.
        """
        now_local = datetime.now()
        now_utc = datetime.utcnow()
        cutoff_local = now_local - timedelta(hours=3)
        cutoff_utc = now_utc - timedelta(hours=3)
        changed = 0
        stale = Schedule.query.filter(
            Schedule.last_status == 'running',
            Schedule.last_fired_at.isnot(None),
            Schedule.last_fired_at < cutoff_local,
        ).all()
        for row in stale:
            row.last_status = 'error'
            row.last_error = 'Задача прервана: worker был перезапущен'
            changed += 1
        stale_jobs = Job.query.filter(
            Job.status == 'running',
            Job.created_at < cutoff_utc,
        ).all()
        for job in stale_jobs:
            job.status = 'failed'
            job.error = 'Задача прервана: worker был перезапущен'
            job.finished_at = now_utc
            changed += 1
        if changed:
            db.session.commit()
            logging.getLogger(__name__).warning(
                'Reconciled %d stale report/job rows', changed
            )

    def _maybe_focus_reports(self, now):
        """Ставит в очередь фокус-сводки для слота 09:00 / 14:00 / 18:00."""
        slot = focus_report_service.due_slot(now, self.grace_hours)
        if not slot:
            return
        claimed = focus_report_service.claim_due(slot)
        if not claimed:
            return
        try:
            self.manager.create_task(
                name=f'Фокус-сводки {slot}',
                job_type='focus_reports',
                payload={'slot': slot, 'report_ids': claimed},
                user_id=None,
            )
        except Exception as exc:
            traceback.print_exc()
            focus_report_service.reset_claim(claimed, str(exc))
            notify_alert(
                'GeNA: не удалось поставить фокус-сводки в очередь',
                f'{slot}: {exc}',
            )

    def _maybe_parse_news(self, now):
        """Ставит задачу парсеров для источников, которым пора запускаться."""
        if self._last_parse_enqueue and (now - self._last_parse_enqueue).total_seconds() < 300:
            return
        from .services.parsers_service import due_sources
        due = due_sources(now, limit=PARSER_BATCH)
        if not due:
            return
        try:
            self.manager.create_task(
                name='Парсеры новостей',
                job_type='parse_news',
                payload={'source_ids': [s.id for s in due]},
                user_id=None,
            )
            uiml_export_service.mark_parser_activity()
            self._last_parse_enqueue = now
        except Exception:
            traceback.print_exc()

    def _maybe_tg_posts(self, now):
        if self._last_tg_enqueue and (
            now - self._last_tg_enqueue
        ).total_seconds() < TG_POSTS_INTERVAL_MIN * 60:
            return
        try:
            self.manager.create_task(
                name='Посты Telegram', job_type='tg_posts', payload={}, user_id=None
            )
            self._last_tg_enqueue = now
        except Exception:
            traceback.print_exc()

    def _maybe_delivery_email(self, now):
        if not DELIVERY_SCHEDULER:
            return
        if self._last_email_check and (
            now - self._last_email_check
        ).total_seconds() < EMAIL_CHECK_INTERVAL_MIN * 60:
            return
        self._last_email_check = now
        target = delivery_service.email_check_due(now)
        if not target:
            return
        try:
            self.manager.create_task(
                name='Отправка сводки на почту',
                job_type='delivery_email',
                payload={'date': target.isoformat()},
                user_id=None,
            )
        except Exception:
            traceback.print_exc()

    def _maybe_delivery_sync(self, now):
        if not DELIVERY_SCHEDULER:
            return
        due = delivery_service.due_sync_tasks(now)
        if not due:
            return
        keywords = [task.keyword for task in due]
        try:
            self.manager.create_task(
                name='Синхронизация сводок',
                job_type='delivery_sync',
                payload={
                    'keywords': keywords,
                    'date': now.date().isoformat(),
                },
                user_id=None,
            )
        except Exception:
            for task in due:
                task.last_run_date = None
            db.session.commit()
            traceback.print_exc()

    def _maybe_uiml_export(self, now):
        """Автовыгрузка UIML после того, как очередь парсеров успокоилась."""
        if self._last_uiml_enqueue and (
            now - self._last_uiml_enqueue
        ).total_seconds() < 300:
            return
        if not uiml_export_service.cycle_due(now):
            return
        if not uiml_export_service.claim_auto():
            return
        try:
            self.manager.create_task(
                name='Выгрузка UIML в Spider',
                job_type='uiml_export',
                payload={'trigger': 'auto'},
                user_id=None,
            )
            self._last_uiml_enqueue = now
        except Exception:
            uiml_export_service.release_auto()
            traceback.print_exc()
