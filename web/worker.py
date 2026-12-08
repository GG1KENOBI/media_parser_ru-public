"""
Worker GeNA: выполняет задачи из Redis-очереди RQ.

Запуск:
    python -m web.worker

Вместе с worker работает планировщик расписаний (Scheduler).
"""

import os
import logging
import traceback
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler

from flask import Flask

from .config import (
    PRIORITY_QUEUE_NAME,
    QUEUE_NAME,
    REDIS_URL,
    SQLALCHEMY_DATABASE_URI,
)
from .database import db, Schedule
from .services.alerts import notify_alert
from .services.classifier import classify_news_for_report, run_full_pipeline
from .services.news_service import fetch_news
from .services.pipeline_service import run_report
from .services.report_service import publish_classified, publish_simple, resolve_user_id
from .services.rag import (
    cleanup_index,
    full_reindex,
    reindex_embeddings,
    scan_report_directory,
)
from .services.tasks import RedisTaskReporter
from .services import (
    parsers_service, tg_posts_service, delivery_service, focus_report_service,
    uiml_export_service,
)

_worker_app = None


def _setup_logging():
    """Логи pipeline (в т.ч. тайминги LLM-вызовов) из worker-процесса — в logs/pipeline.log."""
    log_dir = os.path.join(os.path.dirname(__file__), '..', 'logs')
    os.makedirs(log_dir, exist_ok=True)
    pipeline_logger = logging.getLogger('pipeline')
    if not any(isinstance(h, RotatingFileHandler) for h in pipeline_logger.handlers):
        pipeline_logger.setLevel(logging.INFO)
        fh = RotatingFileHandler(
            os.path.join(log_dir, 'pipeline.log'),
            maxBytes=20 * 1024 * 1024,
            backupCount=5,
            encoding='utf-8',
        )
        fh.setFormatter(logging.Formatter(
            '%(asctime)s | %(levelname)s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S',
        ))
        pipeline_logger.addHandler(fh)


def get_worker_app():
    """Лёгкое Flask-приложение для app context в worker (без роутов/SSE)."""
    global _worker_app
    if _worker_app is None:
        app = Flask(__name__)
        app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
        app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
        db.init_app(app)
        with app.app_context():
            db.create_all()
        _worker_app = app
    return _worker_app


def _set_schedule_status(schedule_id, status, error=None):
    if not schedule_id:
        return
    app = get_worker_app()
    try:
        with app.app_context():
            row = db.session.get(Schedule, schedule_id)
            if row is None:
                return
            row.last_status = status
            row.last_error = error
            if status != 'running':
                row.last_fired_at = datetime.now()
            db.session.commit()
            if status == 'error' and error:
                notify_alert(
                    'GeNA: сбой автоматической сводки',
                    f'{row.report_type} (id={schedule_id}): {error}',
                )
    except Exception:
        traceback.print_exc()


def _pipeline_progress(reporter):
    offsets = {1: (0, 20), 2: (20, 35), 3: (35, 80), 4: (80, 100)}

    def progress(stage, pct, message):
        start, end = offsets.get(stage, (0, 100))
        overall = start + (pct / 100) * (end - start)
        reporter.update(int(overall), f'[Этап {stage}] {message}')

    return progress


def handle_export(reporter, payload):
    report_type = payload.get('report_type', 'Сводка')
    classified_raw = payload.get('classified_news')
    news_items = payload.get('news', [])
    user_id = resolve_user_id(payload.get('user_id'))

    reporter.update(10, 'Подготовка данных…')
    if classified_raw:
        reporter.update(30, 'Генерация DOCX…')
        return publish_classified(classified_raw, report_type, user_id)

    reporter.update(20, 'Классификация по рубрикам…')
    try:
        classified = classify_news_for_report(news_items, report_type)
        reporter.update(50, 'Генерация DOCX…')
        return publish_classified(classified, report_type, user_id)
    except Exception:
        traceback.print_exc()
        reporter.update(50, 'Генерация простого DOCX…')
        return publish_simple(news_items, report_type, user_id)


