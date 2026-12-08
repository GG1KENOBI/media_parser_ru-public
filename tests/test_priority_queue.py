from web.services import tasks


def test_reports_go_to_priority_queue(monkeypatch):
    manager = tasks.RedisTaskManager('redis://localhost:6379/0')
    manager._rq_redis = object()

    calls = []

    class FakeQueue:
        def __init__(self, name, **kwargs):
            self.name = name

        def enqueue(self, *args, **kwargs):
            calls.append((self.name, kwargs.get('at_front')))

    monkeypatch.setattr('rq.Queue', FakeQueue)

    manager._enqueue('report', 'scheduled', {})
    manager._enqueue('parsers', 'parse_news', {'source_ids': [1]})
    manager._enqueue('uiml', 'uiml_export', {'trigger': 'manual'})
    manager._enqueue('uiml-auto', 'uiml_export', {'trigger': 'auto'})

    assert calls == [
        (tasks.PRIORITY_QUEUE_NAME, False),
        (tasks.QUEUE_NAME, False),
        (tasks.PRIORITY_QUEUE_NAME, True),
        (tasks.QUEUE_NAME, False),
    ]
