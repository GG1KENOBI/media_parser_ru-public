"""
GeNA Web 2.0 — веб-версия АРМ для подготовки информационных сводок.

Архитектура:
  config.py         — конфигурация и константы
  database.py       — модели SQLAlchemy (User, ReportArchive)
  auth.py           — Blueprint аутентификации (Flask-Login)
  services/
    classifier.py   — ML-классификация (pickle + LLM)
    report_builder.py — генерация DOCX отчётов
    network_share.py — сохранение на сетевой диск (SMB)
    tasks.py        — фоновые задачи с прогрессом (threading + SSE)
"""

import os
import json
import logging
import re
import shutil
import threading
import time
import traceback
import uuid
from datetime import datetime
from logging.handlers import RotatingFileHandler

from flask import (
    Flask, render_template, request, jsonify, Response, stream_with_context,
    redirect, url_for, send_from_directory,
)
from flask_login import login_required, current_user
from flask_wtf.csrf import CSRFProtect, CSRFError
from sqlalchemy import func, desc, or_, text

from .config import (
    SECRET_KEY, SQLALCHEMY_DATABASE_URI, BASE_DIR,
    SESSION_COOKIE_SECURE, FLASK_DEBUG, USE_REDIS_TASKS, REDIS_URL,
    TG_POSTS_INTERVAL_MIN,
    PARSER_BATCH,
    PARSER_TIMEOUT_SECONDS,
    DELIVERY_SCHEDULER,
    EMAIL_CHECK_INTERVAL_MIN,
    SOURCE_MAPPING, GOOD_EXAMPLES_ECONOMICS, BAD_EXAMPLES_ECONOMICS,
    DEFAULT_ML_THRESHOLDS, DEFAULT_TIMEOUTS,
)
from .database import db, init_db, ReportArchive, FewShotExample, AppSettings, Schedule, TgChannel, TgPost, ParserSource, ParserRun, SyncTask, FocusReport, FocusRun
from .auth import init_login

from .services.classifier import (
    classify_news_stage1, classify_news_for_report, classify_with_llm,
    run_full_pipeline,
)
from .services.pipeline_service import run_report
from .services.report_service import publish_classified, publish_simple, resolve_user_id
from .services.rag import scan_report_directory, find_similar_from_reports, get_rag_stats, cleanup_index, full_reindex
from .services.tasks import task_manager
from .services.news_service import fetch_news
from .services.alerts import notify_alert
from .services import (
    parsers_service, tg_posts_service, delivery_service, focus_report_service,
    uiml_export_service,
)

# Кэш раскладок карты Telegram (строится один раз на процесс)
_TG_MAP_CACHE = {}
TG_MAP_PATH = os.path.join(BASE_DIR, 'web', 'data', 'tg_map.json')
_HEALTH_RAG_CACHE = {'at': 0.0, 'ok': None}
_HEALTH_RAG_LOCK = threading.Lock()


def _refresh_rag_health():
    """Фоновое обновление статуса RAG, не блокирующее /health."""
    if not _HEALTH_RAG_LOCK.acquire(blocking=False):
        return
    try:
        try:
            stats = get_rag_stats(light=True)
            _HEALTH_RAG_CACHE['ok'] = not bool(stats.get('error'))
        except Exception:
            _HEALTH_RAG_CACHE['ok'] = False
        _HEALTH_RAG_CACHE['at'] = time.time()
    finally:
        _HEALTH_RAG_LOCK.release()

_TG_TOPIC_RULES = [
    ('military', ['войн', 'фронт', 'арми', 'всу', 'бпла', 'дрон', 'ракет', 'минобороны',
                  'наступлен', 'оборон', 'сво', 'мобилизац', 'оружи', 'штурм', 'генерал']),
    ('politics', ['власт', 'президент', 'правительств', 'губернатор', 'депутат', 'парламент',
                  'выбор', 'закон', 'кремл', 'министр', 'политик', 'парти', 'сенатор']),
    ('economy', ['эконом', 'банк', 'рубл', 'цен', 'инфляц', 'бюджет', 'налог', 'бизнес',
                 'рынок', 'нефт', 'газ', 'финанс', 'тариф', 'акци', 'бирж', 'предприят']),
    ('incidents', ['чп', 'пожар', 'авар', 'взрыв', 'погиб', 'пострада', 'дтп', 'катастроф',
                   'спасател', 'мчс', 'происшеств', 'теракт', 'обстрел', 'эвакуац']),
    ('tech', ['технолог', 'нейросет', 'искусственн', 'гаджет', 'смартфон', 'космос', 'наук',
              'айти', 'цифров', 'робот', 'разработ', 'интернет', 'спутник']),
    ('sport', ['спорт', 'футбол', 'хокке', 'олимп', 'матч', 'чемпион', 'сборн', 'тренер', 'турнир']),
    ('culture', ['культур', 'кино', 'музык', 'театр', 'выставк', 'фестивал', 'книг', 'искусств']),
]


def _tg_topic(channel):
    """Простая тематическая классификация канала по названию и описанию."""
    text = f'{channel.name or ""} {channel.description or ""} {channel.username}'.lower()
    best, best_score = 'general', 0
    for topic, words in _TG_TOPIC_RULES:
        score = sum(text.count(word) for word in words)
        if score > best_score:
            best, best_score = topic, score
    return best


