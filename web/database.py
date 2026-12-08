"""
Модели БД (SQLAlchemy) — пользователи и архив отчётов.
Используется локальная SQLite база (не PostgreSQL для новостей).
"""

from datetime import datetime, timezone
import json
import os
import secrets

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


def _local(dt, fmt='%d.%m.%Y %H:%M'):
    """Naive UTC из БД -> локальное время для отображения."""
    if not dt:
        return ''
    try:
        return dt.replace(tzinfo=timezone.utc).astimezone().strftime(fmt)
    except Exception:
        return dt.strftime(fmt)


class User(UserMixin, db.Model):
    """Пользователь системы."""
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    full_name = db.Column(db.String(200), nullable=False, default='')
    role = db.Column(db.String(20), nullable=False, default='user')  # 'admin' | 'user'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active_flag = db.Column(db.Boolean, default=True)

    # Связь с отчётами
    reports = db.relationship('ReportArchive', backref='author', lazy='dynamic')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_active(self):
        return self.is_active_flag

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'full_name': self.full_name,
            'role': self.role,
            'is_active': bool(self.is_active_flag),
            'created_at': _local(self.created_at),
        }


class ReportArchive(db.Model):
    """Запись в архиве: кто, когда и какой отчёт сгенерировал."""
    __tablename__ = 'report_archive'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    report_type = db.Column(db.String(200), nullable=False)
    file_name = db.Column(db.String(500), nullable=False)
    save_path = db.Column(db.String(1000), nullable=True)
    news_count = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='success')  # 'success' | 'error' | 'in_progress'
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            'id': self.id,
            'user': self.author.full_name or self.author.username if self.author else '?',
            'user_id': self.user_id,
            'report_type': self.report_type,
            'file_name': self.file_name,
            'save_path': self.save_path,
            'news_count': self.news_count,
            'status': self.status,
            'error_message': self.error_message,
            'created_at': _local(self.created_at),
        }


class FewShotExample(db.Model):
    """
    База знаний: примеры решений аналитика для LLM few-shot промптов.
    Собираются итеративно из интерфейса при работе с классификацией.
    """
    __tablename__ = 'fewshot_examples'

    id = db.Column(db.Integer, primary_key=True)
    report_type = db.Column(db.String(100), nullable=False, index=True)  # 'Экономика' | 'Обзор СМИ' | 'ЧП'
    decision = db.Column(db.String(10), nullable=False)                  # 'ДА' | 'НЕТ'
    caption = db.Column(db.Text, nullable=False)
    text_preview = db.Column(db.Text, nullable=True)                     # до 800 символов текста
    reasoning = db.Column(db.Text, nullable=True)                        # почему важно/неважно
    source_name = db.Column(db.String(200), nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    is_active = db.Column(db.Boolean, default=True, index=True)          # можно деактивировать без удаления

    user = db.relationship('User', backref=db.backref('fewshot_examples', lazy='dynamic'))

    def to_dict(self):
        return {
            'id': self.id,
            'report_type': self.report_type,
            'decision': self.decision,
            'caption': self.caption,
            'text_preview': self.text_preview,
            'reasoning': self.reasoning,
            'source_name': self.source_name,
            'user': self.user.full_name or self.user.username if self.user else '?',
            'created_at': self.created_at.strftime('%d.%m.%Y %H:%M') if self.created_at else '',
            'is_active': self.is_active,
        }


class AppSettings(db.Model):
    """
    Глобальные настройки приложения: пороги, промпты, таймауты.
    Хранит key → JSON value.
    """
    __tablename__ = 'app_settings'

    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text, nullable=False, default='{}')
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    user = db.relationship('User', foreign_keys=[updated_by])

    @staticmethod
    def get(key, default=None):
        import json
        row = AppSettings.query.get(key)
        if row is None:
            return default
        try:
            return json.loads(row.value)
        except (json.JSONDecodeError, TypeError):
            return default

    @staticmethod
    def set(key, value, user_id=None):
        import json
        row = AppSettings.query.get(key)
        if row is None:
            row = AppSettings(key=key)
            db.session.add(row)
        row.value = json.dumps(value, ensure_ascii=False)
        row.updated_at = datetime.utcnow()
        row.updated_by = user_id
        db.session.commit()


