"""Уведомления о сбоях (webhook)."""

import logging
import os
import threading


def notify_alert(subject, message):
    """Отправляет JSON {'text': ...} на ALERT_WEBHOOK_URL, если он задан."""
    url = os.environ.get('ALERT_WEBHOOK_URL', '').strip()
    if not url:
        return

    def send():
        try:
            import requests
            requests.post(url, json={'text': f'{subject}: {message}'}, timeout=5)
        except Exception:
            logging.getLogger(__name__).warning(
                'Не удалось отправить alert', exc_info=True
            )

    threading.Thread(target=send, daemon=True).start()
