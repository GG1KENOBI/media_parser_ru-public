import os
import sys

sys.path.insert(0, r'C:\GeNA2')
os.chdir(r'C:\GeNA2')

from redis import Redis

from web.config import REDIS_URL
from web.database import Job, db
from web.worker import get_worker_app

NAMES = {
    'dd6b9df2': 'Авто-сводка «Обзор СМИ» (повтор 13:00)',
    'f935134a': 'Тест приоритетной очереди',
}

app = get_worker_app()
with app.app_context():
    for task_id, name in NAMES.items():
        job = db.session.get(Job, task_id)
        if job is not None:
            job.name = name
    db.session.commit()

redis = Redis.from_url(REDIS_URL, decode_responses=True)
for task_id, name in NAMES.items():
    key = f'gena:task:{task_id}'
    if redis.exists(key):
        redis.hset(key, 'name', name)

print('names fixed')
