import json
import os
import sys
from datetime import datetime

sys.path.insert(0, r'C:\GeNA2')
os.chdir(r'C:\GeNA2')

from redis import Redis
from rq import Queue
from rq.job import Job as RQJob

from web.config import PRIORITY_QUEUE_NAME, REDIS_URL
from web.database import Job, Schedule, db
from web.services.tasks import RedisTaskManager
from web.worker import get_worker_app

OLD_JOB = 'a5b41ef3'
SCHEDULE_ID = 'sched_189b0a26'

app = get_worker_app()
manager = RedisTaskManager(REDIS_URL)
manager.init_app(app)

with app.app_context():
    old = db.session.get(Job, OLD_JOB)
    if old is not None:
        old.status = 'failed'
        old.error = 'Задача осиротела: worker был перезапущен во время выполнения'
        old.finished_at = datetime.utcnow()
    schedule = db.session.get(Schedule, SCHEDULE_ID)
    schedule.last_status = 'error'
    schedule.last_error = 'Прервано: worker перезапущен во время RAG'
    db.session.commit()

    payload = {
        'schedule': schedule.to_dict(),
        'schedule_id': schedule.id,
        'user_id': schedule.created_by,
    }
    schedule.last_fired_at = datetime.now()
    schedule.last_status = 'running'
    schedule.last_error = None
    db.session.commit()

    info = manager.create_task(
        name='Обзор СМИ — повтор 13:00',
        job_type='scheduled',
        payload=payload,
        user_id=None,
    )
    print(json.dumps({'new_task': info.id, 'schedule': schedule.id}, ensure_ascii=True))

# Убираем старую осиротевшую запись из started registry, чтобы worker её не ждал.
try:
    conn = Redis.from_url(REDIS_URL)
    queue = Queue(PRIORITY_QUEUE_NAME, connection=conn)
    queue.started_job_registry.remove(RQJob.fetch(OLD_JOB, connection=conn))
    print('old_started_registry_removed')
except Exception as exc:
    print('old_registry_cleanup_skipped:', type(exc).__name__, str(exc)[:200])
