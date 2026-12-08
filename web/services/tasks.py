"""
Фоновые задачи GeNA.

Два режима:
  * local  — потоки процесса + память (локальная разработка, тесты);
  * redis  — RQ-очередь, статусы/прогресс в Redis, SSE из Pub/Sub
             (production: web + worker).

Выбор режима: REDIS_URL в .env. Пусто → local.
"""

import json
import threading
import traceback
import uuid
from datetime import datetime
from enum import Enum
from queue import Empty, Queue

try:
    from flask import current_app
except ImportError:
    current_app = None

from ..config import (
    PRIORITY_QUEUE_NAME,
    QUEUE_NAME,
    REDIS_URL,
    RQ_JOB_TIMEOUT,
    TASK_TTL_SECONDS,
    USE_REDIS_TASKS,
)


# Эти задачи не должны стоять за многоминутными парсерами.
PRIORITY_JOB_TYPES = {
    'scheduled',
    'focus_reports',
    'delivery_email',
    'delivery_sync',
    'export',
    'pipeline',
}


class TaskStatus(str, Enum):
    PENDING = 'pending'
    RUNNING = 'running'
    COMPLETED = 'completed'
    FAILED = 'failed'
    INTERRUPTED = 'interrupted'


def _now_iso():
    return datetime.utcnow().isoformat()


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _persist_job(app, data):
    """Записать/обновить строку jobs в БД состояния."""
    if app is None:
        return
    from ..database import db, Job

    with app.app_context():
        row = db.session.get(Job, data['id'])
        created = _parse_dt(data.get('created_at'))
        finished = _parse_dt(data.get('finished_at'))
        if row is None:
            row = Job(
                id=data['id'],
                name=data.get('name', ''),
                user_id=data.get('user_id'),
                created_at=created or datetime.utcnow(),
            )
            db.session.add(row)
        row.status = data.get('status', 'pending')
        row.progress = int(data.get('progress') or 0)
        row.message = data.get('message') or ''
        result = data.get('result')
        row.result = json.dumps(result, ensure_ascii=False) if result is not None else None
        row.error = data.get('error')
        row.finished_at = finished
        row.updated_at = datetime.utcnow()
        db.session.commit()


# ─── Локальный режим ───────────────────────────────────────────

class Task:
    """Одна фоновая задача с прогрессом (in-memory)."""

    def __init__(self, task_id, name, user_id=None):
        self.id = task_id
        self.name = name
        self.user_id = user_id
        self.status = TaskStatus.PENDING
        self.progress = 0
        self.message = ''
        self.result = None
        self.error = None
        self.created_at = datetime.utcnow()
        self.finished_at = None
        self._listeners = []
        self._on_change = None
        self._persisted = None

    def update(self, progress, message=''):
        self.progress = min(progress, 100)
        self.message = message
        self._notify()
        last = self._persisted
        if last is None or abs(self.progress - last[0]) >= 5 or self.message != last[1]:
            self._persist()

    def complete(self, result=None):
        self.status = TaskStatus.COMPLETED
        self.progress = 100
        self.result = result
        self.finished_at = datetime.utcnow()
        self._notify()
        self._persist()

    def fail(self, error_message):
        self.status = TaskStatus.FAILED
        self.error = error_message
        self.finished_at = datetime.utcnow()
        self._notify()
        self._persist()

    def add_listener(self, queue):
        self._listeners.append(queue)

    def remove_listener(self, queue):
        self._listeners = [q for q in self._listeners if q is not queue]

    def _notify(self):
        data = self.to_dict()
        for q in self._listeners:
            try:
                q.put(data)
            except Exception:
                pass

    def _persist(self):
        if self._on_change:
            try:
                self._on_change(self)
                self._persisted = (self.progress, self.message)
            except Exception:
                traceback.print_exc()

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'user_id': self.user_id,
            'status': self.status.value,
            'progress': self.progress,
            'message': self.message,
            'result': self.result,
            'error': self.error,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'finished_at': self.finished_at.isoformat() if self.finished_at else None,
        }