class ReportNewsIndex(db.Model):
    """
    Индекс новостей из прошлых отчётов для RAG.
    Заполняется сканированием DOCX-файлов со сводками.
    """
    __tablename__ = 'report_news_index'

    id = db.Column(db.Integer, primary_key=True)
    headline = db.Column(db.Text, nullable=False)
    rubric = db.Column(db.String(300), nullable=True)
    report_type = db.Column(db.String(100), nullable=True)          # Экономика / Обзор СМИ / ЧП
    report_date = db.Column(db.String(20), nullable=True)            # dd.mm.yyyy
    source_name = db.Column(db.String(200), nullable=True)
    file_path = db.Column(db.String(1000), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Поле для полнотекстового поиска (нормализованный заголовок в нижнем регистре)
    headline_lower = db.Column(db.Text, nullable=True, index=True)

    # Векторное представление (JSON-массив float, Ollama embeddings)
    embedding = db.Column(db.Text, nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'headline': self.headline,
            'rubric': self.rubric,
            'report_type': self.report_type,
            'report_date': self.report_date,
            'source_name': self.source_name,
        }


class Schedule(db.Model):
    """
    Автоматическая сводка по расписанию.
    Хранится в SQLite, поэтому расписание переживает рестарт приложения.
    """
    __tablename__ = 'schedules'

    id = db.Column(db.String(40), primary_key=True)
    report_type = db.Column(db.String(100), nullable=False)
    run_time = db.Column(db.String(5), nullable=False)          # 'HH:MM'
    hours_back = db.Column(db.Integer, default=6)
    sources = db.Column(db.Text, default='[]')                  # JSON-массив sourceid
    ml_threshold = db.Column(db.Float, default=0.75)
    group_threshold = db.Column(db.Float, default=0.55)
    rag_threshold = db.Column(db.Float, default=0.5)
    skip_grouping = db.Column(db.Boolean, default=False)
    clean_text = db.Column(db.Boolean, default=False)
    active = db.Column(db.Boolean, default=True, index=True)
    created_by = db.Column(db.String(80), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    # Состояние последнего запуска
    last_fired_date = db.Column(db.String(10), nullable=True)   # 'YYYY-MM-DD'
    last_fired_at = db.Column(db.DateTime, nullable=True)
    last_status = db.Column(db.String(20), nullable=True)       # running | success | error | empty
    last_error = db.Column(db.Text, nullable=True)

    def sources_list(self):
        try:
            value = json.loads(self.sources or '[]')
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    def to_dict(self):
        return {
            'id': self.id,
            'report_type': self.report_type,
            'time': self.run_time,
            'hours_back': self.hours_back or 0,
            'sources': self.sources_list(),
            'ml_threshold': self.ml_threshold,
            'group_threshold': self.group_threshold,
            'rag_threshold': self.rag_threshold,
            'skip_grouping': bool(self.skip_grouping),
            'clean_text': bool(self.clean_text),
            'active': bool(self.active),
            'created_by': self.created_by or '',
            'created_at': _local(self.created_at),
            'last_fired_at': _local(self.last_fired_at),
            'last_status': self.last_status or '',
            'last_error': self.last_error or '',
        }


class Job(db.Model):
    """
    Запись о фоновой задаче (pipeline, отчёт, RAG-индексация).
    Статус и результат переживают рестарт процесса; прерванные помечаются.
    """
    __tablename__ = 'jobs'

    id = db.Column(db.String(40), primary_key=True)
    name = db.Column(db.String(200), nullable=False, default='')
    user_id = db.Column(db.Integer, nullable=True, index=True)
    status = db.Column(db.String(20), nullable=False, default='pending', index=True)
    progress = db.Column(db.Integer, default=0)
    message = db.Column(db.Text, default='')
    result = db.Column(db.Text, nullable=True)   # JSON
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    finished_at = db.Column(db.DateTime, nullable=True)

    def result_value(self):
        try:
            return json.loads(self.result) if self.result else None
        except (ValueError, TypeError):
            return None

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'user_id': self.user_id,
            'status': self.status,
            'progress': self.progress or 0,
            'message': self.message or '',
            'result': self.result_value(),
            'error': self.error,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'finished_at': self.finished_at.isoformat() if self.finished_at else None,
        }


class ParserSchedule(db.Model):
    """Один временной слот запуска источника."""
    __tablename__ = 'parser_schedules'

    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(
        db.Integer, db.ForeignKey('parser_sources.id'), index=True, nullable=False
    )
    time = db.Column(db.String(5), nullable=False)  # HH:MM
    enabled = db.Column(db.Boolean, default=True)

    def to_dict(self):
        return {'id': self.id, 'time': self.time, 'enabled': bool(self.enabled)}


class ParserSource(db.Model):
    """Источник новостей (скрипт ParserbI) для headless-запуска."""
    __tablename__ = 'parser_sources'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    path = db.Column(db.String(500), nullable=False)   # относительно PARSERS_DIR
    kind = db.Column(db.String(20), default='rss')     # rss | html | selenium
    source_id = db.Column(db.Integer, nullable=True)   # id в SOURCE_MAPPING
    enabled = db.Column(db.Boolean, default=True, index=True)
    interval_min = db.Column(db.Integer, default=60)
    schedule_times = db.Column(db.String(200), default='12:00,15:00,18:00')
    last_run_at = db.Column(db.DateTime, nullable=True)
    last_status = db.Column(db.String(20), nullable=True)
    last_added = db.Column(db.Integer, default=0)
    last_error = db.Column(db.Text, nullable=True)

    schedules = db.relationship(
        'ParserSchedule', backref='source',
        cascade='all, delete-orphan', lazy='selectin',
    )

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'path': self.path,
            'kind': self.kind,
            'source_id': self.source_id,
            'enabled': bool(self.enabled),
            'interval_min': self.interval_min,
            'schedule_times': self.schedule_times or '',
            'schedules': sorted(
                s.time for s in self.schedules if s.enabled
            ),
            'last_run_at': self.last_run_at.isoformat() if self.last_run_at else None,
            'last_status': self.last_status or '',
            'last_added': self.last_added or 0,
            'last_error': self.last_error or '',
        }


