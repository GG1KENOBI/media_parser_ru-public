import io
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from web.database import UimlExportBatch, UimlExportItem, db
from web.services import uiml_export_service
from web.services.text_normalize import normalize_caption, normalize_news_text


BAD_TITLE = (
    '–ú–∏—Ä–æ—à–Ω–∏–∫: –†–§ –ø–µ—Ä–µ–¥–∞—Å—Ç –≤ '
    '–º–µ–∂–¥—É–Ω–∞—Ä–æ–¥–Ω—ã–µ –æ—Ä–≥–∞–Ω–∏–∑–∞—Ü–∏–∏ '
    '–¥–∞–Ω–Ω—ã–µ –æ–± —É–¥–∞—Ä–µ –í–°–£ –ø–æ –∞–≤—Ç–æ–±—É—Å—É'
)
GOOD_TITLE = (
    'Мирошник: РФ передаст в международные организации '
    'данные об ударе ВСУ по автобусу'
)

MIXED_BAD_TITLE = (
    '¬´–í–∏–∑–∞–≤–∏ —Å –º–∏—Ä–æ–º¬ª. –ê–ª–µ–∫—Å–µ–π '
    '–ú—É—Ö–∏–Ω. ¬´–ò–¥–µ–∞–ª—å–Ω—ã–π —à—Ç–æ—Ä–º¬ª –≤ '
    '–ï–≤—Ä–æ–ø–µ – —á–µ–º —ç—Ç–æ —á—Ä–µ–≤–∞—Ç–æ –¥–ª—è '
    '–†–æ—Å—Å–∏–∏?'
)
MIXED_GOOD_TITLE = (
    '«Визави с миром». Алексей Мухин. «Идеальный шторм» '
    'в Европе – чем это чревато для России?'
)


def test_normalize_caption_fixes_macroman_mojibake():
    assert normalize_caption(BAD_TITLE) == GOOD_TITLE


def test_normalize_caption_fixes_mixed_macroman_and_dash():
    assert normalize_caption(MIXED_BAD_TITLE) == MIXED_GOOD_TITLE


def test_normalize_news_text_keeps_normal_text():
    text = 'Первая строка.\r\nВторая строка.'
    assert normalize_news_text(text) == 'Первая строка.\nВторая строка.'


def test_build_uiml_document_structure():
    now = datetime(2026, 12, 2, 17, 38).astimezone()
    payload = uiml_export_service.build_uiml_document(
        text_id=5324824,
        title=GOOD_TITLE,
        text='Первая строка.\nВторая строка.',
        source_name='Международная жизнь',
        pdate=now,
        loaddate=now + timedelta(minutes=1),
    )

    assert payload.startswith(b'\xff\xfe')
    xml = payload.decode('utf-16')
    assert 'encoding="utf-16"' in xml
    assert '<Source Value="Международная жизнь" />' in xml
    assert '<SourceExternalName Value="Международная жизнь" />' in xml
    assert '<Identifier Value="urn:gena:5324824" />' in xml
    assert '<Classifiers />' in xml
    assert '<MetaData' not in xml
    assert 'Реальный источник' in xml
    assert 'ID новости GeNA' in xml
    assert 'Первая строка.&#13;&#10;Вторая строка.' in xml


def test_cycle_due_respects_parser_activity_and_pending(app, monkeypatch):
    from datetime import timedelta

    now = datetime.now().astimezone()
    with app.app_context():
        db.create_all()
        UimlExportBatch.query.delete()
        db.session.commit()

        monkeypatch.setattr(uiml_export_service, 'UIML_AUTO', True)
        monkeypatch.setattr(uiml_export_service, '_running_batch', lambda: None)
        monkeypatch.setattr(uiml_export_service, 'pending_count', lambda: 3)
        monkeypatch.setattr(uiml_export_service, 'parser_active', lambda: 0)
        monkeypatch.setattr(
            uiml_export_service, 'last_parser_activity',
            lambda: now - timedelta(minutes=30),
        )
        assert uiml_export_service.cycle_due(now) is True

        monkeypatch.setattr(uiml_export_service, 'parser_active', lambda: 1)
        assert uiml_export_service.cycle_due(now) is False

        monkeypatch.setattr(uiml_export_service, 'parser_active', lambda: 0)
        monkeypatch.setattr(uiml_export_service, 'last_parser_activity', lambda: now)
        assert uiml_export_service.cycle_due(now) is False

        monkeypatch.setattr(
            uiml_export_service, 'last_parser_activity',
            lambda: now - timedelta(minutes=30),
        )
        monkeypatch.setattr(uiml_export_service, 'pending_count', lambda: 0)
        assert uiml_export_service.cycle_due(now) is False


def _fake_news():
    now = datetime.now().astimezone()
    return [
        {
            'ID': 900001,
            'caption': BAD_TITLE,
            'Text': 'Текст первой новости.',
            'PDate': now - timedelta(hours=1),
            'LoadDate': now - timedelta(minutes=30),
            'sourceid': 78,
        },
        {
            'ID': 900002,
            'caption': 'Вторая новость',
            'Text': 'Текст второй новости.',
            'PDate': now - timedelta(hours=2),
            'LoadDate': now - timedelta(minutes=20),
            'sourceid': 77,
        },
    ]


def test_export_batch_creates_zip_and_deduplicates(app, tmp_path, monkeypatch):
    with app.app_context():
        db.create_all()
        UimlExportItem.query.delete()
        UimlExportBatch.query.delete()
        db.session.commit()

        staging = tmp_path / 'staging'
        spider = tmp_path / 'spider'
        spider.mkdir()
        monkeypatch.setattr(uiml_export_service, 'UIML_EXPORT_DIR', str(staging))
        monkeypatch.setattr(uiml_export_service, 'SPIDER_SHARE', str(spider))
        monkeypatch.setattr(uiml_export_service, 'UIML_EXPORT_MAX_NEWS', 100)
        monkeypatch.setattr(uiml_export_service, 'UIML_EXPORT_KEEP_DAYS', 0)
        monkeypatch.setattr(uiml_export_service, '_fetch_news', lambda *a, **k: _fake_news())

        result = uiml_export_service.export_batch(trigger='manual')
        assert result['status'] == 'success'
        batch = UimlExportBatch.query.one()
        assert batch.news_count == 2
        assert batch.zip_name.endswith('.zip')
        assert batch.zip_size > 0
        assert Path(batch.remote_path).is_file()
        assert UimlExportItem.query.count() == 2

        with zipfile.ZipFile(batch.remote_path) as archive:
            names = archive.namelist()
        assert len(names) == 2
        assert all(name.startswith('defiled/gena/') for name in names)
        assert all(name.endswith('.uiml') for name in names)

        # Повторный запуск не должен выгружать те же новости.
        second = uiml_export_service.export_batch(trigger='manual')
        assert second['status'] == 'empty'
        assert UimlExportItem.query.count() == 2

        UimlExportItem.query.delete()
        UimlExportBatch.query.delete()
        db.session.commit()