class LocalTaskManager:
    """Менеджер задач в памяти процесса (fallback/тесты)."""

    def __init__(self):
        self._tasks = {}
        self._lock = threading.Lock()
        self._app = None

    def init_app(self, app):
        self._app = app
        try:
            from ..database import db, Job
            with app.app_context():
                stale = Job.query.filter(Job.status.in_(('pending', 'running'))).all()
                for row in stale:
                    row.status = TaskStatus.INTERRUPTED.value
                    row.error = 'Прервано рестартом приложения'
                    row.finished_at = datetime.utcnow()
                if stale:
                    db.session.commit()
                    print(f"[Jobs] Помечено прерванных задач: {len(stale)}")
        except Exception:
            traceback.print_exc()

    def _persist(self, task):
        _persist_job(self._app, task.to_dict())

    def create_task(self, name, target_func=None, args=(), kwargs=None, user_id=None,
                    job_type=None, payload=None):
        task_id = str(uuid.uuid4())[:8]
        task = Task(task_id, name, user_id)
        task._on_change = self._persist

        try:
            app = current_app._get_current_object() if current_app else None
        except RuntimeError:
            app = None

        with self._lock:
            self._tasks[task_id] = task

        try:
            self._persist(task)
        except Exception:
            traceback.print_exc()

        def wrapper():
            task.status = TaskStatus.RUNNING
            task._notify()
            try:
                if app:
                    with app.app_context():
                        result = target_func(task, *args, **(kwargs or {}))
                else:
                    result = target_func(task, *args, **(kwargs or {}))
                task.complete(result)
            except Exception as exc:
                traceback.print_exc()
                task.fail(str(exc))

        threading.Thread(target=wrapper, daemon=True).start()
        return task

    def get_task(self, task_id):
        return self._tasks.get(task_id)

    def exists(self, task_id):
        return task_id in self._tasks

    def get_job(self, task_id):
        if self._app is None:
            return None
        try:
            from ..database import Job
            with self._app.app_context():
                row = Job.query.filter_by(id=task_id).first()
                return row.to_dict() if row else None
        except Exception:
            traceback.print_exc()
            return None

    def list_jobs(self, user_id, limit=50, include_system=False):
        if self._app is None:
            return []
        try:
            from ..database import Job
            with self._app.app_context():
                query = Job.query
                if include_system:
                    query = query.filter((Job.user_id == user_id) | (Job.user_id.is_(None)))
                else:
                    query = query.filter_by(user_id=user_id)
                rows = (query
                        .order_by(Job.created_at.desc())
                        .limit(limit)
                        .all())
                return [r.to_dict() for r in rows]
        except Exception:
            traceback.print_exc()
            return []

    def stream(self, task_id):
        task = self.get_task(task_id)
        if task is None:
            return
        q = Queue()
        task.add_listener(q)
        try:
            yield task.to_dict()
            while True:
                try:
                    data = q.get(timeout=20)
                except Empty:
                    yield None
                    continue
                yield data
                if data.get('status') in ('completed', 'failed', 'interrupted'):
                    break
        finally:
            task.remove_listener(q)

    def cleanup_old(self, max_age_hours=24):
        now = datetime.utcnow()
        with self._lock:
            expired = [
                tid for tid, task in self._tasks.items()
                if task.finished_at and (now - task.finished_at).total_seconds() / 3600 > max_age_hours
            ]
            for tid in expired:
                del self._tasks[tid]


# ─── Redis-режим ───────────────────────────────────────────────

def _task_key(task_id):
    return f'gena:task:{task_id}'


def _event_channel(task_id):
    return f'gena:task:{task_id}:events'