class ParserRun(db.Model):
    """История запусков парсеров."""
    __tablename__ = 'parser_runs'

    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey('parser_sources.id'), index=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    finished_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(20), default='running')
    added = db.Column(db.Integer, default=0)
    duplicates = db.Column(db.Integer, default=0)
    error = db.Column(db.Text, nullable=True)
    log = db.Column(db.Text, nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'source_id': self.source_id,
            'started_at': self.started_at.isoformat() if self.started_at else None,
            'finished_at': self.finished_at.isoformat() if self.finished_at else None,
            'status': self.status,
            'added': self.added or 0,
            'duplicates': self.duplicates or 0,
            'error': self.error or '',
            'log': (self.log or '')[:800],
        }

    def to_detail(self):
        data = self.to_dict()
        data['log'] = self.log or ''
        return data


class TgChannel(db.Model):
    """Канал из каталога TG Atlas."""
    __tablename__ = 'tg_channels'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), unique=True, nullable=False, index=True)
    name = db.Column(db.String(300))
    category = db.Column(db.String(100))
    subcategory = db.Column(db.String(100), index=True)
    country = db.Column(db.String(20))
    region = db.Column(db.String(200), index=True)
    region_hint = db.Column(db.String(200))
    channel_type = db.Column(db.String(30), index=True)
    source = db.Column(db.String(50))
    description = db.Column(db.Text)
    subscribers = db.Column(db.Integer, index=True)
    is_active = db.Column(db.Boolean, default=True)
    telegram_id = db.Column(db.BigInteger)
    last_meta_at = db.Column(db.String(40))
    search_text = db.Column(db.Text)

    # Инкрементальный сбор постов
    tg_last_sync_at = db.Column(db.DateTime, nullable=True)
    tg_last_message_id = db.Column(db.Integer, nullable=True)
    tg_last_error = db.Column(db.Text, nullable=True)
    tg_monitor = db.Column(db.Boolean, default=True, index=True)
    tg_interval_min = db.Column(db.Integer, default=30)

    # Классификация TG Atlas 11v2 (18 групп / 67 тем)
    topic = db.Column(db.String(100), index=True)
    topic_label = db.Column(db.String(200))
    topic_group = db.Column(db.String(100), index=True)
    topic_group_label = db.Column(db.String(200))
    topic_path = db.Column(db.Text)
    topic_suggested = db.Column(db.String(100))
    topic_score = db.Column(db.Float)
    topic_source = db.Column(db.String(80))
    classification_version = db.Column(db.String(20))
    secondary_topics = db.Column(db.Text)
    geography_country = db.Column(db.String(10))
    geography_regions = db.Column(db.Text)
    geography_scope = db.Column(db.String(30))
    geography_relevance = db.Column(db.String(30))
    topic_review_required = db.Column(db.Boolean, default=False)

    @staticmethod
    def _json_list(value):
        if not value:
            return []
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'name': self.name or '',
            'category': self.category or '',
            'subcategory': self.subcategory or '',
            'topic': self.topic or '',
            'topic_label': self.topic_label or '',
            'topic_group': self.topic_group or '',
            'topic_group_label': self.topic_group_label or '',
            'topic_path': self._json_list(self.topic_path),
            'topic_suggested': self.topic_suggested or '',
            'topic_score': self.topic_score,
            'topic_source': self.topic_source or '',
            'classification_version': self.classification_version or '',
            'secondary_topics': self._json_list(self.secondary_topics),
            'geography_country': self.geography_country or '',
            'geography_regions': self._json_list(self.geography_regions),
            'geography_scope': self.geography_scope or '',
            'geography_relevance': self.geography_relevance or '',
            'topic_review_required': bool(self.topic_review_required),
            'country': self.country or '',
            'region': self.region or '',
            'region_hint': self.region_hint or '',
            'channel_type': self.channel_type or '',
            'source': self.source or '',
            'description': self.description or '',
            'subscribers': self.subscribers or 0,
            'is_active': bool(self.is_active),
            'telegram_id': self.telegram_id,
            'last_meta_at': self.last_meta_at or '',
            'tg_last_sync_at': self.tg_last_sync_at.isoformat() if self.tg_last_sync_at else None,
            'tg_last_message_id': self.tg_last_message_id,
            'tg_last_error': self.tg_last_error or '',
            'tg_monitor': bool(self.tg_monitor),
            'tg_interval_min': self.tg_interval_min or 30,
            'url': f'https://t.me/{self.username}',
        }