def create_app(test_config=None):
    """Фабрика приложения Flask."""
    web_dir = os.path.join(BASE_DIR, 'web')
    app = Flask(
        __name__,
        template_folder=os.path.join(web_dir, 'templates'),
        static_folder=os.path.join(web_dir, 'static'),
    )
    app.secret_key = SECRET_KEY
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    if test_config:
        app.config.update(test_config)

    # ─── Безопасность сессий и CSRF ────────────────────────────
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE='Lax',
        WTF_CSRF_TIME_LIMIT=None,
    )
    if SESSION_COOKIE_SECURE:
        app.config['SESSION_COOKIE_SECURE'] = True
    CSRFProtect(app)

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        if request.path.startswith('/api/'):
            return jsonify({'error': 'CSRF-токен отсутствует или недействителен'}), 400
        return e.description, 400

    @app.after_request
    def security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault(
            'Permissions-Policy', 'camera=(), microphone=(), geolocation=()'
        )
        if request.is_secure:
            response.headers.setdefault(
                'Strict-Transport-Security', 'max-age=31536000; includeSubDomains'
            )
        return response

    # ─── Настройка логирования ─────────────────────────────────
    log_dir = os.path.join(os.path.dirname(__file__), '..', 'logs')
    os.makedirs(log_dir, exist_ok=True)
    log_format = logging.Formatter(
        '%(asctime)s | %(levelname)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )

    pipeline_logger = logging.getLogger('pipeline')
    if not pipeline_logger.handlers:
        pipeline_logger.setLevel(logging.INFO)
        fh = RotatingFileHandler(
            os.path.join(log_dir, 'pipeline.log'),
            maxBytes=20 * 1024 * 1024,
            backupCount=5,
            encoding='utf-8',
        )
        fh.setFormatter(log_format)
        pipeline_logger.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter('[Pipeline] %(message)s'))
        pipeline_logger.addHandler(sh)

    if not any(isinstance(h, RotatingFileHandler) for h in app.logger.handlers):
        app.logger.setLevel(logging.INFO)
        app_fh = RotatingFileHandler(
            os.path.join(log_dir, 'app.log'),
            maxBytes=20 * 1024 * 1024,
            backupCount=5,
            encoding='utf-8',
        )
        app_fh.setFormatter(log_format)
        app.logger.addHandler(app_fh)

    # Инициализация БД и аутентификации
    init_db(app)
    with app.app_context():
        try:
            from .services.rag import prime_embed_timeout
            prime_embed_timeout()
        except Exception:
            pass
        try:
            delivery_service.seed_sync_tasks()
            delivery_service.import_legacy_email_state()
        except Exception:
            traceback.print_exc()
    task_manager.init_app(app)
    init_login(app)

    # ─── Хранилище сессий (in-memory) ──────────────────────────
    reports_store = {}
    filters_store = {}

    # ═══════════════════════════════════════════════════════════
    #  МАРШРУТЫ
    # ═══════════════════════════════════════════════════════════

    @app.route('/')
    @login_required
    def index():
        # Новый интерфейс — основной. Старый доступен на /legacy.
        return redirect(url_for('spa'))

    @app.route('/legacy')
    @login_required
    def legacy():
        return render_template('index.html',
                               sources=SOURCE_MAPPING,
                               reports=list(reports_store.keys()),
                               filters=filters_store,
                               user=current_user)

    # ─── Новый интерфейс (React SPA) ───────────────────────────
    def _asset_version(filename):
        try:
            return int(os.path.getmtime(os.path.join(app.static_folder, 'dist', 'assets', filename)))
        except OSError:
            return 0

    @app.route('/app')
    @app.route('/app/<path:path>')
    @login_required
    def spa(path=None):
        return render_template(
            'app.html',
            css_v=_asset_version('app.css'),
            js_v=_asset_version('app.js'),
        )

    @app.route('/docs')
    @login_required
    def docs():
        return redirect(url_for('static', filename='docs/index.html'))

    @app.route('/health')
    def health():
        """Публичный health-check для мониторинга (без секретов)."""
        db_ok = True
        db_error = None
        try:
            db.session.execute(text('SELECT 1'))
        except Exception as exc:
            db_ok = False
            db_error = str(exc)[:200]

        try:
            disk = shutil.disk_usage(BASE_DIR)
            disk_free_gb = round(disk.free / (1024 ** 3), 1)
        except OSError:
            disk_free_gb = None

        status = 'ok' if db_ok and (disk_free_gb is None or disk_free_gb >= 1.0) else 'degraded'

        redis_ok = None
        worker_count = None
        if USE_REDIS_TASKS:
            try:
                import redis as redis_lib
                connection = redis_lib.Redis.from_url(
                    REDIS_URL, socket_connect_timeout=1, socket_timeout=1
                )
                redis_ok = bool(connection.ping())
                try:
                    from rq import Worker
                    worker_count = len(Worker.all(connection=connection))
                except Exception:
                    worker_count = None
            except Exception:
                redis_ok = False
            if not redis_ok or not worker_count:
                status = 'degraded'

        now_ts = time.time()
        if now_ts - _HEALTH_RAG_CACHE['at'] > 300 and not _HEALTH_RAG_LOCK.locked():
            threading.Thread(target=_refresh_rag_health, daemon=True).start()

        return jsonify({
            'status': status,
            'db': db_ok,
            'db_error': db_error,
            'disk_free_gb': disk_free_gb,
            'rag': _HEALTH_RAG_CACHE['ok'],
            'rag_dir': os.path.isdir(os.path.join(BASE_DIR, 'web', 'chroma_db')),
            'tasks_mode': 'redis' if USE_REDIS_TASKS else 'memory',
            'redis': redis_ok,
            'workers': worker_count,
            'version': '2.0',
        }), (200 if status == 'ok' else 503)

    # ─── Оригинальный TG Atlas (статический фронтенд) ──────────
    @app.route('/telegram')
    @login_required
    def telegram():
        return redirect('/telegram/')

    @app.route('/telegram/')
    @app.route('/telegram/<path:path>')
    @login_required
    def telegram_app(path='index.html'):
        return send_from_directory(
            os.path.join(app.static_folder, 'tg'), path, max_age=0
        )

    @app.route('/api/sources')
    @login_required
    def api_sources():
        return jsonify({"sources": SOURCE_MAPPING})

    # ─── API: Новости ──────────────────────────────────────────
    @app.route('/api/news/stats')
    @login_required
    def api_news_stats():
        return jsonify(parsers_service.news_stats())

    @app.route('/api/news')
    @login_required
    def api_news():
        start = request.args.get('start', '')
        end = request.args.get('end', '')
        source_filter = request.args.getlist('sources[]', type=int)
        search = request.args.get('search', '').strip().lower()

        if not start or not end:
            return jsonify({"error": "Укажите start и end"}), 400

        try:
            news = fetch_news(start, end, source_filter or None)
        except Exception as e:
            return jsonify({"error": f"Ошибка БД: {str(e)}"}), 500

        if search:
            news = [n for n in news
                    if search in (n.get('caption') or '').lower()
                    or search in (n.get('text') or '').lower()]

        return jsonify({"news": news, "count": len(news)})

    @app.route('/api/news/<int:idx>')
    @login_required
    def api_news_detail(idx):
        return jsonify({"error": "Не реализовано"}), 404

    # ─── API: Классификация ────────────────────────────────────
    @app.route('/api/classify', methods=['POST'])
    @login_required
    def api_classify():
        data = request.json
        news_items = data.get('news', [])
        report_type = data.get('report_type', 'Экономика')
        threshold = data.get('threshold', 50) / 100.0
        use_llm = data.get('use_llm', False)

        include_rejected = bool(data.get('include_rejected', False))

        if not news_items:
            return jsonify({"error": "Нет новостей для классификации"}), 400

        try:
            stage1_all = classify_news_stage1(
                news_items, report_type, threshold, keep_rejected=include_rejected
            )
        except FileNotFoundError as e:
            return jsonify({"error": f"ML-модели не найдены: {e}", "results": [], "stage1_count": 0}), 500
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": f"Ошибка ML-классификации: {str(e)}"}), 500

        # Прошедшие ML-фильтр + карта «индекс в исходном списке → позиция в отфильтрованном»
        stage1_results = [it for it in stage1_all if it.get('ml_passed', True)]
        pos_in_passed = {}
        for orig_i, item in enumerate(stage1_all):
            if item.get('ml_passed', True):
                pos_in_passed[orig_i] = len(pos_in_passed)

        llm_results = None
        llm_error = None
        final_news = stage1_results

        if use_llm and stage1_results:
            batch_size = 3
            all_llm_results = []
            llm_failed = False

            for i in range(0, len(stage1_results), batch_size):
                batch = stage1_results[i:i + batch_size]
                batch_for_llm = [{"id": j, "caption": item.get('caption', '')}
                                 for j, item in enumerate(batch, start=i)]
                results_from_batch = classify_with_llm(
                    batch_for_llm, report_type,
                    GOOD_EXAMPLES_ECONOMICS, BAD_EXAMPLES_ECONOMICS
                )
                if results_from_batch is None:
                    llm_failed = True
                    llm_error = "LLM-сервер недоступен. Показаны результаты только ML-классификации."
                    break
                all_llm_results.extend(results_from_batch)

            if not llm_failed and all_llm_results:
                approved_ids = {res['id'] for res in all_llm_results if res.get('decision') == 'ДА'}
                final_news = [item for i, item in enumerate(stage1_results) if i in approved_ids]
                llm_results = all_llm_results

        # Полный список решений: все новости по порядку (id = индекс в исходном списке).
        # Прошедшие — ДА (или решение LLM, если включена проверка), отклонённые — НЕТ с причиной.
        llm_map = {r.get('id'): r for r in (llm_results or [])}

        results_all = []
        for orig_i, item in enumerate(stage1_all):
            prob = item.get('probability', 0) or 0
            row = {
                "id": orig_i,
                "caption": item.get('caption', ''),
                "source_name": item.get('source_name', ''),
                "pub_date": item.get('pub_date', ''),
                "probability": prob,
            }
            if not item.get('ml_passed', True):
                row["decision"] = "НЕТ"
                row["reasoning"] = f"ML: вероятность {prob:.1%} — ниже порога {threshold:.0%}"
            else:
                lr = llm_map.get(pos_in_passed.get(orig_i)) if llm_results is not None else None
                if lr is not None:
                    row["decision"] = lr.get('decision', 'ДА')
                    row["reasoning"] = lr.get('reasoning', '') or f"ML-модель: вероятность {prob:.1%}"
                else:
                    row["decision"] = "ДА"
                    row["reasoning"] = f"ML-модель: вероятность {prob:.1%}"
            results_all.append(row)

        response = {
            "results": results_all,
            "classified_news": final_news,
            "stage1_count": len(stage1_results),
            "final_count": len(final_news),
        }

        if llm_results:
            response["llm_results"] = llm_results
        if llm_error:
            response["llm_warning"] = llm_error

        return jsonify(response)

    @app.route('/api/classify_for_report', methods=['POST'])
    @login_required
    def api_classify_for_report():
        data = request.json
        news_items = data.get('news', [])
        report_type = data.get('report_type', 'Экономика')

        if not news_items:
            return jsonify({"error": "Нет новостей для рубрикации"}), 400

        try:
            classified = classify_news_for_report(news_items, report_type)
            result = {}
            for rubric, items in classified.items():
                result[rubric] = [
                    {"title": t, "text": tx, "source": s, "pdate": p}
                    for t, tx, s, p in items
                ]
            return jsonify({"classified_news": result, "rubrics": list(classified.keys())})
        except FileNotFoundError as e:
            return jsonify({"error": f"Модели не найдены: {e}"}), 500
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": str(e)}), 500

    # ─── API: Экспорт (синхронный) ──────────────────────────────
    @app.route('/api/export', methods=['POST'])
    @login_required
    def api_export_docx():
        data = request.json
        report_type = data.get('report_type', 'Сводка')
        classified_news_raw = data.get('classified_news')
        news_items = data.get('news', [])

        if not classified_news_raw and not news_items:
            return jsonify({"error": "Нет новостей для экспорта"}), 400

        try:
            if classified_news_raw:
                published = publish_classified(classified_news_raw, report_type, current_user.id)
            else:
                try:
                    classified_news = classify_news_for_report(news_items, report_type)
                    published = publish_classified(classified_news, report_type, current_user.id)
                except Exception:
                    traceback.print_exc()
                    published = publish_simple(news_items, report_type, current_user.id)
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": str(e)}), 500

        if published.get('save_path'):
            return jsonify({"ok": True, "save_path": published['save_path']})
        return jsonify({"ok": True, "save_path": None,
                        "warning": "Отчёт сгенерирован, но не удалось сохранить на сетевой диск"})

    # ─── API: Экспорт (фоновая задача с прогрессом) ─────────────
    @app.route('/api/export_async', methods=['POST'])
    @login_required
    def api_export_async():
        """Запускает генерацию отчёта в фоне. Возвращает task_id."""
        data = request.json
        report_type = data.get('report_type', 'Сводка')
        classified_news_raw = data.get('classified_news')
        news_items = data.get('news', [])

        if not classified_news_raw and not news_items:
            return jsonify({"error": "Нет новостей для экспорта"}), 400

        def export_worker(task, rt, cn_raw, raw_news):
            task.update(10, 'Подготовка данных…')

            if cn_raw:
                task.update(30, 'Генерация DOCX…')
                published = publish_classified(cn_raw, rt, task.user_id)
            else:
                task.update(20, 'Классификация по рубрикам…')
                try:
                    classified_news = classify_news_for_report(raw_news, rt)
                    task.update(50, 'Генерация DOCX…')
                    published = publish_classified(classified_news, rt, task.user_id)
                except Exception:
                    traceback.print_exc()
                    task.update(50, 'Генерация простого DOCX…')
                    published = publish_simple(raw_news, rt, task.user_id)

            task.update(95, 'Сохранение и архив…')
            return published

        task = task_manager.create_task(
            name=f'Отчёт «{report_type}»',
            target_func=export_worker,
            args=(report_type, classified_news_raw, news_items),
            user_id=current_user.id,
            job_type='export',
            payload={
                'report_type': report_type,
                'classified_news': classified_news_raw,
                'news': news_items,
                'user_id': current_user.id,
            },
        )

        return jsonify({"ok": True, "task_id": task.id})

    # ─── SSE: подписка на прогресс задачи ──────────────────────
    @app.route('/api/tasks/<task_id>/stream')
    @login_required
    def api_task_stream(task_id):
        if not task_manager.exists(task_id):
            job = task_manager.get_job(task_id)
            if not job:
                return jsonify({"error": "Задача не найдена"}), 404

            def generate_history():
                yield f"data: {json.dumps(job, ensure_ascii=False)}\n\n"

            return Response(
                stream_with_context(generate_history()),
                mimetype='text/event-stream',
                headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
            )

        def generate():
            for event in task_manager.stream(task_id):
                if event is None:
                    yield ": heartbeat\n\n"
                else:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return Response(
            stream_with_context(generate()),
            mimetype='text/event-stream',
            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
        )

    @app.route('/api/tasks/<task_id>')
    @login_required
    def api_task_status(task_id):
        task = task_manager.get_task(task_id)
        if task:
            return jsonify(task.to_dict())
        job = task_manager.get_job(task_id)
        if not job:
            return jsonify({"error": "Задача не найдена"}), 404
        return jsonify(job)

    @app.route('/api/tasks')
    @login_required
    def api_tasks_list():
        include_system = request.args.get('include_system') == '1'
        tasks = task_manager.list_jobs(current_user.id, include_system=include_system)
        return jsonify({"tasks": tasks})

    # ─── API: Архив отчётов ────────────────────────────────────
    @app.route('/api/archive')
    @login_required
    def api_archive():
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 50, type=int)

        query = ReportArchive.query
        if not current_user.is_admin:
            query = query.filter_by(user_id=current_user.id)

        query = query.order_by(ReportArchive.created_at.desc())
        total = query.count()
        items = query.offset((page - 1) * per_page).limit(per_page).all()

        return jsonify({
            "archive": [r.to_dict() for r in items],
            "total": total,
            "page": page,
            "per_page": per_page,
        })

    # ─── API: Отчёты (in-memory) ───────────────────────────────
    @app.route('/api/reports', methods=['GET'])
    @login_required
    def api_reports_list():
        return jsonify({"reports": list(reports_store.keys())})

    @app.route('/api/reports', methods=['POST'])
    @login_required
    def api_reports_create():
        data = request.json
        name = data.get('name', '').strip()
        if not name:
            return jsonify({"error": "Укажите название отчёта"}), 400
        reports_store[name] = data.get('news', [])
        return jsonify({"ok": True, "name": name})

    @app.route('/api/reports/<name>', methods=['GET'])
    @login_required
    def api_report_get(name):
        if name not in reports_store:
            return jsonify({"error": "Отчёт не найден"}), 404
        return jsonify({"name": name, "news": reports_store[name]})

    @app.route('/api/reports/<name>', methods=['DELETE'])
    @login_required
    def api_report_delete(name):
        reports_store.pop(name, None)
        return jsonify({"ok": True})

    @app.route('/api/reports/<name>/add', methods=['POST'])
    @login_required
    def api_report_add_news(name):
        if name not in reports_store:
            return jsonify({"error": "Отчёт не найден"}), 404
        data = request.json
        news = data.get('news', [])
        reports_store[name].extend(news)
        return jsonify({"ok": True, "count": len(reports_store[name])})

    # ─── API: Фильтры ─────────────────────────────────────────
    @app.route('/api/filters', methods=['GET'])
    @login_required
    def api_filters_list():
        return jsonify({"filters": filters_store})

    @app.route('/api/filters', methods=['POST'])
    @login_required
    def api_filters_create():
        data = request.json
        name = data.get('name', '').strip()
        sources = data.get('sources', [])
        if not name:
            return jsonify({"error": "Укажите название"}), 400
        filters_store[name] = sources
        return jsonify({"ok": True})

    @app.route('/api/filters/<name>', methods=['DELETE'])
    @login_required
    def api_filters_delete(name):
        filters_store.pop(name, None)
        return jsonify({"ok": True})

    # ─── API: LLM Pipeline (полный цикл с прогрессом) ──────────
    @app.route('/api/pipeline', methods=['POST'])
    @login_required
    def api_pipeline():
        """Запускает полный pipeline: ML → Группировка → LLM+RAG → Рубрикация."""
        data = request.json
        news_items = data.get('news', [])
        report_type = data.get('report_type', 'Экономика')
        # ML-порог: всегда берём из настроек БД и используем как базу
        saved_thresholds = AppSettings.get('ml_thresholds', DEFAULT_ML_THRESHOLDS)
        ml_threshold = data.get('ml_threshold', saved_thresholds.get(report_type, 0.75))
        group_threshold = data.get('group_threshold', 0.55)
        rag_threshold = data.get('rag_threshold', 0.5)
        skip_grouping = data.get('skip_grouping', False)
        clean_text = data.get('clean_text', False)

        # Валидация порогов
        ml_threshold = max(0.1, min(0.99, float(ml_threshold)))
        group_threshold = max(0.1, min(0.99, float(group_threshold)))
        rag_threshold = max(0.1, min(0.99, float(rag_threshold)))

        app.logger.info('Pipeline %s: ML-порог=%.2f (из настроек=%.2f), group=%.2f, rag=%.2f, новостей=%d',
                        report_type, ml_threshold, saved_thresholds.get(report_type, 0.75),
                        group_threshold, rag_threshold, len(news_items))

        if not news_items:
            return jsonify({"error": "Нет новостей для pipeline"}), 400

        def pipeline_worker(task, rt, items, ml_t, grp_t, rag_t, skip_grp, clean_txt):
            def progress_cb(stage, pct, message):
                # 4 этапа: 1=0-20%, 2=20-35%, 3=35-80%, 4=80-100%
                offsets = {1: (0, 20), 2: (20, 35), 3: (35, 80), 4: (80, 100)}
                start, end = offsets.get(stage, (0, 100))
                overall = start + (pct / 100) * (end - start)
                task.update(int(overall), f'[Этап {stage}] {message}')

            result = run_full_pipeline(
                items, rt, progress_callback=progress_cb,
                ml_threshold=ml_t, group_threshold=grp_t, rag_threshold=rag_t,
                skip_grouping=skip_grp, clean_text=clean_txt,
            )
            return result

        task = task_manager.create_task(
            name=f'LLM Pipeline «{report_type}»',
            target_func=pipeline_worker,
            args=(report_type, news_items, ml_threshold, group_threshold,
                  rag_threshold, skip_grouping, clean_text),
            user_id=current_user.id,
            job_type='pipeline',
            payload={
                'report_type': report_type,
                'news': news_items,
                'ml_threshold': ml_threshold,
                'group_threshold': group_threshold,
                'rag_threshold': rag_threshold,
                'skip_grouping': skip_grouping,
                'clean_text': clean_text,
                'user_id': current_user.id,
            },
        )

        return jsonify({"ok": True, "task_id": task.id})

    # ─── API: База знаний (few-shot примеры) ───────────────────
    @app.route('/api/knowledge', methods=['GET'])
    @login_required
    def api_knowledge_list():
        """Список примеров. Фильтр: ?report_type=Экономика&decision=ДА&active_only=1"""
        report_type = request.args.get('report_type', '')
        decision = request.args.get('decision', '')
        active_only = request.args.get('active_only', '1') == '1'

        query = FewShotExample.query
        if active_only:
            query = query.filter_by(is_active=True)
        if report_type:
            query = query.filter_by(report_type=report_type)
        if decision:
            query = query.filter_by(decision=decision)

        query = query.order_by(FewShotExample.created_at.desc())
        items = query.limit(500).all()

        # Статистика по типам
        stats = {}
        for rt in ['Экономика', 'Обзор СМИ', 'ЧП']:
            yes_count = FewShotExample.query.filter_by(report_type=rt, decision='ДА', is_active=True).count()
            no_count = FewShotExample.query.filter_by(report_type=rt, decision='НЕТ', is_active=True).count()
            stats[rt] = {'yes': yes_count, 'no': no_count, 'total': yes_count + no_count}

        return jsonify({
            "examples": [e.to_dict() for e in items],
            "stats": stats,
        })

    @app.route('/api/knowledge', methods=['POST'])
    @login_required
    def api_knowledge_add():
        """Добавить один или несколько примеров."""
        data = request.json
        examples = data.get('examples', [])
        if not examples and data.get('caption'):
            examples = [data]

        if not examples:
            return jsonify({"error": "Нет примеров для добавления"}), 400

        added = 0
        for ex in examples:
            caption = (ex.get('caption') or '').strip()
            if not caption:
                continue

            # Проверка дубликатов по заголовку и типу отчёта
            report_type = ex.get('report_type', 'Экономика')
            existing = FewShotExample.query.filter_by(
                caption=caption, report_type=report_type
            ).first()
            if existing:
                # Обновляем решение, если оно изменилось
                if existing.decision != ex.get('decision', 'ДА'):
                    existing.decision = ex.get('decision', 'ДА')
                    existing.reasoning = ex.get('reasoning', '')
                    existing.is_active = True
                continue

            entry = FewShotExample(
                report_type=report_type,
                decision=ex.get('decision', 'ДА'),
                caption=caption,
                text_preview=(ex.get('text_preview') or ex.get('text', ''))[:800],
                reasoning=ex.get('reasoning', ''),
                source_name=ex.get('source_name', ''),
                user_id=current_user.id,
            )
            db.session.add(entry)
            added += 1

        db.session.commit()
        return jsonify({"ok": True, "added": added})

    @app.route('/api/knowledge/<int:example_id>', methods=['PUT'])
    @login_required
    def api_knowledge_update(example_id):
        """Обновить пример (решение, reasoning, активность)."""
        ex = FewShotExample.query.get_or_404(example_id)
        data = request.json

        if 'decision' in data:
            ex.decision = data['decision']
        if 'reasoning' in data:
            ex.reasoning = data['reasoning']
        if 'is_active' in data:
            ex.is_active = data['is_active']
        if 'report_type' in data:
            ex.report_type = data['report_type']

        db.session.commit()
        return jsonify({"ok": True, "example": ex.to_dict()})

    @app.route('/api/knowledge/<int:example_id>', methods=['DELETE'])
    @login_required
    def api_knowledge_delete(example_id):
        """Удалить пример."""
        ex = FewShotExample.query.get_or_404(example_id)
        db.session.delete(ex)
        db.session.commit()
        return jsonify({"ok": True})

    @app.route('/api/knowledge/batch', methods=['POST'])
    @login_required
    def api_knowledge_batch():
        """Пакетное добавление из результатов pipeline — аналитик одобряет/отклоняет."""
        data = request.json
        decisions = data.get('decisions', [])
        report_type = data.get('report_type', 'Экономика')

        if not decisions:
            return jsonify({"error": "Нет решений"}), 400

        added = 0
        for d in decisions:
            caption = (d.get('caption') or '').strip()
            if not caption:
                continue

            existing = FewShotExample.query.filter_by(
                caption=caption, report_type=report_type
            ).first()
            if existing:
                existing.decision = d.get('decision', 'ДА')
                existing.reasoning = d.get('reasoning', '')
                existing.is_active = True
                continue

            entry = FewShotExample(
                report_type=report_type,
                decision=d.get('decision', 'ДА'),
                caption=caption,
                text_preview=(d.get('text_preview') or d.get('text', ''))[:800],
                reasoning=d.get('reasoning', ''),
                source_name=d.get('source_name', ''),
                user_id=current_user.id,
            )
            db.session.add(entry)
            added += 1

        db.session.commit()
        return jsonify({"ok": True, "added": added})

    # ─── API: RAG (индексация отчётов) ─────────────────────────
    @app.route('/api/rag/scan', methods=['POST'])
    @login_required
    def api_rag_scan():
        """Запускает сканирование DOCX-отчётов для RAG-индексирования."""
        data = request.get_json(silent=True) or {}
        base_path = data.get('path', None)  # если не указан — берётся NETWORK_SHARE_BASE

        def scan_worker(task, path):
            def progress_cb(pct, message):
                task.update(pct, message)
            result = scan_report_directory(base_path=path, progress_callback=progress_cb)
            return result

        task = task_manager.create_task(
            name='RAG: сканирование отчётов',
            target_func=scan_worker,
            args=(base_path,),
            user_id=current_user.id,
            job_type='rag_scan',
            payload={'path': base_path, 'user_id': current_user.id},
        )
        return jsonify({"ok": True, "task_id": task.id})

    @app.route('/api/rag/stats', methods=['GET'])
    @login_required
    def api_rag_stats():
        """Статистика RAG-индекса (ChromaDB)."""
        try:
            stats = get_rag_stats()
        except Exception as e:
            # Битый или недоступный индекс не должен ронять настройки
            traceback.print_exc()
            return jsonify({
                "total": 0,
                "with_embeddings": 0,
                "by_type": {},
                "error": f"RAG-индекс недоступен: {e}",
            })
        return jsonify(stats)

    @app.route('/api/rag/reindex', methods=['POST'])
    @login_required
    def api_rag_reindex():
        """Дозаполняет эмбеддинги для записей без них."""
        from .services.rag import reindex_embeddings

        def reindex_worker(task):
            def progress_cb(pct, message):
                task.update(pct, message)
            result = reindex_embeddings(progress_callback=progress_cb)
            return result

        task = task_manager.create_task(
            name='RAG: генерация эмбеддингов',
            target_func=reindex_worker,
            args=(),
            user_id=current_user.id,
            job_type='rag_reindex',
            payload={'user_id': current_user.id},
        )
        return jsonify({"ok": True, "task_id": task.id})

    @app.route('/api/rag/search', methods=['POST'])
    @login_required
    def api_rag_search():
        """Поиск похожих новостей в RAG-индексе."""
        data = request.json
        headline = data.get('headline', '')
        report_type = data.get('report_type', None)
        top_n = min(data.get('top_n', 5), 20)
        threshold = max(0.1, min(0.99, float(data.get('threshold', 0.5))))

        if not headline:
            return jsonify({"error": "Не указан заголовок"}), 400

        results = find_similar_from_reports(headline, report_type, top_n, threshold=threshold)
        return jsonify({"results": results})

    @app.route('/api/rag/cleanup', methods=['POST'])
    @login_required
    def api_rag_cleanup():
        """Быстрая очистка ChromaDB: удаляет мусор и дубликаты без переиндексации."""
        def cleanup_worker(task):
            def progress_cb(pct, message):
                task.update(pct, message)
            result = cleanup_index(progress_callback=progress_cb)
            return result

        task = task_manager.create_task(
            name='RAG: очистка индекса',
            target_func=cleanup_worker,
            args=(),
            user_id=current_user.id,
            job_type='rag_cleanup',
            payload={'user_id': current_user.id},
        )
        return jsonify({"ok": True, "task_id": task.id})

    @app.route('/api/rag/full-reindex', methods=['POST'])
    @login_required
    def api_rag_full_reindex():
        """Полная переиндексация: удаляет ChromaDB и сканирует все DOCX заново."""
        data = request.get_json(silent=True) or {}
        base_path = data.get('path', None)

        def reindex_worker(task, path):
            def progress_cb(pct, message):
                task.update(pct, message)
            result = full_reindex(base_path=path, progress_callback=progress_cb)
            return result

        task = task_manager.create_task(
            name='RAG: полная переиндексация',
            target_func=reindex_worker,
            args=(base_path,),
            user_id=current_user.id,
            job_type='rag_full_reindex',
            payload={'path': base_path, 'user_id': current_user.id},
        )
        return jsonify({"ok": True, "task_id": task.id})

    # ─── API: Доставка сводок (почта / синхронизация) ──────────
    def _api_delivery_email_worker(task, target_date, force, dry_run, user_id):
        return delivery_service.send_email_for_date(
            target_date, force=force, manual=True,
            user_id=user_id, dry_run=dry_run,
        )

    def _api_delivery_sync_worker(task, keyword, target_date, user_id):
        return delivery_service.sync_for_keyword(
            keyword, target_date, user_id=user_id, manual=True,
        )

    @app.route('/api/delivery', methods=['GET'])
    @login_required
    def api_delivery_overview():
        return jsonify(delivery_service.overview())

    @app.route('/api/delivery/email', methods=['POST'])
    @login_required
    def api_delivery_email():
        data = request.get_json(silent=True) or {}
        target_date = delivery_service.parse_date(data.get('date'))
        if target_date is None:
            target_date = datetime.now().date()
        force = bool(data.get('force'))
        dry_run = bool(data.get('dry_run'))
        task = task_manager.create_task(
            name='Отправка сводки на почту',
            target_func=_api_delivery_email_worker,
            args=(target_date, force, dry_run, current_user.id),
            user_id=current_user.id,
            job_type='delivery_email',
            payload={
                'date': target_date.isoformat(),
                'force': force,
                'dry_run': dry_run,
            },
        )
        return jsonify({'ok': True, 'task_id': task.id})

    @app.route('/api/delivery/sync', methods=['POST'])
    @login_required
    def api_delivery_sync():
        data = request.get_json(silent=True) or {}
        keyword = (data.get('keyword') or '').strip()
        if not keyword:
            return jsonify({'error': 'Укажите ключевое слово'}), 400
        target_date = delivery_service.parse_date(data.get('date'))
        if target_date is None:
            target_date = datetime.now().date()
        task = task_manager.create_task(
            name='Синхронизация сводок',
            target_func=_api_delivery_sync_worker,
            args=(keyword, target_date, current_user.id),
            user_id=current_user.id,
            job_type='delivery_sync',
            payload={'keyword': keyword, 'date': target_date.isoformat()},
        )
        return jsonify({'ok': True, 'task_id': task.id})

    @app.route('/api/delivery/sync-tasks', methods=['GET', 'POST'])
    @login_required
    def api_delivery_sync_tasks():
        if request.method == 'GET':
            return jsonify({
                'tasks': [t.to_dict() for t in SyncTask.query.order_by(SyncTask.time).all()]
            })
        data = request.get_json(silent=True) or {}
        keyword = (data.get('keyword') or '').strip()
        run_time = (data.get('time') or '').strip()
        if not keyword or not run_time:
            return jsonify({'error': 'Нужны keyword и time'}), 400
        try:
            datetime.strptime(run_time, '%H:%M')
        except ValueError:
            return jsonify({'error': 'Время в формате ЧЧ:ММ'}), 400
        task = SyncTask(
            keyword=keyword, time=run_time,
            active=bool(data.get('active', True)),
        )
        db.session.add(task)
        db.session.commit()
        return jsonify(task.to_dict()), 201

    @app.route('/api/delivery/sync-tasks/<int:task_id>', methods=['PATCH', 'DELETE'])
    @login_required
    def api_delivery_sync_task(task_id):
        task = db.session.get(SyncTask, task_id)
        if task is None:
            return jsonify({'error': 'Задача не найдена'}), 404
        if request.method == 'DELETE':
            db.session.delete(task)
            db.session.commit()
            return jsonify({'ok': True})
        data = request.get_json(silent=True) or {}
        if 'keyword' in data and str(data['keyword']).strip():
            task.keyword = str(data['keyword']).strip()
        if 'time' in data:
            value = str(data['time']).strip()
            try:
                datetime.strptime(value, '%H:%M')
            except ValueError:
                return jsonify({'error': 'Время в формате ЧЧ:ММ'}), 400
            task.time = value
        if 'active' in data:
            task.active = bool(data['active'])
        db.session.commit()
        return jsonify(task.to_dict())

    @app.route('/api/delivery/test-smtp', methods=['POST'])
    @login_required
    def api_delivery_test_smtp():
        return jsonify(delivery_service.test_smtp())

    @app.route('/api/delivery/logs', methods=['GET'])
    @login_required
    def api_delivery_logs():
        kind = (request.args.get('kind') or '').strip()
        try:
            limit = int(request.args.get('limit', 100))
        except (TypeError, ValueError):
            limit = 100
        return jsonify({'logs': delivery_service.list_logs(kind, limit)})

    # ─── API: Выгрузка UIML в Spider ───────────────────────────
    def _api_uiml_worker(task, trigger, user_id):
        return uiml_export_service.export_batch(
            trigger=trigger,
            user_id=user_id,
            progress_callback=task.update if task else None,
        )

    @app.route('/api/uiml', methods=['GET'])
    @login_required
    def api_uiml_overview():
        return jsonify(uiml_export_service.overview(is_admin=current_user.is_admin))

    @app.route('/api/uiml/export', methods=['POST'])
    @login_required
    def api_uiml_export():
        if not current_user.is_admin:
            return jsonify({'error': 'Доступ разрешён только администратору'}), 403
        task = task_manager.create_task(
            name='Выгрузка UIML в Spider',
            target_func=_api_uiml_worker,
            args=('manual', current_user.id),
            user_id=current_user.id,
            job_type='uiml_export',
            payload={'trigger': 'manual', 'user_id': current_user.id},
        )
        return jsonify({'ok': True, 'task_id': task.id})

    # ─── API: Парсеры новостей ─────────────────────────────────
    @app.route('/api/parsers', methods=['GET'])
    @login_required
    def api_parsers_list():
        parsers_service.seed_sources()
        parsers_service._apply_config_schedule()
        sources = ParserSource.query.order_by(ParserSource.name).all()
        runs = ParserRun.query.order_by(ParserRun.started_at.desc()).limit(50).all()
        return jsonify({
            'sources': [s.to_dict() for s in sources],
            'runs': [r.to_dict() for r in runs],
        })

    @app.route('/api/parsers', methods=['POST'])
    @login_required
    def api_parsers_create():
        data = request.get_json(silent=True) or {}
        try:
            source = parsers_service.add_source(
                name=data.get('name', ''),
                path=data.get('path', ''),
                kind=data.get('kind', 'rss'),
                interval_min=data.get('interval_min', 60),
                times=data.get('times'),
            )
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        return jsonify(source.to_dict()), 201

    @app.route('/api/parsers/run', methods=['POST'])
    @login_required
    def api_parsers_run():
        data = request.get_json(silent=True) or {}
        source_ids = data.get('source_ids') or []
        if data.get('source_id'):
            source_ids = [int(data['source_id'])]

        def parse_worker(task, ids):
            parsers_service.seed_sources()
            sources = [
                db.session.get(ParserSource, sid) for sid in ids
            ] if ids else ParserSource.query.filter_by(enabled=True).all()
            sources = [s for s in sources if s is not None]
            return parsers_service.run_sources(sources, task)

        task = task_manager.create_task(
            name='Парсеры новостей',
            target_func=parse_worker,
            args=(source_ids,),
            user_id=current_user.id,
            job_type='parse_news',
            payload={'source_ids': source_ids},
        )
        return jsonify({'ok': True, 'task_id': task.id})

    @app.route('/api/parsers/<int:source_id>', methods=['PATCH'])
    @login_required
    def api_parsers_update(source_id):
        source = db.session.get(ParserSource, source_id)
        if source is None:
            return jsonify({'error': 'Источник не найден'}), 404
        data = request.get_json(silent=True) or {}
        if 'enabled' in data:
            source.enabled = bool(data['enabled'])
        if 'interval_min' in data:
            source.interval_min = max(5, int(data['interval_min']))
        if 'name' in data and str(data['name']).strip():
            source.name = str(data['name']).strip()
        if 'kind' in data and str(data['kind']).strip():
            source.kind = str(data['kind']).strip()
        if 'path' in data and str(data['path']).strip():
            source.path = str(data['path']).strip().replace('\\', '/')
        if 'schedule_times' in data:
            times = [
                t for t in str(data['schedule_times']).replace(' ', '').split(',')
                if t
            ]
            parsers_service.set_schedules(source, times)
        db.session.commit()
        return jsonify(source.to_dict())

    @app.route('/api/parsers/<int:source_id>', methods=['DELETE'])
    @login_required
    def api_parsers_delete(source_id):
        source = db.session.get(ParserSource, source_id)
        if source is None:
            return jsonify({'error': 'Источник не найден'}), 404
        parsers_service.delete_source(source)
        return jsonify({'ok': True})

    @app.route('/api/parsers/<int:source_id>/schedule', methods=['PUT'])
    @login_required
    def api_parsers_schedule(source_id):
        source = db.session.get(ParserSource, source_id)
        if source is None:
            return jsonify({'error': 'Источник не найден'}), 404
        data = request.get_json(silent=True) or {}
        times = data.get('times') or []
        parsers_service.set_schedules(source, times)
        db.session.commit()
        return jsonify(source.to_dict())

    @app.route('/api/parsers/runs/<int:run_id>', methods=['GET'])
    @login_required
    def api_parser_run(run_id):
        run = db.session.get(ParserRun, run_id)
        if run is None:
            return jsonify({'error': 'Запуск не найден'}), 404
        return jsonify(run.to_detail())

    @app.route('/api/parsers/db-status', methods=['GET'])
    @login_required
    def api_parsers_db_status():
        return jsonify(parsers_service.db_status())

    @app.route('/api/parsers/cleanup-duplicates', methods=['POST'])
    @login_required
    def api_parsers_cleanup():
        if not current_user.is_admin:
            return jsonify({'error': 'Только администратор'}), 403
        try:
            deleted = parsers_service.cleanup_duplicates()
        except Exception as exc:
            return jsonify({'error': str(exc)}), 500
        return jsonify({'ok': True, 'deleted': deleted})

    # ─── API: Лента постов Telegram ────────────────────────────
    @app.route('/api/tg/posts', methods=['GET'])
    @login_required
    def api_tg_posts():
        channel = (request.args.get('channel') or '').strip()
        q = (request.args.get('q') or '').strip().lower()
        spam = (request.args.get('spam') or '').strip().lower()
        ai = (request.args.get('ai') or '').strip().lower()
        page = max(1, request.args.get('page', 1, type=int))
        per_page = min(100, max(10, request.args.get('per_page', 30, type=int)))
        query = TgPost.query
        if channel:
            query = query.filter(TgPost.channel_username == channel)
        if q:
            like = f'%{q}%'
            query = query.filter(or_(
                func.lower(TgPost.text).like(like),
                func.lower(TgPost.title).like(like),
                func.lower(TgPost.channel_username).like(like),
            ))
        if spam in ('spam', 'review', 'clean'):
            query = query.filter(TgPost.spam_label == spam)
        elif spam == 'unchecked':
            query = query.filter(or_(
                TgPost.spam_label.is_(None),
                TgPost.spam_label == '',
            ))
        if ai in ('ai', 'review', 'human'):
            query = query.filter(TgPost.ai_label == ai)
        elif ai == 'unchecked':
            query = query.filter(or_(
                TgPost.ai_label.is_(None),
                TgPost.ai_label == '',
            ))
        query = query.order_by(TgPost.posted_at.desc())
        total = query.count()
        rows = query.offset((page - 1) * per_page).limit(per_page).all()
        return jsonify({
            'posts': [p.to_dict() for p in rows],
            'total': total, 'page': page, 'per_page': per_page,
        })

    @app.route('/api/tg/posts/<int:post_id>/spam', methods=['POST'])
    @login_required
    def api_tg_post_spam(post_id):
        data = request.get_json(silent=True) or {}
        try:
            return jsonify(tg_posts_service.moderate_post(
                post_id, data.get('label'), current_user,
            ))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        except LookupError as exc:
            return jsonify({'error': str(exc)}), 404

    @app.route('/api/tg/posts/sync', methods=['POST'])
    @login_required
    def api_tg_posts_sync():
        data = request.get_json(silent=True) or {}

        def tg_worker(task, limit, transport):
            return tg_posts_service.sync_batch(task, limit=limit, transport=transport)

        task = task_manager.create_task(
            name='Посты Telegram',
            target_func=tg_worker,
            args=(data.get('limit'), data.get('transport')),
            user_id=current_user.id,
            job_type='tg_posts',
            payload={'limit': data.get('limit'), 'transport': data.get('transport')},
        )
        return jsonify({'ok': True, 'task_id': task.id})

    @app.route('/api/tg/posts/stats', methods=['GET'])
    @login_required
    def api_tg_posts_stats():
        return jsonify(tg_posts_service.stats())

    @app.route('/api/tg/posts/settings', methods=['GET'])
    @login_required
    def api_tg_posts_settings():
        return jsonify(tg_posts_service.settings())

    @app.route('/api/tg/monitor', methods=['GET'])
    @login_required
    def api_tg_monitor():
        search = (request.args.get('q') or '').strip()
        page = max(1, request.args.get('page', 1, type=int))
        per_page = min(100, max(10, request.args.get('per_page', 30, type=int)))
        return jsonify(tg_posts_service.monitor_channels(search, page, per_page))

    @app.route('/api/tg/channels/<int:channel_id>', methods=['PATCH'])
    @login_required
    def api_tg_channel_monitor(channel_id):
        channel = db.session.get(TgChannel, channel_id)
        if channel is None:
            return jsonify({'error': 'Канал не найден'}), 404
        data = request.get_json(silent=True) or {}
        if 'tg_monitor' in data:
            channel.tg_monitor = bool(data['tg_monitor'])
        if 'tg_interval_min' in data:
            channel.tg_interval_min = max(5, int(data['tg_interval_min']))
        db.session.commit()
        return jsonify(channel.to_dict())

    @app.route('/api/tg/channels/<int:channel_id>/sync', methods=['POST'])
    @login_required
    def api_tg_channel_sync(channel_id):
        channel = db.session.get(TgChannel, channel_id)
        if channel is None:
            return jsonify({'error': 'Канал не найден'}), 404
        try:
            added, updated = tg_posts_service.sync_channel(channel)
        except Exception as exc:
            channel.tg_last_error = str(exc)[:500]
            channel.tg_last_sync_at = datetime.utcnow()
            db.session.commit()
            return jsonify({'error': str(exc)}), 502
        return jsonify({
            'ok': True, 'added': added, 'updated': updated,
            'channel': channel.to_dict(),
        })

    # ─── API: Telegram-каталог (TG Atlas) ─────────────────────
    @app.route('/api/tg/stats', methods=['GET'])
    @login_required
    def api_tg_stats():
        total = TgChannel.query.count()
        if total == 0:
            return jsonify({
                'total': 0, 'posts': 0, 'subscribers': 0,
                'by_type': {}, 'top_regions': [], 'top_subcategories': [],
            })

        total_subs = db.session.query(
            func.coalesce(func.sum(TgChannel.subscribers), 0)
        ).scalar() or 0

        by_type = {
            (value or 'unknown'): count
            for value, count in db.session.query(
                TgChannel.channel_type, func.count(TgChannel.id)
            ).group_by(TgChannel.channel_type).all()
        }

        top_regions = [
            {'region': region or 'Без привязки', 'count': count}
            for region, count in db.session.query(
                TgChannel.region, func.count(TgChannel.id)
            ).group_by(TgChannel.region)
             .order_by(desc(func.count(TgChannel.id)))
             .limit(8).all()
        ]

        top_subcategories = [
            {'subcategory': sub or 'другое', 'count': count}
            for sub, count in db.session.query(
                TgChannel.subcategory, func.count(TgChannel.id)
            ).group_by(TgChannel.subcategory)
             .order_by(desc(func.count(TgChannel.id)))
             .limit(10).all()
        ]

        return jsonify({
            'total': total,
            'posts': TgPost.query.count(),
            'subscribers': int(total_subs),
            'by_type': by_type,
            'top_regions': top_regions,
            'top_subcategories': top_subcategories,
        })

    @app.route('/api/tg/filters', methods=['GET'])
    @login_required
    def api_tg_filters():
        regions = [r for (r,) in db.session.query(TgChannel.region).distinct().all() if r]
        subcategories = [s for (s,) in db.session.query(TgChannel.subcategory).distinct().all() if s]
        types = [t for (t,) in db.session.query(TgChannel.channel_type).distinct().all() if t]

        group_counts = {
            group_id: count
            for group_id, count in db.session.query(
                TgChannel.topic_group, func.count(TgChannel.id)
            ).group_by(TgChannel.topic_group).all()
            if group_id
        }
        topic_counts = {
            topic_id: count
            for topic_id, count in db.session.query(
                TgChannel.topic, func.count(TgChannel.id)
            ).group_by(TgChannel.topic).all()
            if topic_id
        }

        # Полная таксономия TG Atlas: 18 групп и 55 тем, включая темы без каналов
        taxonomy = {}
        taxonomy_path = os.path.join(BASE_DIR, 'web', 'data', 'tg_taxonomy.json')
        if not os.path.exists(taxonomy_path):
            taxonomy_path = os.path.join(BASE_DIR, 'scripts', 'data', 'tg_taxonomy.json')
        try:
            with open(taxonomy_path, encoding='utf-8') as f:
                taxonomy = json.load(f)
        except (OSError, ValueError):
            taxonomy = {}

        if taxonomy.get('groups') and taxonomy.get('topics'):
            groups = [
                {
                    'id': group['id'],
                    'label': group['label'],
                    'count': group_counts.get(group['id'], 0),
                }
                for group in taxonomy['groups']
            ]
            topics = [
                {
                    'id': topic['id'],
                    'label': topic['label'],
                    'count': topic_counts.get(topic['id'], 0),
                    'group': topic.get('group', ''),
                }
                for topic in taxonomy['topics']
            ]
        else:
            groups = [
                {'id': group_id, 'label': label or group_id, 'count': count}
                for group_id, label, count in db.session.query(
                    TgChannel.topic_group,
                    TgChannel.topic_group_label,
                    func.count(TgChannel.id),
                ).group_by(TgChannel.topic_group, TgChannel.topic_group_label)
                 .order_by(desc(func.count(TgChannel.id))).all()
                if group_id
            ]

            topics = [
                {'id': topic_id, 'label': label or topic_id, 'count': count}
                for topic_id, label, count in db.session.query(
                    TgChannel.topic,
                    TgChannel.topic_label,
                    func.count(TgChannel.id),
                ).group_by(TgChannel.topic, TgChannel.topic_label)
                 .order_by(desc(func.count(TgChannel.id))).all()
                if topic_id
            ]

        return jsonify({
            'regions': sorted(regions),
            'subcategories': sorted(subcategories),
            'types': sorted(types),
            'groups': groups,
            'topics': topics,
        })

    @app.route('/api/tg/channels', methods=['GET'])
    @login_required
    def api_tg_channels():
        search = (request.args.get('q') or '').strip().lower()
        region = (request.args.get('region') or '').strip()
        subcategory = (request.args.get('subcategory') or '').strip()
        group = (request.args.get('group') or '').strip()
        topic = (request.args.get('topic') or '').strip()
        channel_type = (request.args.get('channel_type') or '').strip()
        min_subs = request.args.get('min_subs', type=int) or 0
        sort = request.args.get('sort') or 'subscribers'
        page = max(1, request.args.get('page', 1, type=int))
        per_page = min(100, max(10, request.args.get('per_page', 30, type=int)))

        query = TgChannel.query
        if search:
            query = query.filter(TgChannel.search_text.like(f'%{search}%'))
        if region:
            query = query.filter(TgChannel.region == region)
        if subcategory:
            query = query.filter(TgChannel.subcategory == subcategory)
        if group:
            query = query.filter(TgChannel.topic_group == group)
        if topic:
            query = query.filter(TgChannel.topic == topic)
        if channel_type:
            query = query.filter(TgChannel.channel_type == channel_type)
        if min_subs:
            query = query.filter(TgChannel.subscribers >= min_subs)

        total = query.count()

        if sort == 'name':
            query = query.order_by(TgChannel.name.asc())
        elif sort == 'fresh':
            query = query.order_by(TgChannel.last_meta_at.desc())
        else:
            query = query.order_by(TgChannel.subscribers.desc())

        rows = query.offset((page - 1) * per_page).limit(per_page).all()

        return jsonify({
            'channels': [r.to_dict() for r in rows],
            'total': total,
            'page': page,
            'per_page': per_page,
        })

    @app.route('/api/tg/channels/<username>', methods=['GET'])
    @login_required
    def api_tg_channel(username):
        channel = TgChannel.query.filter_by(username=username).first()
        if channel is None:
            return jsonify({'error': 'Канал не найден'}), 404

        posts = (TgPost.query
                 .filter_by(channel_id=channel.id)
                 .order_by(TgPost.posted_at.desc())
                 .limit(12).all())

        data = channel.to_dict()
        data['posts'] = [p.to_dict() for p in posts]
        data['posts_total'] = TgPost.query.filter_by(channel_id=channel.id).count()
        return jsonify(data)

    @app.route('/api/tg/map', methods=['GET'])
    @login_required
    def api_tg_map():
        """Раскладка каналов для Canvas-карты: тематическая или ML (TF-IDF + SVD)."""
        mode = request.args.get('mode', 'topics')
        if mode not in ('topics', 'regions', 'semantic'):
            mode = 'topics'

        # Предрасчитанные раскладки (scripts/build_tg_map.py)
        try:
            with open(TG_MAP_PATH, encoding='utf-8') as f:
                precomputed = json.load(f)
            payload = precomputed.get(mode)
            if payload and payload.get('nodes'):
                payload['mode'] = mode
                return jsonify(payload)
        except (OSError, ValueError):
            pass

        if mode == 'regions':
            mode = 'topics'

        channels = TgChannel.query.all()
        cached = _TG_MAP_CACHE.get(mode)
        if cached and cached.get('count') == len(channels):
            return jsonify(cached['payload'])

        import math
        import zlib

        groups = []
        coords = {}
        meta = {
            c.username: {
                'topic': c.topic or 'general',
                'topic_label': c.topic_label or 'Общая повестка',
                'group': c.topic_group or 'other_group',
                'group_label': c.topic_group_label or 'Тема не уточнена',
            }
            for c in channels
        }

        if mode == 'semantic':
            try:
                from sklearn.feature_extraction.text import TfidfVectorizer
                from sklearn.decomposition import TruncatedSVD
                from sklearn.manifold import TSNE
                import numpy as np

                docs = [
                    (c.search_text or f'{c.name or ""} {c.username}').strip() or c.username
                    for c in channels
                ]
                vectorizer = TfidfVectorizer(
                    max_features=6000, ngram_range=(1, 2), min_df=1, sublinear_tf=True,
                )
                matrix = vectorizer.fit_transform(docs)

                # Сначала сжимаем TF-IDF, затем t-SNE для читаемой 2D-раскладки
                n_components = min(40, max(2, min(matrix.shape) - 1))
                reduced = TruncatedSVD(n_components=n_components, random_state=42).fit_transform(matrix)

                perplexity = max(5, min(30, len(channels) // 20))
                points = TSNE(
                    n_components=2,
                    perplexity=perplexity,
                    init='pca',
                    learning_rate='auto',
                    random_state=42,
                ).fit_transform(reduced)

                xs = points[:, 0]
                ys = points[:, 1]
                span_x = float(xs.max() - xs.min()) or 1.0
                span_y = float(ys.max() - ys.min()) or 1.0
                scale = 1800.0 / max(span_x, span_y)
                center_x = (float(xs.max()) + float(xs.min())) / 2
                center_y = (float(ys.max()) + float(ys.min())) / 2
                for c, x, y in zip(channels, xs, ys):
                    coords[c.username] = (
                        float((x - center_x) * scale),
                        float((y - center_y) * scale),
                    )
            except Exception:
                traceback.print_exc()
                mode = 'topics'

        if mode == 'topics':
            from collections import Counter

            # Для «общей повестки» острова строим по регионам, остальное — по темам
            general_groups = {'society', 'other_group'}
            region_counts = Counter(
                (c.region or 'Без региона')
                for c in channels
                if meta[c.username]['group'] in general_groups
            )
            top_regions = {name for name, _ in region_counts.most_common(8)}

            buckets = {}
            labels = {}
            kinds = {}
            for c in channels:
                info = meta[c.username]
                if info['group'] in general_groups:
                    region = c.region or 'Без региона'
                    visible = region if region in top_regions else 'Другие регионы'
                    key = f'reg:{visible}'
                    label = visible
                    kind = 'region'
                else:
                    key = f'grp:{info["group"]}'
                    label = info['group_label']
                    kind = 'topic'
                buckets.setdefault(key, []).append(c)
                labels[key] = label
                kinds[key] = kind

            ordered = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            count = max(1, len(ordered))
            ring = 820.0 if count > 1 else 0.0

            for index, (key, items) in enumerate(ordered):
                angle = 2 * math.pi * index / count
                cx = ring * math.cos(angle)
                cy = ring * math.sin(angle)
                groups.append({
                    'name': key,
                    'label': labels[key],
                    'kind': kinds[key],
                    'count': len(items),
                    'x': round(cx, 1),
                    'y': round(cy, 1),
                })
                items.sort(key=lambda c: -(c.subscribers or 0))
                for j, c in enumerate(items):
                    seed = zlib.crc32(c.username.encode('utf-8'))
                    jitter_angle = ((seed % 1000) / 1000.0 - 0.5) * 0.9
                    jitter_radius = 0.82 + ((seed >> 10) % 1000) / 1000.0 * 0.36
                    spiral = j * 2.39996323 + jitter_angle
                    radius = 24.0 * math.sqrt(j + 1) * jitter_radius
                    coords[c.username] = (
                        cx + radius * math.cos(spiral),
                        cy + radius * math.sin(spiral),
                    )

        nodes = []
        for c in channels:
            point = coords.get(c.username)
            if point is None:
                continue
            nodes.append({
                'username': c.username,
                'name': c.name or c.username,
                'subscribers': c.subscribers or 0,
                'subcategory': c.subcategory or 'другое',
                'topic': meta[c.username]['topic'],
                'topic_label': meta[c.username]['topic_label'],
                'topic_group': meta[c.username]['group'],
                'topic_group_label': meta[c.username]['group_label'],
                'region': c.region or '',
                'channel_type': c.channel_type or '',
                'x': round(point[0], 1),
                'y': round(point[1], 1),
            })

        payload = {'mode': mode, 'nodes': nodes, 'groups': groups}
        _TG_MAP_CACHE[mode] = {'count': len(channels), 'payload': payload}
        return jsonify(payload)

    # ─── API: Автоматические сводки по расписанию ──────────────
    # Расписания хранятся в SQLite (таблица schedules) и переживают рестарт.
    _scheduler_thread = [None]
    _parser_state = {'active': False, 'since': None}
    _tg_state = {'active': False, 'since': None}
    _focus_state = {'active': False, 'since': None, 'slot': None}
    _delivery_email_state = {'active': False, 'since': None}
    _delivery_sync_state = {'active': False, 'since': None}
    _last_email_check = [None]
    try:
        SCHEDULE_GRACE_HOURS = float(os.environ.get('SCHEDULE_GRACE_HOURS', '2'))
    except ValueError:
        SCHEDULE_GRACE_HOURS = 2.0

    def _set_schedule_status(schedule_id, status, error=None):
        """Обновляет состояние последнего запуска расписания."""
        try:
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
                    f'{getattr(row, "report_type", "?")} (id={schedule_id}): {error}',
                )
        except Exception:
            db.session.rollback()
            traceback.print_exc()

    def _run_scheduled_pipeline(schedule_id, schedule):
        """Запускает pipeline по расписанию (в контексте приложения)."""
        with app.app_context():
            report_type = schedule['report_type']
            source_ids = schedule.get('sources', [])
            # Пороги: всегда читаем из сохранённых настроек
            saved_thresholds = AppSettings.get('ml_thresholds', DEFAULT_ML_THRESHOLDS)
            ml_threshold = saved_thresholds.get(report_type, 0.75)
            group_threshold = schedule.get('group_threshold', 0.55)
            rag_threshold = schedule.get('rag_threshold', 0.5)
            skip_grp = schedule.get('skip_grouping', False)
            clean_txt = schedule.get('clean_text', True)
            hours_back = schedule.get('hours_back', 6)

            app.logger.info('[AutoSchedule] %s: ML-порог=%.2f (из настроек), group=%.2f, rag=%.2f',
                            report_type, ml_threshold, group_threshold, rag_threshold)

            from datetime import timedelta
            end_dt = datetime.now()
            start_dt = end_dt - timedelta(hours=hours_back)

            start_str = start_dt.strftime('%Y-%m-%d %H:%M:%S')
            end_str = end_dt.strftime('%Y-%m-%d %H:%M:%S')

            try:
                news = fetch_news(start_str, end_str, source_ids or None)
            except Exception as e:
                print(f"[AutoSchedule] Ошибка загрузки новостей: {e}")
                _set_schedule_status(schedule_id, 'error', str(e))
                return

            if not news:
                print(f"[AutoSchedule] Нет новостей для '{report_type}' ({start_str} – {end_str})")
                _set_schedule_status(schedule_id, 'empty', 'Нет новостей за период')
                return

            print(f"[AutoSchedule] Запуск pipeline '{report_type}': {len(news)} новостей")

            def progress_cb(stage, pct, message):
                pipeline_logger = logging.getLogger('pipeline')
                pipeline_logger.info('[AutoSchedule %s] Этап %d (%d%%): %s',
                                     report_type, stage, pct, message)

            try:
                user_id = resolve_user_id(schedule.get('created_by'))
                result = run_report(
                    news, report_type, user_id,
                    progress_callback=progress_cb,
                    ml_threshold=ml_threshold, group_threshold=group_threshold,
                    rag_threshold=rag_threshold, skip_grouping=skip_grp,
                    clean_text=clean_txt,
                )

                llm_decisions = result.get('llm_decisions', [])
                pipeline_log = logging.getLogger('pipeline')

                # Логируем сводку по решениям LLM
                approved = [d for d in llm_decisions if d.get('decision') == 'ДА']
                rejected = [d for d in llm_decisions if d.get('decision') == 'НЕТ']
                pipeline_log.info('═══ Авто-сводка "%s" — итого: одобрено %d, отклонено %d ═══',
                                  report_type, len(approved), len(rejected))
                if rejected:
                    pipeline_log.info('── Отклонённые новости (мусор / нерелевант) ──')
                    for d in rejected:
                        pipeline_log.info('  ✗ "%s" | причина: %s',
                                          d.get('caption', '?'), d.get('reasoning', '—'))
                if result.get('texts_cleaned', 0) > 0:
                    pipeline_log.info('── Очистка текстов: исправлено %d текстов ──',
                                      result['texts_cleaned'])

                if result.get('news_count'):
                    print(f"[AutoSchedule] Готово: '{report_type}' → "
                          f"{result.get('save_path') or 'ошибка сохранения'}")

            except Exception as e:
                print(f"[AutoSchedule] Ошибка pipeline: {e}")
                traceback.print_exc()
                _set_schedule_status(schedule_id, 'error', str(e))
                return

            _set_schedule_status(schedule_id, 'success')

    def _scheduler_loop():
        """Фоновый поток: читает расписания из БД каждые 30 секунд."""
        import time as _time
        _last_parse = _last_tg = None
        _seeded = False
        while True:
            _time.sleep(30)
            try:
                with app.app_context():
                    now = datetime.now()
                    today = now.date().isoformat()
                    to_start = []

                    if not _seeded:
                        parsers_service.seed_sources()
                        parsers_service._apply_config_schedule()
                        delivery_service.seed_sync_tasks()
                        _seeded = True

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
                        # Догоняем пропущенный запуск только в пределах grace-окна
                        if (now - due).total_seconds() > SCHEDULE_GRACE_HOURS * 3600:
                            continue

                        row.last_fired_date = today
                        row.last_fired_at = now
                        row.last_status = 'running'
                        row.last_error = None
                        db.session.commit()
                        to_start.append((row.id, row.to_dict()))

                    for sid, payload in to_start:
                        threading.Thread(
                            target=_run_scheduled_pipeline,
                            args=(sid, payload),
                            daemon=True,
                        ).start()

                    # Фокус-сводки: 09:00 / 14:00 / 18:00.
                    if not _focus_state['active']:
                        focus_slot = focus_report_service.due_slot(
                            now, SCHEDULE_GRACE_HOURS,
                        )
                        if focus_slot:
                            claimed = focus_report_service.claim_due(focus_slot)
                            if claimed:
                                _focus_state['active'] = True
                                _focus_state['since'] = now
                                _focus_state['slot'] = focus_slot
                                try:
                                    task_manager.create_task(
                                        name=f'Фокус-сводки {focus_slot}',
                                        target_func=_local_focus_worker,
                                        args=(claimed, focus_slot),
                                        job_type='focus_reports',
                                        payload={
                                            'slot': focus_slot,
                                            'report_ids': claimed,
                                        },
                                    )
                                except Exception:
                                    _focus_state['active'] = False
                                    _focus_state['since'] = None
                                    _focus_state['slot'] = None
                                    focus_report_service.reset_claim(
                                        claimed, 'Не удалось запустить задачу',
                                    )
                                    raise

                    # Парсеры новостей по времени/интервалу.
                    # Не запускаем новую партию, пока предыдущая ещё работает.
                    parser_stale_after = (
                        PARSER_TIMEOUT_SECONDS * max(PARSER_BATCH, 1) + 600
                    )
                    if (_parser_state['active'] and _parser_state['since']
                            and (now - _parser_state['since']).total_seconds()
                            > parser_stale_after):
                        _parser_state['active'] = False
                        _parser_state['since'] = None
                    if (not _parser_state['active']
                            and (_last_parse is None
                                 or (now - _last_parse).total_seconds() >= 300)):
                        due_sources = parsers_service.due_sources(now, limit=PARSER_BATCH)
                        if due_sources:
                            source_ids = [s.id for s in due_sources]
                            _parser_state['active'] = True
                            _parser_state['since'] = now
                            try:
                                task_manager.create_task(
                                    name='Парсеры новостей',
                                    target_func=_local_parse_worker,
                                    args=(source_ids,),
                                    job_type='parse_news',
                                    payload={'source_ids': source_ids},
                                )
                            except Exception:
                                _parser_state['active'] = False
                                _parser_state['since'] = None
                                raise
                            _last_parse = now

                    # UIML: автоматическая выгрузка после цикла парсеров.
                    if uiml_export_service.cycle_due(now):
                        if uiml_export_service.claim_auto():
                            try:
                                task_manager.create_task(
                                    name='Выгрузка UIML в Spider',
                                    target_func=_local_uiml_worker,
                                    args=('auto', None),
                                    job_type='uiml_export',
                                    payload={'trigger': 'auto'},
                                )
                            except Exception:
                                uiml_export_service.release_auto()
                                raise

                    # Посты Telegram раз в TG_POSTS_INTERVAL_MIN минут
                    if (_tg_state['active'] and _tg_state['since']
                            and (now - _tg_state['since']).total_seconds() > 7200):
                        _tg_state['active'] = False
                        _tg_state['since'] = None
                    if (not _tg_state['active']
                            and (_last_tg is None or (
                                now - _last_tg
                            ).total_seconds() >= TG_POSTS_INTERVAL_MIN * 60)):
                        _tg_state['active'] = True
                        _tg_state['since'] = now
                        try:
                            task_manager.create_task(
                                name='Посты Telegram',
                                target_func=_local_tg_worker,
                                args=(),
                                job_type='tg_posts',
                                payload={},
                            )
                        except Exception:
                            _tg_state['active'] = False
                            _tg_state['since'] = None
                            raise
                        _last_tg = now

                    # Доставка: почта — проверка сводки в окне 19:00–00:30
                    if DELIVERY_SCHEDULER:
                        if (_delivery_email_state['active']
                                and _delivery_email_state['since']
                                and (now - _delivery_email_state['since']).total_seconds() > 3600):
                            _delivery_email_state['active'] = False
                            _delivery_email_state['since'] = None
                        if (not _delivery_email_state['active']
                                and (_last_email_check[0] is None
                                     or (now - _last_email_check[0]).total_seconds()
                                     >= EMAIL_CHECK_INTERVAL_MIN * 60)):
                            _last_email_check[0] = now
                            target_date = delivery_service.email_check_due(now)
                            if target_date:
                                _delivery_email_state['active'] = True
                                _delivery_email_state['since'] = now
                                try:
                                    task_manager.create_task(
                                        name='Отправка сводки на почту',
                                        target_func=_local_delivery_email_worker,
                                        args=(target_date,),
                                        job_type='delivery_email',
                                        payload={'date': target_date.isoformat()},
                                    )
                                except Exception:
                                    _delivery_email_state['active'] = False
                                    _delivery_email_state['since'] = None
                                    raise

                    # Доставка: синхронизация DOCX на другой сервер
                    if DELIVERY_SCHEDULER:
                        if (_delivery_sync_state['active']
                                and _delivery_sync_state['since']
                                and (now - _delivery_sync_state['since']).total_seconds() > 7200):
                            _delivery_sync_state['active'] = False
                            _delivery_sync_state['since'] = None
                        if not _delivery_sync_state['active']:
                            due_tasks = delivery_service.due_sync_tasks(now)
                            if due_tasks:
                                keywords = [t.keyword for t in due_tasks]
                                _delivery_sync_state['active'] = True
                                _delivery_sync_state['since'] = now
                                try:
                                    task_manager.create_task(
                                        name='Синхронизация сводок',
                                        target_func=_local_delivery_sync_worker,
                                        args=(keywords, now.date()),
                                        job_type='delivery_sync',
                                        payload={'keywords': keywords},
                                    )
                                except Exception:
                                    _delivery_sync_state['active'] = False
                                    _delivery_sync_state['since'] = None
                                    for t in due_tasks:
                                        t.last_run_date = None
                                    db.session.commit()
                                    raise
            except Exception:
                traceback.print_exc()

    def _local_parse_worker(task, source_ids):
        uiml_export_service.mark_parser_started()
        try:
            sources = [db.session.get(ParserSource, sid) for sid in source_ids]
            return parsers_service.run_sources(
                [s for s in sources if s], task,
                activity_callback=uiml_export_service.mark_parser_activity,
            )
        finally:
            uiml_export_service.mark_parser_finished()
            _parser_state['active'] = False
            _parser_state['since'] = None

    def _local_tg_worker(task):
        try:
            return tg_posts_service.sync_batch(task)
        finally:
            _tg_state['active'] = False
            _tg_state['since'] = None

    def _local_focus_worker(task, report_ids, slot_key):
        try:
            return focus_report_service.run_focus_reports(
                report_ids,
                slot_key,
                task.update if task else None,
            )
        finally:
            _focus_state['active'] = False
            _focus_state['since'] = None
            _focus_state['slot'] = None

    def _local_delivery_email_worker(task, target_date):
        try:
            return delivery_service.send_email_for_date(
                target_date, force=False, manual=False,
            )
        finally:
            _delivery_email_state['active'] = False
            _delivery_email_state['since'] = None

    def _local_delivery_sync_worker(task, keywords, target_date):
        try:
            results = []
            for index, keyword in enumerate(keywords):
                if task:
                    task.update(
                        int(index / max(len(keywords), 1) * 100),
                        f'Синхронизация: {keyword}',
                    )
                results.append(delivery_service.sync_for_keyword(
                    keyword, target_date, manual=False,
                ))
            return {'results': results}
        finally:
            _delivery_sync_state['active'] = False
            _delivery_sync_state['since'] = None

    def _local_uiml_worker(task, trigger, user_id):
        return uiml_export_service.export_batch(
            trigger=trigger,
            user_id=user_id,
            progress_callback=task.update if task else None,
        )

    def _ensure_scheduler():
        """Запускает планировщик, если ещё не запущен."""
        if app.config.get('TESTING') or USE_REDIS_TASKS:
            return
        if _scheduler_thread[0] is None or not _scheduler_thread[0].is_alive():
            uiml_export_service.reset_parser_activity()
            t = threading.Thread(target=_scheduler_loop, daemon=True)
            t.start()
            _scheduler_thread[0] = t

    # ─── API: Фокус-сводки по ключевым словам ──────────────────────────────
    def _focus_channel_details(report):
        channels = report.channels_list()
        if not channels:
            return []
        rows = (
            TgChannel.query
            .filter(func.lower(TgChannel.username).in_(channels))
            .all()
        )
        by_username = {(row.username or '').lower(): row for row in rows}
        details = []
        for username in channels:
            row = by_username.get(username)
            details.append({
                'username': username,
                'name': (row.name if row else username) or username,
                'subscribers': (row.subscribers if row else 0) or 0,
                'topic_group_label': (row.topic_group_label if row else '') or '',
            })
        return details

    def _focus_payload(report, include_channels=False, include_runs=False):
        data = report.to_dict()
        if include_channels:
            data['channel_details'] = _focus_channel_details(report)
        if include_runs:
            data['runs'] = [
                run.to_dict()
                for run in report.runs.order_by(FocusRun.created_at.desc()).limit(20).all()
            ]
        return data

    def _focus_get(report_id):
        report = db.session.get(FocusReport, report_id)
        if report is None:
            return None, (jsonify({'error': 'Фокус-сводка не найдена'}), 404)
        if not current_user.is_admin and report.user_id != current_user.id:
            return None, (jsonify({'error': 'Нет доступа к этой сводке'}), 403)
        return report, None

    def _focus_parse_selection(data):
        channels = focus_report_service.parse_channels(data.get('channels'))
        if not channels:
            return None, None, 'Выберите хотя бы один Telegram-канал'
        existing = {
            (row.username or '').lower()
            for row in TgChannel.query.filter(func.lower(TgChannel.username).in_(channels)).all()
        }
        invalid = [channel for channel in channels if channel not in existing]
        if invalid:
            return None, None, 'Не найдены каналы: ' + ', '.join(invalid[:6])
        keywords = focus_report_service.parse_keywords(data.get('keywords'))
        if not keywords:
            return None, None, 'Добавьте хотя бы одно ключевое слово'
        return channels, keywords, None

    def _focus_validate(data, report=None):
        name = re.sub(r'\s+', ' ', str(data.get('name') or '')).strip()
        if not name or len(name) > 120:
            return None, 'Название должно быть от 1 до 120 символов'
        owner_id = report.user_id if report else current_user.id
        duplicate = FocusReport.query.filter(
            FocusReport.user_id == owner_id,
            func.lower(FocusReport.name) == name.lower(),
        )
        if report is not None:
            duplicate = duplicate.filter(FocusReport.id != report.id)
        if duplicate.first() is not None:
            return None, 'Сводка с таким названием уже есть'
        channels, keywords, error = _focus_parse_selection(data)
        if error:
            return None, error
        return {'name': name, 'channels': channels, 'keywords': keywords}, None

    @app.route('/api/focus/reports', methods=['GET'])
    @login_required
    def api_focus_reports():
        query = FocusReport.query
        if not current_user.is_admin:
            query = query.filter_by(user_id=current_user.id)
        reports = query.order_by(FocusReport.created_at.desc()).all()
        used = FocusReport.query.filter_by(user_id=current_user.id).count()
        limit = None if current_user.is_admin else focus_report_service.MAX_FOCUS_REPORTS
        return jsonify({
            'reports': [
                _focus_payload(report, include_channels=True)
                for report in reports
            ],
            'is_admin': bool(current_user.is_admin),
            'limit': limit,
            'used': used,
            'can_create': bool(current_user.is_admin or used < focus_report_service.MAX_FOCUS_REPORTS),
            'schedule_times': focus_report_service.SCHEDULE_TIMES,
        })

    @app.route('/api/focus/reports', methods=['POST'])
    @login_required
    def api_focus_report_create():
        used = FocusReport.query.filter_by(user_id=current_user.id).count()
        if not current_user.is_admin and used >= focus_report_service.MAX_FOCUS_REPORTS:
            return jsonify({
                'error': f'Достигнут лимит: {focus_report_service.MAX_FOCUS_REPORTS} фокус-сводки'
            }), 400
        data = request.get_json(silent=True) or {}
        payload, error = _focus_validate(data)
        if error:
            return jsonify({'error': error}), 400
        now = datetime.now()
        report = FocusReport(
            user_id=current_user.id,
            name=payload['name'],
            channels=json.dumps(payload['channels'], ensure_ascii=False),
            keywords=json.dumps(payload['keywords'], ensure_ascii=False),
            is_active=True,
            last_slot=focus_report_service.latest_slot_key(now),
            created_at=now,
            updated_at=now,
        )
        db.session.add(report)
        db.session.commit()
        used_after = FocusReport.query.filter_by(user_id=current_user.id).count()
        return jsonify({
            'ok': True,
            'report': _focus_payload(report, include_channels=True, include_runs=True),
            'used': used_after,
            'limit': None if current_user.is_admin else focus_report_service.MAX_FOCUS_REPORTS,
            'can_create': bool(
                current_user.is_admin
                or used_after < focus_report_service.MAX_FOCUS_REPORTS
            ),
        })

    @app.route('/api/focus/reports/<int:report_id>', methods=['GET'])
    @login_required
    def api_focus_report_get(report_id):
        report, error = _focus_get(report_id)
        if error:
            return error
        return jsonify({
            'report': _focus_payload(report, include_channels=True, include_runs=True),
        })

    @app.route('/api/focus/reports/<int:report_id>', methods=['PATCH'])
    @login_required
    def api_focus_report_update(report_id):
        report, error = _focus_get(report_id)
        if error:
            return error
        data = request.get_json(silent=True) or {}
        payload, error = _focus_validate(data, report=report)
        if error:
            return jsonify({'error': error}), 400
        report.name = payload['name']
        report.channels = json.dumps(payload['channels'], ensure_ascii=False)
        report.keywords = json.dumps(payload['keywords'], ensure_ascii=False)
        if 'is_active' in data:
            report.is_active = bool(data['is_active'])
        report.updated_at = datetime.now()
        db.session.commit()
        return jsonify({
            'ok': True,
            'report': _focus_payload(report, include_channels=True, include_runs=True),
        })

    @app.route('/api/focus/reports/<int:report_id>', methods=['DELETE'])
    @login_required
    def api_focus_report_delete(report_id):
        report, error = _focus_get(report_id)
        if error:
            return error
        db.session.delete(report)
        db.session.commit()
        return jsonify({'ok': True})

    @app.route('/api/focus/reports/<int:report_id>/run', methods=['POST'])
    @login_required
    def api_focus_report_run(report_id):
        report, error = _focus_get(report_id)
        if error:
            return error
        if report.last_status == 'running':
            return jsonify({'error': 'Эта сводка уже собирается'}), 409
        slot = f'manual-{datetime.now():%Y%m%d%H%M%S}'
        report.last_status = 'running'
        report.last_error = None
        report.updated_at = datetime.now()
        db.session.commit()
        try:
            task = task_manager.create_task(
                name=f'Фокус: {report.name}',
                target_func=lambda task, report_ids, slot_key: (
                    focus_report_service.run_focus_reports(
                        report_ids, slot_key, task.update,
                    )
                ),
                args=([report.id], slot),
                job_type='focus_reports',
                payload={'report_ids': [report.id], 'slot': slot},
                user_id=current_user.id,
            )
        except Exception as exc:
            report.last_status = 'error'
            report.last_error = str(exc)[:2000]
            db.session.commit()
            return jsonify({'error': f'Не удалось запустить сводку: {exc}'}), 500
        return jsonify({
            'ok': True,
            'task_id': task.id,
            'report': _focus_payload(report),
        })

    @app.route('/api/focus/reports/<int:report_id>/preview', methods=['GET'])
    @login_required
    def api_focus_report_preview(report_id):
        report, error = _focus_get(report_id)
        if error:
            return error
        hours = request.args.get('hours', 24, type=int)
        return jsonify(focus_report_service.preview_report(report, hours=hours))

    @app.route('/api/focus/preview', methods=['POST'])
    @login_required
    def api_focus_preview():
        data = request.get_json(silent=True) or {}
        channels, keywords, error = _focus_parse_selection(data)
        if error:
            return jsonify({'error': error}), 400
        hours = int(data.get('hours') or 24)
        return jsonify(focus_report_service.preview_draft(channels, keywords, hours=hours))

    @app.route('/api/schedule', methods=['GET'])
    @login_required
    def api_schedule_list():
        """Список автоматических расписаний из БД."""
        rows = Schedule.query.order_by(Schedule.created_at.asc()).all()
        return jsonify({"schedules": [s.to_dict() for s in rows]})

    @app.route('/api/schedule', methods=['POST'])
    @login_required
    def api_schedule_create():
        """Создать расписание автоматической сводки."""
        data = request.json or {}
        report_type = data.get('report_type', 'Экономика')
        target_time = data.get('time', '09:00')
        hours_back = data.get('hours_back', 6)

        # Валидация времени
        try:
            datetime.strptime(target_time, '%H:%M')
        except ValueError:
            return jsonify({"error": "Неверный формат времени. Используйте ЧЧ:ММ"}), 400

        sid = f"sched_{uuid.uuid4().hex[:8]}"
        saved_thresholds = AppSettings.get('ml_thresholds', DEFAULT_ML_THRESHOLDS)

        row = Schedule(
            id=sid,
            report_type=report_type,
            run_time=target_time,
            hours_back=int(hours_back),
            sources=json.dumps(data.get('sources', []), ensure_ascii=False),
            ml_threshold=saved_thresholds.get(report_type, 0.75),
            group_threshold=max(0.1, min(0.99, float(data.get('group_threshold', 0.55)))),
            rag_threshold=max(0.1, min(0.99, float(data.get('rag_threshold', 0.5)))),
            skip_grouping=bool(data.get('skip_grouping', False)),
            clean_text=bool(data.get('clean_text', False)),
            active=True,
            created_by=current_user.username,
            created_at=datetime.utcnow(),
        )
        db.session.add(row)
        db.session.commit()

        _ensure_scheduler()
        return jsonify({"ok": True, "id": sid, "schedule": row.to_dict()})

    @app.route('/api/schedule/<schedule_id>', methods=['PUT'])
    @login_required
    def api_schedule_update(schedule_id):
        """Обновить расписание (вкл/выкл, время)."""
        row = db.session.get(Schedule, schedule_id)
        if row is None:
            return jsonify({"error": "Расписание не найдено"}), 404

        data = request.json or {}
        if 'active' in data:
            row.active = bool(data['active'])
        if 'time' in data:
            try:
                datetime.strptime(data['time'], '%H:%M')
            except ValueError:
                return jsonify({"error": "Неверный формат времени"}), 400
            row.run_time = data['time']
            # После смены времени разрешаем сработать ещё раз в этот день
            row.last_fired_date = None

        db.session.commit()
        return jsonify({"ok": True, "schedule": row.to_dict()})

    @app.route('/api/schedule/<schedule_id>', methods=['DELETE'])
    @login_required
    def api_schedule_delete(schedule_id):
        """Удалить расписание."""
        row = db.session.get(Schedule, schedule_id)
        if row is not None:
            db.session.delete(row)
            db.session.commit()
        return jsonify({"ok": True})

    @app.route('/api/schedule/run_now', methods=['POST'])
    @login_required
    def api_schedule_run_now():
        """Запустить pipeline прямо сейчас (как в авто-режиме)."""
        data = request.json
        report_type = data.get('report_type', 'Экономика')
        hours_back = data.get('hours_back', 6)

        # Пороги: читаем из сохранённых настроек (Settings)
        saved_thresholds = AppSettings.get('ml_thresholds', DEFAULT_ML_THRESHOLDS)
        schedule = {
            'report_type': report_type,
            'hours_back': int(hours_back),
            'sources': data.get('sources', []),
            'ml_threshold': saved_thresholds.get(report_type, 0.75),
            'group_threshold': max(0.1, min(0.99, float(data.get('group_threshold', 0.55)))),
            'rag_threshold': max(0.1, min(0.99, float(data.get('rag_threshold', 0.5)))),
            'skip_grouping': data.get('skip_grouping', False),
            'clean_text': data.get('clean_text', False),
            'active': True,
        }

        def auto_worker(task, sched):
            task.update(5, 'Загрузка новостей…')
            from datetime import timedelta
            end_dt = datetime.now()
            start_dt = end_dt - timedelta(hours=sched['hours_back'])
            start_str = start_dt.strftime('%Y-%m-%d %H:%M:%S')
            end_str = end_dt.strftime('%Y-%m-%d %H:%M:%S')

            news = fetch_news(start_str, end_str, sched.get('sources') or None)
            if not news:
                task.update(100, 'Нет новостей за указанный период')
                return {"error": "Нет новостей", "news_count": 0}

            task.update(10, f'Загружено {len(news)} новостей. Запуск pipeline…')

            def progress_cb(stage, pct, message):
                offsets = {1: (10, 30), 2: (30, 45), 3: (45, 80), 4: (80, 95)}
                start, end = offsets.get(stage, (10, 95))
                overall = start + (pct / 100) * (end - start)
                task.update(int(overall), f'[Этап {stage}] {message}')

            result = run_report(
                news, sched['report_type'], task.user_id,
                progress_callback=progress_cb,
                ml_threshold=sched['ml_threshold'],
                group_threshold=sched['group_threshold'],
                rag_threshold=sched['rag_threshold'],
                skip_grouping=sched['skip_grouping'],
                clean_text=sched['clean_text'],
            )

            task.update(97, 'Готово')
            return result

        task = task_manager.create_task(
            name=f'Авто-сводка «{report_type}»',
            target_func=auto_worker,
            args=(schedule,),
            user_id=current_user.id,
            job_type='scheduled',
            payload={'schedule': schedule, 'user_id': current_user.id, 'schedule_id': None},
        )
        return jsonify({"ok": True, "task_id": task.id})

    # ─── API: Настройки приложения ────────────────────────────
    @app.route('/api/settings', methods=['GET'])
    @login_required
    def api_settings_get():
        """Получить все настройки."""
        from .services.classifier import _get_builtin_prompt
        ml_thresholds = AppSettings.get('ml_thresholds', DEFAULT_ML_THRESHOLDS)
        timeouts = AppSettings.get('timeouts', DEFAULT_TIMEOUTS)
        custom_prompts = AppSettings.get('custom_prompts', {})

        # Дефолтные промпты (встроенные, без учёта кастомных)
        builtin_prompts = {}
        for rt in ['Экономика', 'Обзор СМИ', 'ЧП']:
            builtin_prompts[rt] = _get_builtin_prompt(rt)

        return jsonify({
            'ml_thresholds': ml_thresholds,
            'timeouts': timeouts,
            'custom_prompts': custom_prompts,
            'default_prompts': builtin_prompts,
            'defaults': {
                'ml_thresholds': DEFAULT_ML_THRESHOLDS,
                'timeouts': DEFAULT_TIMEOUTS,
            },
        })

    @app.route('/api/settings', methods=['POST'])
    @login_required
    def api_settings_save():
        """Сохранить настройки."""
        data = request.json
        updated = []

        if 'ml_thresholds' in data:
            thresholds = data['ml_thresholds']
            # Валидация
            validated = {}
            for rt in ['Экономика', 'Обзор СМИ', 'ЧП']:
                val = float(thresholds.get(rt, DEFAULT_ML_THRESHOLDS[rt]))
                validated[rt] = max(0.05, min(0.99, val))
            AppSettings.set('ml_thresholds', validated, current_user.id)
            updated.append('ml_thresholds')

        if 'timeouts' in data:
            timeouts = data['timeouts']
            validated = {}
            for key, default in DEFAULT_TIMEOUTS.items():
                val = int(timeouts.get(key, default))
                validated[key] = max(30, min(3600, val))
            AppSettings.set('timeouts', validated, current_user.id)
            updated.append('timeouts')

        if 'custom_prompts' in data:
            prompts = data['custom_prompts']
            validated = {}
            for rt in ['Экономика', 'Обзор СМИ', 'ЧП']:
                text = (prompts.get(rt) or '').strip()
                if text:
                    validated[rt] = text
            AppSettings.set('custom_prompts', validated, current_user.id)
            updated.append('custom_prompts')

        return jsonify({'ok': True, 'updated': updated})

    @app.route('/api/settings/reset', methods=['POST'])
    @login_required
    def api_settings_reset():
        """Сбросить настройки к дефолтным."""
        data = request.json
        key = data.get('key', '')
        if key == 'ml_thresholds':
            AppSettings.set('ml_thresholds', DEFAULT_ML_THRESHOLDS, current_user.id)
        elif key == 'timeouts':
            AppSettings.set('timeouts', DEFAULT_TIMEOUTS, current_user.id)
        elif key == 'custom_prompts':
            AppSettings.set('custom_prompts', {}, current_user.id)
        elif key == 'all':
            AppSettings.set('ml_thresholds', DEFAULT_ML_THRESHOLDS, current_user.id)
            AppSettings.set('timeouts', DEFAULT_TIMEOUTS, current_user.id)
            AppSettings.set('custom_prompts', {}, current_user.id)
        else:
            return jsonify({'error': 'Неизвестный ключ'}), 400
        return jsonify({'ok': True})

    # ─── API: Документация ─────────────────────────────────────
    @app.route('/api/help')
    @login_required
    def api_help():
        """Отдаёт документацию в HTML. ?doc=user|тech"""
        docs_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'docs')
        doc_type = request.args.get('doc', 'user')
        files = {
            'user': 'user-guide.md',
            'tech': 'technical.md',
        }
        filename = files.get(doc_type)
        if not filename:
            return jsonify({"error": "Неизвестный тип документа"}), 400
        try:
            with open(os.path.join(docs_dir, filename), 'r', encoding='utf-8') as f:
                md_text = f.read()
            import markdown
            html = markdown.markdown(md_text, extensions=['tables', 'fenced_code', 'toc'])
            return jsonify({"html": html})
        except FileNotFoundError:
            return jsonify({"error": "Файл документации не найден"}), 404
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # Планировщик расписаний стартует вместе с приложением:
    # расписания лежат в БД, поэтому пропущенный запуск догоняется в grace-окне.
    _ensure_scheduler()

    @app.context_processor
    def _inject_assets():
        return {
            'css_v': _asset_version('app.css'),
            'js_v': _asset_version('app.js'),
        }

    return app


# ─── Запуск ─────────────────────────────────────────────────────
if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT', 5000))

    use_waitress = os.environ.get('USE_WAITRESS', '').lower() in ('1', 'true', 'yes')
    if use_waitress:
        from waitress import serve
        threads = int(os.environ.get('WAITRESS_THREADS', '16'))
        print(f"[GeNA] Запуск Waitress на порту {port} (threads={threads})")
        serve(app, host='0.0.0.0', port=port, threads=threads)
    else:
        print(f"[GeNA] Запуск Flask dev-сервер на порту {port}")
        app.run(host='0.0.0.0', port=port, debug=FLASK_DEBUG)