def _decode_hash(data):
    result = {}
    for key, value in (data or {}).items():
        if isinstance(key, bytes):
            key = key.decode('utf-8')
        if isinstance(value, bytes):
            value = value.decode('utf-8')
        result[key] = value
    return result


class TaskInfo:
    """Снимок задачи (Redis или БД) с интерфейсом .id/.to_dict()."""

    def __init__(self, data):
        self._data = data

    @property
    def id(self):
        return self._data.get('id')

    @property
    def name(self):
        return self._data.get('name', '')

    def to_dict(self):
        data = dict(self._data)
        result = data.get('result')
        if isinstance(result, str):
            if result == '':
                data['result'] = None
            else:
                try:
                    data['result'] = json.loads(result)
                except (ValueError, TypeError):
                    pass
        for field in ('error', 'finished_at'):
            if data.get(field) == '':
                data[field] = None
        data['progress'] = int(data.get('progress') or 0)
        return data


class RedisTaskManager:
    """Очередь RQ + состояние/прогресс в Redis."""

    def __init__(self, url):
        import redis
        self.url = url
        self._redis = redis.Redis.from_url(url, decode_responses=True)
        self._rq_redis = redis.Redis.from_url(url)
        self._app = None

    def init_app(self, app):
        self._app = app
        self._redis.ping()

    def _enqueue(self, task_id, job_type, payload):
        from rq import Queue

        is_manual_uiml = (
            job_type == 'uiml_export'
            and (payload or {}).get('trigger') == 'manual'
        )
        use_priority = job_type in PRIORITY_JOB_TYPES or is_manual_uiml
        queue_name = PRIORITY_QUEUE_NAME if use_priority else QUEUE_NAME
        queue = Queue(
            queue_name, connection=self._rq_redis,
            default_timeout=RQ_JOB_TIMEOUT,
        )
        queue.enqueue(
            'web.worker.run_job',
            task_id,
            job_type,
            payload or {},
            job_id=task_id,
            job_timeout=RQ_JOB_TIMEOUT,
            result_ttl=TASK_TTL_SECONDS,
            failure_ttl=TASK_TTL_SECONDS,
            at_front=is_manual_uiml,
        )

    def create_task(self, name, target_func=None, args=(), kwargs=None, user_id=None,
                    job_type=None, payload=None):
        if not job_type:
            raise ValueError('В Redis-режиме create_task требует job_type и payload')
        task_id = str(uuid.uuid4())[:8]
        data = {
            'id': task_id,
            'name': name,
            'user_id': user_id,
            'status': TaskStatus.PENDING.value,
            'progress': 0,
            'message': 'В очереди',
            'result': None,
            'error': None,
            'created_at': _now_iso(),
            'finished_at': None,
            'job_type': job_type,
        }
        key = _task_key(task_id)
        self._redis.hset(key, mapping={k: ('' if v is None else v) for k, v in data.items()})
        self._redis.expire(key, TASK_TTL_SECONDS)
        _persist_job(self._app, data)
        try:
            self._enqueue(task_id, job_type, payload)
        except Exception as exc:
            data['status'] = TaskStatus.FAILED.value
            data['error'] = f'Не удалось поставить задачу в очередь: {exc}'
            data['finished_at'] = _now_iso()
            self._redis.hset(key, mapping={k: ('' if v is None else v) for k, v in data.items()})
            _persist_job(self._app, data)
            raise
        return TaskInfo(data)

    def get_task(self, task_id):
        data = _decode_hash(self._redis.hgetall(_task_key(task_id)))
        if not data:
            return None
        data['progress'] = int(data.get('progress') or 0)
        return TaskInfo(data)

    def exists(self, task_id):
        return bool(self._redis.exists(_task_key(task_id)))

    def get_job(self, task_id):
        if self._app is None:
            return None
        try:
            from ..database import Job
            with self._app.app_context():
                row = Job.query.filter_by(id=task_id).first()
                return row.to_dict() if row else None
        except Exception:
            traceback.print_exc()
            return None

    def list_jobs(self, user_id, limit=50, include_system=False):
        if self._app is None:
            return []
        try:
            from ..database import Job
            with self._app.app_context():
                query = Job.query
                if include_system:
                    query = query.filter((Job.user_id == user_id) | (Job.user_id.is_(None)))
                else:
                    query = query.filter_by(user_id=user_id)
                rows = (query
                        .order_by(Job.created_at.desc())
                        .limit(limit)
                        .all())
                return [r.to_dict() for r in rows]
        except Exception:
            traceback.print_exc()
            return []

    def stream(self, task_id):
        pubsub = self._redis.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(_event_channel(task_id))
        try:
            snapshot = self.get_task(task_id)
            if snapshot is None:
                return
            yield snapshot.to_dict()
            if snapshot.to_dict().get('status') in ('completed', 'failed', 'interrupted'):
                return
            while True:
                message = pubsub.get_message(timeout=20)
                if message is None:
                    yield None
                    continue
                try:
                    data = json.loads(message['data'])
                except (ValueError, TypeError, KeyError):
                    continue
                yield data
                if data.get('status') in ('completed', 'failed', 'interrupted'):
                    break
        finally:
            try:
                pubsub.close()
            except Exception:
                pass

    def cleanup_old(self, max_age_hours=24):
        # TTL в Redis + история в БД; отдельная очистка не нужна.
        return None