class TgPost(db.Model):
    """Публикация Telegram-канала."""
    __tablename__ = 'tg_posts'

    id = db.Column(db.Integer, primary_key=True)
    channel_id = db.Column(db.Integer, index=True, nullable=False)
    tg_message_id = db.Column(db.BigInteger)
    url = db.Column(db.String(500))
    text = db.Column(db.Text)
    title = db.Column(db.Text)
    posted_at = db.Column(db.String(40), index=True)
    views = db.Column(db.Integer)
    channel_username = db.Column(db.String(200), index=True)

    # Фильтр мусора: clean | review | spam
    spam_score = db.Column(db.Float)
    spam_label = db.Column(db.String(20), index=True)
    spam_reasons = db.Column(db.Text)
    spam_checked_at = db.Column(db.DateTime, nullable=True)

    # AI-детектор: human | review | ai
    ai_score = db.Column(db.Float)
    ai_label = db.Column(db.String(20), index=True)
    ai_reasons = db.Column(db.Text)
    ai_checked_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'channel_id': self.channel_id,
            'channel_username': self.channel_username or '',
            'tg_message_id': self.tg_message_id,
            'url': self.url or '',
            'text': self.text or '',
            'title': self.title or '',
            'posted_at': self.posted_at or '',
            'views': self.views or 0,
            'spam_score': self.spam_score,
            'spam_label': self.spam_label or '',
            'spam_reasons': self.spam_reasons or '',
            'ai_score': self.ai_score,
            'ai_label': self.ai_label or '',
            'ai_reasons': self.ai_reasons or '',
        }


