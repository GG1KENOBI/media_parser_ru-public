import fakeredis
import pytest

from web.services import tasks


def test_redis_task_store(monkeypatch):
    fake = fakeredis.FakeRedis(decode_responses=True)
    fake_bytes = fakeredis.FakeRedis()

    manager = tasks.RedisTaskManager('redis://localhost:6379/0')
    manager._redis = fake
    manager._rq_redis = fake_bytes

    enqueued = {}

    def fake_enqueue(task_id, job_type, payload):
        enqueued['task_id'] = task_id
        enqueued['job_type'] = job_type
        enqueued['payload'] = payload

    monkeypatch.setattr(manager, '_enqueue', fake_enqueue)

    info = manager.create_task(
        'Тестовая задача',
        job_type='pipeline',
        payload={'report_type': 'Экономика'},
        user_id=1,
    )
    assert info.id
    assert enqueued['task_id'] == info.id
    assert enqueued['job_type'] == 'pipeline'
    assert manager.exists(info.id)
    assert manager.get_task(info.id).to_dict()['status'] == 'pending'

    monkeypatch.setattr(tasks, 'REDIS_URL', 'redis://fake')
    monkeypatch.setattr('redis.Redis.from_url', lambda *args, **kwargs: fake)

    reporter = tasks.RedisTaskReporter(info.id)
    reporter.start('Запущено')
    reporter.update(50, 'Половина')
    reporter.complete({'ok': True})

    data = manager.get_task(info.id).to_dict()
    assert data['status'] == 'completed'
    assert data['progress'] == 100
    assert data['result'] == {'ok': True}
    assert data['error'] is None


def test_rq_worker_executes_job(monkeypatch):
    from rq import Queue, SimpleWorker

    import web.services.tasks as task_module
    import web.worker as worker_module
    import redis

    queue_redis = fakeredis.FakeRedis()
    state_redis = fakeredis.FakeRedis(decode_responses=True)

    monkeypatch.setattr(task_module, 'REDIS_URL', 'redis://fake')
    monkeypatch.setattr(redis.Redis, 'from_url', lambda *args, **kwargs: state_redis)
    monkeypatch.setitem(
        worker_module.HANDLERS,
        'noop',
        lambda reporter, payload: {'ok': True, 'payload': payload},
    )

    queue = Queue('gena-test', connection=queue_redis)
    queue.enqueue(
        'web.worker.run_job',
        'testtask',
        'noop',
        {'x': 1},
        job_id='testtask',
    )

    SimpleWorker([queue], connection=queue_redis).work(burst=True)

    data = state_redis.hgetall('gena:task:testtask')
    assert data['status'] == 'completed'
    assert data['progress'] == '100'
    assert '"ok": true' in data['result']

