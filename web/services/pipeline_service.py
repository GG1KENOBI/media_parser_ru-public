"""
Единая точка запуска сводки: pipeline → DOCX → SMB → архив.

Раньше этот путь был скопирован в четырёх местах (экспорт, фоновая задача,
авто-расписание, ручной запуск). Теперь он один.
"""

from .classifier import run_full_pipeline
from .report_service import publish_classified


def run_report(news, report_type, user_id, progress_callback=None, **pipeline_kwargs):
    """
    Запускает полный pipeline и, если есть результат, публикует отчёт.

    pipeline_kwargs: ml_threshold, group_threshold, rag_threshold,
                     skip_grouping, clean_text.
    Возвращает результат run_full_pipeline, дополненный save_path / news_count / file_name.
    """
    result = run_full_pipeline(
        news,
        report_type,
        progress_callback=progress_callback,
        **pipeline_kwargs,
    )

    classified = result.get('classified_news') or {}
    published = {'save_path': None, 'file_name': None, 'news_count': 0}
    if classified:
        published = publish_classified(
            classified,
            report_type,
            user_id,
            executive_summary=result.get('executive_summary'),
        )

    result.update(published)
    return result