class FocusReport(db.Model):
    """Фокус-сводка: выбранные Telegram-каналы + ключевые слова."""
    __tablename__ = 'focus_reports'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    channels = db.Column(db.Text, default='[]')       # JSON list[str]
    keywords = db.Column(db.Text, default='[]')       # JSON list[str]
    is_active = db.Column(db.Boolean, default=True, index=True)

    # Планировщик: последний слот, за который сводка уже поставлена в очередь.
    last_slot = db.Column(db.String(40), nullable=True)
    last_run_at = db.Column(db.DateTime, nullable=True)
    last_status = db.Column(db.String(20), nullable=True)  # success | empty | error | running
    last_error = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    user = db.relationship('User', backref=db.backref('focus_reports', lazy='dynamic'))
    runs = db.relationship(
        'FocusRun', backref='report', lazy='dynamic',
        cascade='all, delete-orphan',
    )

    def channels_list(self):
        try:
            value = json.loads(self.channels or '[]')
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    def keywords_list(self):
        try:
            value = json.loads(self.keywords or '[]')
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'owner': (self.user.full_name or self.user.username) if self.user else '',
            'owner_username': self.user.username if self.user else '',
            'name': self.name,
            'channels': self.channels_list(),
            'keywords': self.keywords_list(),
            'channel_count': len(self.channels_list()),
            'keyword_count': len(self.keywords_list()),
            'is_active': bool(self.is_active),
            'last_slot': self.last_slot or '',
            'last_run_at': (
                self.last_run_at.strftime('%d.%m.%Y %H:%M')
                if self.last_run_at else ''
            ),
            'last_status': self.last_status or '',
            'last_error': self.last_error or '',
            'created_at': (
                self.created_at.strftime('%d.%m.%Y %H:%M')
                if self.created_at else ''
            ),
            'updated_at': (
                self.updated_at.strftime('%d.%m.%Y %H:%M')
                if self.updated_at else ''
            ),
        }


class FocusRun(db.Model):
    """История запусков фокус-сводки: файл, слот, количество совпадений."""
    __tablename__ = 'focus_runs'

    id = db.Column(db.Integer, primary_key=True)
    focus_report_id = db.Column(
        db.Integer, db.ForeignKey('focus_reports.id'), nullable=False, index=True,
    )
    slot = db.Column(db.String(40), nullable=False, default='')
    status = db.Column(db.String(20), nullable=False, default='success')
    file_name = db.Column(db.String(500), nullable=True)
    save_path = db.Column(db.String(1000), nullable=True)
    post_count = db.Column(db.Integer, default=0)
    post_ids = db.Column(db.Text, default='[]')
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    def to_dict(self):
        try:
            post_ids = json.loads(self.post_ids or '[]')
        except (ValueError, TypeError):
            post_ids = []
        return {
            'id': self.id,
            'focus_report_id': self.focus_report_id,
            'slot': self.slot or '',
            'status': self.status or '',
            'file_name': self.file_name or '',
            'save_path': self.save_path or '',
            'post_count': self.post_count or 0,
            'post_ids': post_ids if isinstance(post_ids, list) else [],
            'error': self.error or '',
            'created_at': (
                self.created_at.strftime('%d.%m.%Y %H:%M')
                if self.created_at else ''
            ),
        }


