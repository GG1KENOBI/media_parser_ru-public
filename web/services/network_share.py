"""
Сервис сохранения отчётов на сетевой диск (SMB через net use).
"""

import os
import re
import subprocess
import traceback
from datetime import datetime

from ..config import (
    NETWORK_SHARE_BASE, NETWORK_SHARE_USER, NETWORK_SHARE_PASS,
    MONTH_TRANSLATIONS_NOMINATIVE,
)


def save_to_network_share(doc, report_type, file_stem=None):
    r"""
    Сохраняет отчёт на сетевой диск.
    Путь: \\192.168.10.252\Public\!СВОДКИ\CC\{год}\{ММ - Месяц}\{дд.мм.гггг}\{имя}.docx
    Возвращает путь сохранения или None при ошибке.
    """
    try:
        current_date = datetime.now()
        date_str = current_date.strftime('%d.%m.%Y')
        month_num = current_date.strftime('%m')
        month_str_en = current_date.strftime('%B').capitalize()
        year_str = current_date.strftime('%Y')

        month_name = MONTH_TRANSLATIONS_NOMINATIVE.get(month_str_en, month_str_en)
        month_folder = f"{month_num} - {month_name}"

        file_name = (
            _build_custom_file_name(file_stem, current_date)
            if file_stem else _build_file_name(report_type, current_date)
        )

        save_directory = os.path.join(NETWORK_SHARE_BASE, year_str, month_folder, date_str)

        # Монтируем сетевой путь только на Windows, для UNC и если он ещё
        # не доступен (в интерактивной сессии user сессия SMB уже есть).
        if (os.name == 'nt'
                and str(NETWORK_SHARE_BASE).startswith('\\\\')
                and NETWORK_SHARE_USER
                and not os.path.isdir(NETWORK_SHARE_BASE)):
            try:
                subprocess.run(
                    ['net', 'use', NETWORK_SHARE_BASE, NETWORK_SHARE_PASS,
                     f'/USER:{NETWORK_SHARE_USER}', '/persistent:no'],
                    check=True, capture_output=True, timeout=10
                )
            except Exception as e:
                print(f"Предупреждение: не удалось смонтировать сетевой путь: {e}")

        os.makedirs(save_directory, exist_ok=True)
        save_path = os.path.join(save_directory, file_name)
        doc.save(save_path)
        print(f"Отчёт сохранён на сетевой диск: {save_path}")
        return save_path
    except Exception as e:
        print(f"Ошибка сохранения на сетевой диск: {e}")
        traceback.print_exc()
        return None


def _sanitize_component(value, fallback='Сводка'):
    """Убирает символы, недопустимые в имени файла Windows/SMB."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', str(value or ''))
    text = re.sub(r'\s+', ' ', text).strip(' .')
    return (text or fallback)[:120]


def _build_custom_file_name(file_stem, dt=None):
    """Имя для фокус-сводки: пользовательское название + дата/время."""
    if dt is None:
        dt = datetime.now()
    return (
        f"{_sanitize_component(file_stem)} "
        f"{dt.strftime('%d.%m.%Y')} - {dt.strftime('%H-%M')}.docx"
    )


def _build_file_name(report_type, dt=None):
    """Формирует имя файла отчёта по типу и дате."""
    if dt is None:
        dt = datetime.now()
    date_str = dt.strftime('%d.%m.%Y')
    time_str = dt.strftime('%H-%M')
    if 'Экономическ' in report_type or report_type == 'Экономика':
        return f"Экономическая обстановка {date_str} - {time_str}.docx"
    elif 'Обзор' in report_type:
        return f"Обзор СМИ {date_str}.docx"
    elif 'ЧП' in report_type:
        return f"Происшествия {date_str} - {time_str}.docx"
    else:
        return f"{_sanitize_component(report_type)} {date_str} - {time_str}.docx"


def get_file_name(report_type):
    """Генерирует имя файла отчёта."""
    return _build_file_name(report_type)