def handle_pipeline(reporter, payload):
    reporter.update(1, 'Запуск pipeline…')
    return run_full_pipeline(
        payload.get('news', []),
        payload.get('report_type', 'Экономика'),
        progress_callback=_pipeline_progress(reporter),
        ml_threshold=float(payload.get('ml_threshold', 0.75)),
        group_threshold=float(payload.get('group_threshold', 0.55)),
        rag_threshold=float(payload.get('rag_threshold', 0.5)),
        skip_grouping=bool(payload.get('skip_grouping', False)),
        clean_text=bool(payload.get('clean_text', False)),
    )


def handle_rag_scan(reporter, payload):
    return scan_report_directory(
        base_path=payload.get('path'),
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_rag_reindex(reporter, payload):
    return reindex_embeddings(
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_rag_cleanup(reporter, payload):
    return cleanup_index(
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_rag_full(reporter, payload):
    return full_reindex(
        base_path=payload.get('path'),
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_scheduled(reporter, payload):
    schedule = payload.get('schedule') or {}
    schedule_id = payload.get('schedule_id')
    report_type = schedule.get('report_type', 'Экономика')
    hours_back = int(schedule.get('hours_back') or 6)
    user_id = resolve_user_id(payload.get('user_id') or schedule.get('created_by'))

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(hours=hours_back)
    start_str = start_dt.strftime('%Y-%m-%d %H:%M:%S')
    end_str = end_dt.strftime('%Y-%m-%d %H:%M:%S')

    reporter.update(5, 'Загрузка новостей…')
    try:
        news = fetch_news(start_str, end_str, schedule.get('sources') or None)
    except Exception as exc:
        _set_schedule_status(schedule_id, 'error', str(exc))
        raise

    if not news:
        reporter.update(100, 'Нет новостей за указанный период')
        _set_schedule_status(schedule_id, 'empty', 'Нет новостей за период')
        return {'error': 'Нет новостей', 'news_count': 0}

    reporter.update(10, f'Загружено {len(news)} новостей. Запуск pipeline…')

    def progress(stage, pct, message):
        offsets = {1: (10, 30), 2: (30, 45), 3: (45, 80), 4: (80, 95)}
        start, end = offsets.get(stage, (10, 95))
        reporter.update(int(start + (pct / 100) * (end - start)), f'[Этап {stage}] {message}')

    try:
        result = run_report(
            news,
            report_type,
            user_id,
            progress_callback=progress,
            ml_threshold=float(schedule.get('ml_threshold', 0.75)),
            group_threshold=float(schedule.get('group_threshold', 0.55)),
            rag_threshold=float(schedule.get('rag_threshold', 0.5)),
            skip_grouping=bool(schedule.get('skip_grouping', False)),
            clean_text=bool(schedule.get('clean_text', False)),
        )
    except Exception as exc:
        _set_schedule_status(schedule_id, 'error', str(exc))
        raise

    _set_schedule_status(schedule_id, 'success')
    reporter.update(97, 'Готово')
    return result


def handle_parse_news(reporter, payload):
    parsers_service.seed_sources()
    parsers_service._apply_config_schedule()
    uiml_export_service.mark_parser_started()
    try:
        source_ids = payload.get('source_ids') or []
        if source_ids:
            from .database import ParserSource
            sources = [db.session.get(ParserSource, sid) for sid in source_ids]
            sources = [s for s in sources if s is not None]
            return parsers_service.run_sources(
                sources, reporter,
                activity_callback=uiml_export_service.mark_parser_activity,
            )
        source_id = payload.get('source_id')
        if source_id:
            from .database import ParserSource
            source = db.session.get(ParserSource, source_id)
            if source is None:
                raise ValueError(f'Источник {source_id} не найден')
            return parsers_service.run_source(source, reporter)
        return parsers_service.run_all(
            reporter,
            activity_callback=uiml_export_service.mark_parser_activity,
        )
    finally:
        uiml_export_service.mark_parser_finished()


def handle_tg_posts(reporter, payload):
    return tg_posts_service.sync_batch(
        reporter,
        limit=payload.get('limit'),
        transport=payload.get('transport'),
    )


def handle_focus_reports(reporter, payload):
    report_ids = payload.get('report_ids') or []
    slot = payload.get('slot') or f'manual-{datetime.now():%Y%m%d%H%M%S}'
    reporter.update(1, 'Фокус: подготовка сводок')
    return focus_report_service.run_focus_reports(
        report_ids,
        slot,
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_delivery_email(reporter, payload):
    target = delivery_service.parse_date(payload.get('date'))
    if target is None:
        target = datetime.now().date()
    reporter.update(10, f'Отправка сводки за {target:%d.%m.%Y}')
    return delivery_service.send_email_for_date(
        target,
        force=bool(payload.get('force')),
        manual=True,
        user_id=payload.get('user_id'),
        dry_run=bool(payload.get('dry_run')),
    )


def handle_uiml_export(reporter, payload):
    trigger = payload.get('trigger') or 'manual'
    reporter.update(1, 'UIML: подготовка выгрузки')
    return uiml_export_service.export_batch(
        trigger=trigger,
        user_id=payload.get('user_id'),
        progress_callback=lambda pct, message: reporter.update(pct, message),
    )


def handle_delivery_sync(reporter, payload):
    target = delivery_service.parse_date(payload.get('date'))
    if target is None:
        target = datetime.now().date()
    keywords = payload.get('keywords') or []
    if payload.get('keyword'):
        keywords = [payload['keyword']]
    results = []
    for index, keyword in enumerate(keywords):
        reporter.update(
            int(index / max(len(keywords), 1) * 100),
            f'Синхронизация: {keyword}',
        )
        results.append(delivery_service.sync_for_keyword(
            keyword, target, user_id=payload.get('user_id'), manual=True,
        ))
    return {'results': results}


HANDLERS = {
    'export': handle_export,
    'pipeline': handle_pipeline,
    'rag_scan': handle_rag_scan,
    'rag_reindex': handle_rag_reindex,
    'rag_cleanup': handle_rag_cleanup,
    'rag_full_reindex': handle_rag_full,
    'scheduled': handle_scheduled,
    'parse_news': handle_parse_news,
    'tg_posts': handle_tg_posts,
    'focus_reports': handle_focus_reports,
    'delivery_email': handle_delivery_email,
    'delivery_sync': handle_delivery_sync,
    'uiml_export': handle_uiml_export,
}


def run_job(task_id, job_type, payload):
    """Точка входа RQ. Импортируется worker-процессом по строковому пути."""
    app = get_worker_app()
    with app.app_context():
        reporter = RedisTaskReporter(task_id, app)
        reporter.start(f'Задача «{job_type}» запущена')
        handler = HANDLERS.get(job_type)
        if handler is None:
            reporter.fail(f'Неизвестный тип задачи: {job_type}')
            raise ValueError(f'Неизвестный тип задачи: {job_type}')
        try:
            result = handler(reporter, payload or {})
            reporter.complete(result)
            return result
        except Exception as exc:
            reporter.fail(str(exc))
            raise


def main():
    if not REDIS_URL:
        raise SystemExit('REDIS_URL не задан. Worker работает только с Redis-очередью.')

    _setup_logging()

    from redis import Redis
    from rq import Queue, Worker
    from rq.worker import SimpleWorker

    from .scheduler import Scheduler

    app = get_worker_app()
    connection = Redis.from_url(REDIS_URL)

    if os.environ.get('WORKER_PRIORITY_ONLY') == '1':
        queue_names = [PRIORITY_QUEUE_NAME]
    else:
        raw_names = os.environ.get('WORKER_QUEUES', '').strip()
        queue_names = []
        for value in raw_names.split(','):
            value = value.strip()
            if value in ('priority', 'reports'):
                value = PRIORITY_QUEUE_NAME
            if value and value not in queue_names:
                queue_names.append(value)
        if not queue_names:
            queue_names = [QUEUE_NAME]

    queues = [Queue(name, connection=connection) for name in queue_names]

    if os.environ.get('WORKER_SCHEDULER', '1') != '0':
        Scheduler(app).start()
        print('[Worker] Scheduler enabled')
    else:
        print('[Worker] Scheduler disabled (secondary worker)')
    worker_cls = SimpleWorker if os.name == 'nt' else Worker
    print(f'[Worker] Очереди: {", ".join(queue_names)}; Redis: {REDIS_URL}')
    worker = worker_cls(queues, connection=connection)
    worker.work()


if __name__ == '__main__':
    main()