class DeliveryLog(db.Model):
    """Журнал отправки сводок: почта и синхронизация."""
    __tablename__ = 'delivery_logs'

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False, index=True)  # email | sync
    target_date = db.Column(db.String(10), nullable=True, index=True)  # YYYY-MM-DD
    recipient = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), default='running', index=True)
    message = db.Column(db.Text, default='')
    detail = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'kind': self.kind,
            'target_date': self.target_date or '',
            'recipient': self.recipient or '',
            'status': self.status or '',
            'message': self.message or '',
            'detail': self.detail or '',
            'created_at': _local(self.created_at),
            'finished_at': _local(self.finished_at) if self.finished_at else '',
        }


class UimlExportBatch(db.Model):
    """Одна партия выгрузки новостей в Spider (.uiml + zip)."""
    __tablename__ = 'uiml_export_batches'

    id = db.Column(db.Integer, primary_key=True)
    batch_key = db.Column(db.String(40), unique=True, nullable=False, index=True)
    trigger = db.Column(db.String(20), default='auto')  # auto | manual
    status = db.Column(db.String(20), default='running', index=True)
    news_count = db.Column(db.Integer, default=0)
    error_count = db.Column(db.Integer, default=0)
    encoding_fixed = db.Column(db.Integer, default=0)
    zip_name = db.Column(db.String(120), default='')
    zip_path = db.Column(db.String(1000), default='')
    remote_path = db.Column(db.String(1000), default='')
    zip_size = db.Column(db.BigInteger, default=0)
    window_start = db.Column(db.DateTime, nullable=True)
    window_end = db.Column(db.DateTime, nullable=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    error = db.Column(db.Text, default='')
    details = db.Column(db.Text, default='{}')
    created_by = db.Column(db.Integer, nullable=True)

    items = db.relationship(
        'UimlExportItem', backref='batch', lazy='dynamic',
        cascade='all, delete-orphan',
    )

    def to_dict(self, include_items=False):
        try:
            details = json.loads(self.details or '{}')
        except (ValueError, TypeError):
            details = {}
        duration = None
        if self.started_at and self.finished_at:
            duration = int((self.finished_at - self.started_at).total_seconds())
        data = {
            'id': self.id,
            'batch_key': self.batch_key or '',
            'trigger': self.trigger or 'auto',
            'status': self.status or '',
            'news_count': self.news_count or 0,
            'error_count': self.error_count or 0,
            'encoding_fixed': self.encoding_fixed or 0,
            'zip_name': self.zip_name or '',
            'zip_path': self.zip_path or '',
            'remote_path': self.remote_path or '',
            'zip_size': self.zip_size or 0,
            'window_start': _local(self.window_start),
            'window_end': _local(self.window_end),
            'started_at': _local(self.started_at),
            'finished_at': _local(self.finished_at) if self.finished_at else '',
            'duration_sec': duration,
            'error': self.error or '',
            'details': details if isinstance(details, dict) else {},
        }
        if include_items:
            data['items'] = [
                item.to_dict() for item in self.items.order_by(UimlExportItem.id).limit(200)
            ]
        return data


class UimlExportItem(db.Model):
    """Уже выгруженная новость: защита от повторной отправки."""
    __tablename__ = 'uiml_export_items'

    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(
        db.Integer, db.ForeignKey('uiml_export_batches.id'), nullable=False, index=True,
    )
    text_id = db.Column(db.BigInteger, unique=True, nullable=False, index=True)
    file_name = db.Column(db.String(120), default='')
    title = db.Column(db.Text, default='')
    source_name = db.Column(db.String(200), default='')
    status = db.Column(db.String(20), default='exported')
    error = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            'id': self.id,
            'batch_id': self.batch_id,
            'text_id': self.text_id,
            'file_name': self.file_name or '',
            'title': self.title or '',
            'source_name': self.source_name or '',
            'status': self.status or '',
            'error': self.error or '',
            'created_at': _local(self.created_at),
        }


class EmailDelivery(db.Model):
    """Отметка об успешной отправке сводки конкретному адресату."""
    __tablename__ = 'email_deliveries'

    id = db.Column(db.Integer, primary_key=True)
    report_date = db.Column(db.String(10), nullable=False, index=True)
    recipient = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(20), default='sent')
    error = db.Column(db.Text, nullable=True)
    sent_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('report_date', 'recipient', name='uq_email_delivery'),
    )


