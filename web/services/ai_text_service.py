"""Детектор AI-текста для русского языка на ONNX (CPU).

Модель: toiletsandpaper/russian-ai-text-detector-modernbert.
Порог: >=0.90 — AI, 0.60..0.90 — возможно AI, ниже — human.
Детектор вероятностный, поэтому результат используется как метка/сигнал,
а не как автоматическое удаление текста.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from datetime import datetime

from ..config import (
    AI_DETECTOR_AI_THRESHOLD,
    AI_DETECTOR_DIR,
    AI_DETECTOR_ENABLED,
    AI_DETECTOR_REVIEW_THRESHOLD,
)

log = logging.getLogger(__name__)

_LOCK = threading.Lock()
_STATE = {'loaded': False, 'error': None, 'session': None, 'tokenizer': None}
_PAD_ID = 50283
_MAX_LEN = 512

_INVISIBLE_RE = re.compile(r'[\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u00ad]')
_SPACE_RE = re.compile(r'[\u00a0\u2000-\u200a\u202f\u205f\u3000\t\r\f\v]')
_MD_LINE_RE = re.compile(
    r'^[ ]*(?:```|~~~|#{1,6}[ ]+|(?:[-*+\u2022\u00b7\u25aa\u25cf\u25e6\u2023\u2013\u2014]|\d{1,3}[.)])[ ]+).*$',
    re.M,
)
_MD_IMAGE_RE = re.compile(r'!\[([^\]\n]*)\]\([^)\n]*\)')
_MD_LINK_RE = re.compile(r'\[([^\]\n]+)\]\([^)\n]*\)')
_HTML_RE = re.compile(r'</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>\n]*)?/?>')
_URL_RE = re.compile(r'https?://\S+|(?:www\.)?t\.me/\S+|telegram\.me/\S+', re.I)
_MENTION_RE = re.compile(r'@\w+')
_EMOJI_RE = re.compile(
    '[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+'
)


def normalize(text: str) -> str:
    text = text or ''
    text = _INVISIBLE_RE.sub('', text)
    text = _SPACE_RE.sub(' ', text)
    text = _MD_LINE_RE.sub('', text)
    text = _MD_IMAGE_RE.sub(r'\1', text)
    text = _MD_LINK_RE.sub(r'\1', text)
    text = _HTML_RE.sub(' ', text)
    text = _URL_RE.sub(' ', text)
    text = _MENTION_RE.sub(' ', text)
    text = _EMOJI_RE.sub(' ', text)
    text = re.sub(r'\*+|~~|`+', '', text)
    text = (
        text.replace('«', '"').replace('»', '"')
        .replace('“', '"').replace('”', '"')
        .replace('–', '-').replace('—', '-').replace('−', '-')
        .replace('…', '...')
        .replace('ё', 'е').replace('Ё', 'Е')
    )
    return re.sub(r'\s+', ' ', text).strip()


def _load():
    if _STATE['loaded']:
        return _STATE['session'], _STATE['tokenizer']
    with _LOCK:
        if _STATE['loaded']:
            return _STATE['session'], _STATE['tokenizer']
        try:
            if not AI_DETECTOR_ENABLED:
                raise RuntimeError('детектор отключён (AI_DETECTOR_ENABLED=0)')
            import numpy as np  # noqa: F401
            import onnxruntime as ort
            from tokenizers import Tokenizer

            model_path = os.path.join(AI_DETECTOR_DIR, 'model_int8.onnx')
            tokenizer_path = os.path.join(AI_DETECTOR_DIR, 'tokenizer.json')
            if not os.path.exists(model_path):
                raise FileNotFoundError(model_path)
            if not os.path.exists(tokenizer_path):
                raise FileNotFoundError(tokenizer_path)

            session = ort.InferenceSession(
                model_path, providers=['CPUExecutionProvider'],
            )
            tokenizer = Tokenizer.from_file(tokenizer_path)
            tokenizer.enable_truncation(max_length=_MAX_LEN)
            tokenizer.enable_padding(pad_id=_PAD_ID, pad_token='[PAD]')
            _STATE.update(
                loaded=True, session=session, tokenizer=tokenizer, error=None,
            )
            log.info('AI-детектор загружен: %s', model_path)
        except Exception as exc:
            _STATE.update(loaded=True, session=None, tokenizer=None, error=str(exc))
            log.warning('AI-детектор недоступен: %s', exc)
    return _STATE['session'], _STATE['tokenizer']


def label_for_score(score: float) -> str:
    if score >= AI_DETECTOR_AI_THRESHOLD:
        return 'ai'
    if score >= AI_DETECTOR_REVIEW_THRESHOLD:
        return 'review'
    return 'human'


def score_text(text: str) -> dict | None:
    session, tokenizer = _load()
    if session is None or tokenizer is None:
        return None
    text = normalize(text)
    # Модель обучена на статьях/новостях; на коротких TG-постах она
    # слишком часто ошибается, поэтому короткие тексты не метим.
    if len(text) < 600:
        return None
    try:
        import numpy as np

        enc = tokenizer.encode(text)
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        logits = session.run(
            None, {'input_ids': ids, 'attention_mask': mask},
        )[0]
        probs = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs = probs / probs.sum(axis=1, keepdims=True)
        score = round(float(probs[0, 1]), 4)
        return {
            'score': score,
            'label': label_for_score(score),
            'tokens': len(enc.ids),
        }
    except Exception:
        log.warning('AI-детектор: ошибка инференса', exc_info=True)
        return None


def apply_to_post(post) -> None:
    result = score_text(post.text or post.title or '')
    if result is None:
        return
    post.ai_score = result['score']
    post.ai_label = result['label']
    post.ai_reasons = f"modernbert: {result['score']:.3f}"
    post.ai_checked_at = datetime.utcnow()