class RedisTaskReporter:
    """Прогресс из worker: Redis + запись в jobs."""

    def __init__(self, task_id, app=None):
        import redis
        self.task_id = task_id
        self.app = app
        self._redis = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        self._data = _decode_hash(self._redis.hgetall(_task_key(task_id)))
        if not self._data:
            self._data = {
                'id': task_id,
                'name': 'Задача',
                'user_id': None,
                'status': TaskStatus.PENDING.value,
                'progress': 0,
                'message': '',
                'result': None,
                'error': None,
                'created_at': _now_iso(),
                'finished_at': None,
            }
        self._last_persist = (-1, None)

    def _write(self, persist=False):
        key = _task_key(self.task_id)
        payload = {}
        for field, value in self._data.items():
            if field == 'result':
                payload[field] = json.dumps(value, ensure_ascii=False) if value is not None else ''
            else:
                payload[field] = '' if value is None else value
        self._redis.hset(key, mapping=payload)
        self._redis.expire(key, TASK_TTL_SECONDS)
        self._redis.publish(
            _event_channel(self.task_id),
            json.dumps(self.to_dict(), ensure_ascii=False),
        )
        if persist:
            _persist_job(self.app, self._data)
            self._last_persist = (self._data['progress'], self._data['message'])

    def to_dict(self):
        data = dict(self._data)
        for field in ('result', 'error', 'finished_at'):
            if data.get(field) == '':
                data[field] = None
        data['progress'] = int(data.get('progress') or 0)
        return data

    def start(self, message='Задача запущена'):
        self._data['status'] = TaskStatus.RUNNING.value
        self._data['progress'] = 0
        self._data['message'] = message
        self._write(persist=True)

    def update(self, progress, message=''):
        self._data['progress'] = min(int(progress), 100)
        self._data['message'] = message
        last_progress, last_message = self._last_persist
        persist = abs(self._data['progress'] - last_progress) >= 5 or message != last_message
        self._write(persist=persist)

    def complete(self, result=None):
        self._data['status'] = TaskStatus.COMPLETED.value
        self._data['progress'] = 100
        self._data['result'] = result
        self._data['finished_at'] = _now_iso()
        self._write(persist=True)

    def fail(self, error):
        self._data['status'] = TaskStatus.FAILED.value
        self._data['error'] = str(error)
        self._data['finished_at'] = _now_iso()
        self._write(persist=True)


task_manager = RedisTaskManager(REDIS_URL) if USE_REDIS_TASKS else LocalTaskManager()
