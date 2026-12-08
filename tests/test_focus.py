import json
import uuid
from datetime import datetime, timezone

from docx import Document

from web.database import db, User, TgChannel, TgPost, FocusReport, FocusRun, ReportArchive
from web.services import focus_report_service


def test_focus_keyword_boundaries_do_not_match_word_prefix():
    assert focus_report_service._keyword_regex('управление п').search(
        'управление права'
    ) is None
    assert focus_report_service._keyword_regex('управление п').search(
        'управление п'
    ) is not None


def test_focus_keyword_stem_and_explicit_prefix():
    # Основа от 4 символов работает как префикс: санкц -> санкции.
    assert focus_report_service._keyword_regex('санкц').search('санкции') is not None
    # Явный * включает префикс даже для короткого последнего слова.
    assert focus_report_service._keyword_regex('управление п*').search(
        'управление права'
    ) is not None


def test_focus_toc_summary_prefers_title_and_strips_emoji():
    post = {
        'title': '🔁🖼 Раскрываем карты часть 2.',
        'text': 'Текст публикации с подробностями.',
    }
    assert focus_report_service._toc_summary(post) == 'Раскрываем карты часть 2'


def test_focus_toc_summary_ignores_truncated_title():
    post = {
        'title': (
            'Прокуратура оставила без ответа жалобу родителей, '
            'чьих сыновей-срочников заст'
        ),
        'text': (
            'Прокуратура оставила без ответа жалобу родителей, чьих сыновей '
            'заставили подписать контракты. Второе предложение.'
        ),
    }
    assert focus_report_service._toc_summary(post) == (
        'Прокуратура оставила без ответа жалобу родителей, чьих сыновей '
        'заставили подписать контракты'
    )


def test_focus_toc_summary_falls_back_to_first_sentence():
    post = {
        'title': '',
        'text': (
            'Первое предложение достаточно длинное для содержания. '
            'Второе предложение тоже есть.'
        ),
    }
    assert focus_report_service._toc_summary(post) == (
        'Первое предложение достаточно длинное для содержания'
    )


def test_focus_docx_contains_toc_with_channel_and_summary():
    class ReportStub:
        name = 'Тестовая фокус-сводка'

    posts = [{
        'id': 1,
        'channel_username': 'testchan',
        'channel_name': 'Тестовый канал',
        'title': '🔁 Заголовок публикации',
        'text': 'Первое предложение текста для содержания. Второе предложение.',
        'posted_at_display': '03.12.2026 09:00',
        'url': 'https://t.me/testchan/1',
    }]
    doc = focus_report_service.build_focus_docx(
        ReportStub(), posts, ['заголовок'],
        datetime(2026, 12, 2, 18, 0),
        datetime(2026, 12, 3, 9, 0),
    )
    text = '\n'.join(paragraph.text for paragraph in doc.paragraphs)
    assert 'СОДЕРЖАНИЕ' in text
    assert 'Тестовый канал' in text
    assert '@testchan' in text
    assert 'Заголовок публикации' in text


def test_focus_schedule_helpers():
    assert focus_report_service.due_slot(datetime(2026, 12, 2, 9, 0, 30), 2) == '2026-12-02 09:00'
    assert focus_report_service.due_slot(datetime(2026, 12, 2, 11, 30), 2) is None
    assert focus_report_service.due_slot(datetime(2026, 12, 2, 14, 10), 2) == '2026-12-02 14:00'
    start, _ = focus_report_service.slot_window('2026-12-02 09:00')
    assert start == datetime(2026, 12, 1, 18, 0)


def test_focus_claim_due_is_idempotent(app):
    suffix = uuid.uuid4().hex[:8]
    with app.app_context():
        user = User.query.first()
        report = FocusReport(
            user_id=user.id,
            name=f'Фокус-слот {suffix}',
            channels=json.dumps(['testchan']),
            keywords=json.dumps(['тест']),
            is_active=True,
            last_slot='2026-12-02 09:00',
            created_at=datetime(2026, 12, 2, 8, 0),
            updated_at=datetime(2026, 12, 2, 8, 0),
        )
        db.session.add(report)
        db.session.commit()
        report_id = report.id

        claimed = focus_report_service.claim_due('2026-12-02 14:00')
        assert report_id in claimed
        assert focus_report_service.claim_due('2026-12-02 14:00') == []

        db.session.delete(db.session.get(FocusReport, report_id))
        db.session.commit()


def test_focus_create_preview_and_run(auth_client, app, monkeypatch, tmp_path):
    suffix = uuid.uuid4().hex[:8]
    username = f'focustest{suffix}'
    keyword = f'тестфокус{suffix}'

    with app.app_context():
        channel = TgChannel(
            username=username,
            name='Фокус-тест',
            category='news',
            subscribers=10,
            search_text=f'фокус-тест {username}',
        )
        db.session.add(channel)
        db.session.commit()
        db.session.add(TgPost(
            channel_id=channel.id,
            channel_username=username,
            tg_message_id=1,
            url=f'https://t.me/{username}/1',
            title='Тестовая публикация',
            text=f'В тексте встречается {keyword} и другие слова.',
            posted_at=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S+00'),
            views=1,
        ))
        db.session.commit()

    response = auth_client.post('/api/focus/reports', json={
        'name': f'Фокус-тест {suffix}',
        'channels': [username],
        'keywords': [keyword],
    })
    assert response.status_code == 200, response.get_data(as_text=True)
    report_id = response.get_json()['report']['id']

    response = auth_client.get(f'/api/focus/reports/{report_id}/preview?hours=24')
    assert response.status_code == 200
    assert response.get_json()['total'] == 1

    def fake_save(doc, *args, **kwargs):
        path = tmp_path / 'focus.docx'
        doc.save(path)
        return str(path)

    monkeypatch.setattr(focus_report_service, 'save_to_network_share', fake_save)
    monkeypatch.setattr(
        focus_report_service, 'refresh_focus_channels',
        lambda channels, progress_callback=None: [],
    )

    with app.app_context():
        result = focus_report_service.run_focus_reports([report_id], 'manual-test')
        assert result['total_posts'] == 1
        report = db.session.get(FocusReport, report_id)
        assert report.last_status == 'success'
        assert FocusRun.query.filter_by(focus_report_id=report_id).count() == 1
        assert ReportArchive.query.filter_by(report_type=f'Фокус · {report.name}').count() == 1

    doc = Document(str(tmp_path / 'focus.docx'))
    highlighted = []
    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if run._element.find(
                './/{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd'
            ) is not None:
                highlighted.append(run.text)
    assert any(keyword.lower() in text.lower() for text in highlighted)