class SyncTask(db.Model):
    """Расписание синхронизации DOCX по ключевому слову."""
    __tablename__ = 'sync_tasks'

    id = db.Column(db.Integer, primary_key=True)
    keyword = db.Column(db.String(200), nullable=False)
    time = db.Column(db.String(5), nullable=False)  # HH:MM
    active = db.Column(db.Boolean, default=True, index=True)
    last_run_date = db.Column(db.String(10), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'keyword': self.keyword,
            'time': self.time,
            'active': bool(self.active),
            'last_run_date': self.last_run_date or '',
        }


def _ensure_schema(engine=None):
    """Добавляет недостающие колонки в существующие таблицы (SQLite/PostgreSQL)."""
    from sqlalchemy import inspect, text

    target = engine if engine is not None else db.engine
    dialect = target.dialect.name

    # (имя, тип для SQLite, тип для PostgreSQL)
    additions = {
        'tg_channels': [
            ('tg_last_sync_at', 'DATETIME', 'TIMESTAMP'),
            ('tg_last_message_id', 'INTEGER', 'INTEGER'),
            ('tg_last_error', 'TEXT', 'TEXT'),
            ('tg_monitor', 'BOOLEAN DEFAULT 1', 'BOOLEAN DEFAULT TRUE'),
            ('tg_interval_min', 'INTEGER DEFAULT 30', 'INTEGER DEFAULT 30'),
        ],
        'parser_sources': [
            ('schedule_times', 'VARCHAR(200)', 'VARCHAR(200)'),
        ],
        'parser_runs': [
            ('log', 'TEXT', 'TEXT'),
        ],
        'tg_posts': [
            ('spam_score', 'REAL', 'DOUBLE PRECISION'),
            ('spam_label', 'VARCHAR(20)', 'VARCHAR(20)'),
            ('spam_reasons', 'TEXT', 'TEXT'),
            ('spam_checked_at', 'DATETIME', 'TIMESTAMP'),
            ('ai_score', 'REAL', 'DOUBLE PRECISION'),
            ('ai_label', 'VARCHAR(20)', 'VARCHAR(20)'),
            ('ai_reasons', 'TEXT', 'TEXT'),
            ('ai_checked_at', 'DATETIME', 'TIMESTAMP'),
        ],
    }

    inspector = inspect(target)
    tables = set(inspector.get_table_names())
    statements = []
    for table, columns in additions.items():
        if table not in tables:
            continue
        existing = {c['name'] for c in inspector.get_columns(table)}
        for name, sqlite_type, pg_type in columns:
            if name in existing:
                continue
            coltype = pg_type if dialect == 'postgresql' else sqlite_type
            statements.append(f'ALTER TABLE {table} ADD COLUMN {name} {coltype}')

    if statements:
        with target.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))


def init_db(app):
    """Инициализация БД и создание администратора при первом запуске."""
    db.init_app(app)
    with app.app_context():
        db.create_all()
        _ensure_schema()
        # Создаём администратора, только если пользователей ещё нет.
        # Пароль берём из ADMIN_PASSWORD или генерируем случайный и печатаем один раз.
        if User.query.count() == 0:
            username = os.environ.get('ADMIN_USERNAME', 'admin')
            password = os.environ.get('ADMIN_PASSWORD') or secrets.token_urlsafe(12)
            admin = User(
                username=username,
                full_name='Администратор',
                role='admin',
            )
            admin.set_password(password)
            db.session.add(admin)
            db.session.commit()
            print(f"[DB] Создан администратор «{username}»")
            if not os.environ.get('ADMIN_PASSWORD'):
                print(f"[DB] Сгенерированный пароль: {password}")
                print("[DB] Сохраните его и смените после первого входа.")
        else:
            for user in User.query.filter_by(role='admin').all():
                try:
                    if user.check_password('admin'):
                        print(f"[SECURITY] У пользователя «{user.username}» пароль admin — смените его!")
                except Exception:
                    pass
