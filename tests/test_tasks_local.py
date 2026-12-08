import time

from web.services.tasks import LocalTaskManager


def test_local_task_manager_completes():
    manager = LocalTaskManager()

    def work(task):
        task.update(50, 'Половина')
        return {'ok': True}

    task = manager.create_task('Локальная задача', work)
    for _ in range(200):
        if task.status.value in ('completed', 'failed'):
            break
        time.sleep(0.01)

    assert task.status.value == 'completed'
    assert task.progress == 100
    assert task.result == {'ok': True}
    assert task_manager_exists(manager, task.id)
    assert manager.stream  # интерфейс SSE присутствует


def task_manager_exists(manager, task_id):
    return manager.exists(task_id)
