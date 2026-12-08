"""
Сервис ML-классификации новостей.
Этап 1: бинарная (важно/неважно), Этап 2: группировка, Этап 3: LLM, Этап 4: рубрики.
"""

import os
import re
import json
import time
import logging
import pickle
import warnings
import traceback
from difflib import SequenceMatcher

logger = logging.getLogger('pipeline')

import requests as http_requests

from ..config import (
    MODEL_PATHS, RUBRICS_ECONOMY, RUBRICS_SMI, RUBRICS_CHP,
    LLM_URL, OLLAMA_URL, OLLAMA_MODEL,
    LLM_BACKEND, LLAMA_SERVER_URL, LLAMA_SERVER_MODEL, LLM_FALLBACK_OLLAMA,
    OLLAMA_KEEP_ALIVE, LLM_CTX_LIGHT, LLM_CTX_SUMMARY, LLM_BATCH_SIZE,
    GOOD_EXAMPLES_ECONOMICS, BAD_EXAMPLES_ECONOMICS,
    GOOD_EXAMPLES_SMI, BAD_EXAMPLES_SMI,
    GOOD_EXAMPLES_CHP, BAD_EXAMPLES_CHP,
    DEFAULT_TIMEOUTS,
)
from ..database import db, FewShotExample, AppSettings


def _log_llm_timing(stage, resp, t0):
    """Логирует длительность и скорость LLM-вызова (Ollama и llama-server)."""
    try:
        j = resp.json()
        if 'choices' in j:  # llama-server / OpenAI-совместимый API
            usage = j.get('usage') or {}
            timings = j.get('timings') or {}
            pp_n = usage.get('prompt_tokens') or timings.get('prompt_n') or 0
            tg_n = usage.get('completion_tokens') or timings.get('predicted_n') or 0
            pp_s = (timings.get('prompt_ms') or 0) / 1e3
            tg_s = (timings.get('predicted_ms') or 0) / 1e3
        else:  # Ollama native API
            pp_n = j.get('prompt_eval_count') or 0
            tg_n = j.get('eval_count') or 0
            pp_s = (j.get('prompt_eval_duration') or 0) / 1e9
            tg_s = (j.get('eval_duration') or 0) / 1e9
        pp_rate = pp_n / pp_s if pp_s > 0 else 0.0
        tg_rate = tg_n / tg_s if tg_s > 0 else 0.0
        logger.info('[LLM %s] %.1fs | промпт %d ток (%.0f t/s) | генерация %d ток (%.1f t/s)',
                    stage, time.time() - t0, pp_n, pp_rate, tg_n, tg_rate)
    except Exception:
        pass


_THINK_BLOCK_RE = re.compile(r'<think\b[^>]*>.*?</think\s*>', re.S)


def _strip_think_blocks(text):
    """Убирает служебные блоки <think...>...</think...> из ответа модели.

    ik llama-server не всегда вырезает их сам (в свободном тексте они
    протекают в content); в JSON-режиме их и так отсекает грамматика.
    Незакрытый (обрезанный по max_tokens) think-блок удаляется до конца.
    """
    text = _THINK_BLOCK_RE.sub('', text or '')
    text = re.sub(r'<think\b.*$', '', text, flags=re.S)
    return text.strip()


def _call_llm(prompt_text, *, stage, timeout, temperature=0.1, schema=None,
              max_tokens=None, num_ctx=LLM_CTX_LIGHT):
    """
    Универсальный вызов LLM для всех этапов пайплайна.

    LLM_BACKEND='llamacpp' — ik_llama.cpp llama-server (OpenAI-совместимый API,
    ~2x быстрее Ollama); 'ollama' — Ollama native API (/api/chat).

    schema — JSON Schema ответа (structured output).
    num_ctx — контекст Ollama (для llama-server задаётся при запуске сервера).
    Возвращает (content, resp); при ошибках бросает исключение.
    """
    if LLM_BACKEND == 'llamacpp':
        body = {
            "model": LLAMA_SERVER_MODEL,
            "messages": [{"role": "user", "content": prompt_text}],
            "stream": False,
            "temperature": temperature,
            # thinking отключён — ответ должен быть чистым JSON/текстом
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "result", "schema": schema},
            }
        try:
            resp = http_requests.post(LLAMA_SERVER_URL, json=body, timeout=timeout)
            resp.raise_for_status()
            content = resp.json()['choices'][0]['message'].get('content') or ''
            return _strip_think_blocks(content), resp
        except Exception as e:
            if not LLM_FALLBACK_OLLAMA:
                raise
            logger.warning('llama-server недоступен (%s) — фолбэк на Ollama', e)

    data = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt_text}],
        "stream": False,
        "think": False,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "options": {"temperature": temperature, "num_ctx": num_ctx},
    }
    if schema is not None:
        data["format"] = schema
    if max_tokens:
        data["options"]["num_predict"] = max_tokens
    resp = http_requests.post(OLLAMA_URL, json=data, timeout=timeout)
    resp.raise_for_status()
    return _strip_think_blocks(resp.json()['message']['content']), resp

# ─── Кэш моделей ──────────────────────────────────────────────
_model_cache = {}


def _get_timeout(key):
    """Получает таймаут из настроек БД или использует дефолт."""
    default_val = DEFAULT_TIMEOUTS.get(key, 600)
    try:
        timeouts = AppSettings.get('timeouts', DEFAULT_TIMEOUTS)
        val = int(timeouts.get(key, default_val))
        if val != default_val:
            logger.info('Таймаут %s = %d сек (из настроек)', key, val)
        return val
    except Exception as e:
        logger.warning('Не удалось прочитать таймаут %s из БД: %s — используется дефолт %d', key, e, default_val)
        return default_val


def _get_custom_prompt(report_type):
    """Получает кастомный промпт из БД, если он задан пользователем."""
    try:
        prompts = AppSettings.get('custom_prompts', {})
        custom = prompts.get(report_type)
        if custom:
            logger.info('Используется кастомный промпт для %s (длина %d символов)', report_type, len(custom))
        return custom
    except Exception as e:
        logger.warning('Не удалось прочитать промпт для %s из БД: %s', report_type, e)
        return None


def _repair_json(text):
    """
    Пытается извлечь и починить JSON из ответа LLM.
    Обрабатывает: обрезанный JSON, лишний текст вокруг, trailing commas.
    """
    # 1. Убираем markdown-обёртку ```json ... ```
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1] if '\n' in text else text[3:]
        if text.endswith('```'):
            text = text[:-3]
        text = text.strip()

    # 2. Пробуем распарсить как есть
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 3. Извлекаем первый JSON-массив или объект из текста
    for start_ch, end_ch in [('[', ']'), ('{', '}')]:
        start = text.find(start_ch)
        if start == -1:
            continue
        # Ищем последнюю подходящую закрывающую скобку
        end = text.rfind(end_ch)
        if end > start:
            candidate = text[start:end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
            # 4. Убираем trailing commas перед ] или }
            fixed = re.sub(r',\s*([}\]])', r'\1', candidate)
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                pass

    # 5. JSON обрезан (нет закрывающей скобки) — пытаемся дополнить
    for start_ch, end_ch in [('[', ']'), ('{', '}')]:
        start = text.find(start_ch)
        if start == -1:
            continue
        candidate = text[start:]
        # Убираем trailing commas
        candidate = re.sub(r',\s*$', '', candidate)
        # Считаем незакрытые скобки
        opens = candidate.count('[') - candidate.count(']')
        opens_b = candidate.count('{') - candidate.count('}')
        candidate += '}' * max(0, opens_b) + ']' * max(0, opens)
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    return None


def load_models(model_dir, rubrics):
    """Загружает pickle-модели. Кэшируется по model_dir."""
    if model_dir in _model_cache:
        return _model_cache[model_dir]

    warnings.filterwarnings('ignore')
    models = {}
    for rubric in rubrics:
        model_path = os.path.join(model_dir, f'model-{rubric}.pkl')
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Модель не найдена: {model_path}")
        with open(model_path, 'rb') as f:
            models[rubric] = pickle.load(f)
    _model_cache[model_dir] = models
    return models


def classify_news_stage1(news_items, report_type, threshold=0.5, keep_rejected=False):
    """
    Первичная бинарная классификация: отсеивает неважные новости.
    Возвращает список прошедших фильтр словарей с ключом 'probability'.
    keep_rejected=True — возвращает ВСЕ новости по порядку, с флагом
    'ml_passed' (True/False): нужно для ручной правки отбора в UI.
    """
    if report_type == 'Экономика':
        model_dir = MODEL_PATHS['models']
        rubrics = ['Мимо', 'Экономика']
        target_rubric = 'Экономика'
    elif report_type == 'Обзор СМИ':
        model_dir = MODEL_PATHS['modelsSMI']
        rubrics = ['Мимо', 'Обзор СМИ']
        target_rubric = 'Обзор СМИ'
    elif report_type == 'ЧП':
        model_dir = MODEL_PATHS['modelsCHP']
        rubrics = ['Мимо', 'ЧП']
        target_rubric = 'ЧП'
    else:
        raise ValueError(f"Неизвестный тип классификации: {report_type}")

    models = load_models(model_dir, rubrics)
    result = []

    for item in news_items:
        text = item.get('text', '') or ''
        predicted_probabilities = {}
        for rubric, model in models.items():
            probability = model.predict_proba([text])[0][1]
            predicted_probabilities[rubric] = probability

        max_probability = max(predicted_probabilities.values())
        predicted_category = max(predicted_probabilities, key=predicted_probabilities.get)
        # вероятность целевой рубрики — именно она сравнивается с порогом
        target_probability = predicted_probabilities.get(target_rubric, 0.0)

        if predicted_category == target_rubric and target_probability >= threshold:
            enriched = dict(item)
            enriched['probability'] = round(target_probability, 4)
            enriched['ml_passed'] = True
            result.append(enriched)
        elif keep_rejected:
            enriched = dict(item)
            enriched['probability'] = round(target_probability, 4)
            enriched['ml_passed'] = False
            result.append(enriched)

    return result


def classify_news_for_report(news_items, report_type):
    """
    Вторичная классификация: распределяет новости по подрубрикам.
    Возвращает dict {рубрика: [(title, text, source, pdate), ...]}
    """
    if 'Экономическ' in report_type or report_type == 'Экономика':
        model_dir = MODEL_PATHS['models_clf2']
        rubrics = RUBRICS_ECONOMY
    elif 'Обзор' in report_type or report_type == 'Обзор СМИ':
        model_dir = MODEL_PATHS['modelsSMI_clf2']
        rubrics = RUBRICS_SMI
    elif 'ЧП' in report_type:
        model_dir = MODEL_PATHS['modelsCHP_clf2']
        rubrics = RUBRICS_CHP
    else:
        raise ValueError(f"Неизвестный тип отчёта: {report_type}")

    models = load_models(model_dir, rubrics)
    classified_news = {rubric: [] for rubric in rubrics}

    for item in news_items:
        text = item.get('text', '') or ''
        title = item.get('caption', '') or ''
        source = item.get('source_name', '') or ''
        pdate = item.get('pub_date', '') or ''

        try:
            predicted_probabilities = {}
            for rubric, model in models.items():
                probability = model.predict_proba([text])[0][1]
                predicted_probabilities[rubric] = probability
            predicted_category = max(predicted_probabilities, key=predicted_probabilities.get)

            if predicted_category in classified_news:
                classified_news[predicted_category].append((title, text, source, pdate))
        except Exception as e:
            print(f"Ошибка при классификации новости '{title}': {e}")
            traceback.print_exc()

    return classified_news


def classify_with_llm(news_list, report_type, good_examples=None, bad_examples=None):
    """Отправляет пачку новостей к LLM для дополнительной фильтрации."""
    if good_examples is None:
        good_examples = GOOD_EXAMPLES_ECONOMICS
    if bad_examples is None:
        bad_examples = BAD_EXAMPLES_ECONOMICS

    prompt_text = (
        f"ТЫ — опытный аналитик, готовящий сводку '{report_type}'. "
        "Проанализируй список новостей и для КАЖДОЙ прими решение: важна она для федеральной повестки или нет. "
        "Верни ответ СТРОГО в виде JSON-массива. "
        "Каждый объект: 'id', 'decision' ('ДА'/'НЕТ'), краткое 'reasoning'.\n\n"
        "### ПРИМЕРЫ:\n"
    )
    for ex in good_examples:
        r = json.loads(ex['json_reasoning'])['reasoning']
        prompt_text += f"- '{ex['caption']}' -> ВАЖНА. {r}\n"
    for ex in bad_examples:
        r = json.loads(ex['json_reasoning'])['reasoning']
        prompt_text += f"- '{ex['caption']}' -> НЕВАЖНА. {r}\n"

    prompt_text += "\n### ПРОАНАЛИЗИРУЙ:\n"
    prompt_text += json.dumps(news_list, ensure_ascii=False)
    prompt_text += "\n\nОТВЕТ (ТОЛЬКО JSON-МАССИВ):"

    grammar = r'''
    root   ::= "[" ws ( object ("," ws object)* )? ws "]"
    object ::= "{" ws "\"id\"" ws ":" ws number "," ws "\"decision\"" ws ":" ws decision "," ws "\"reasoning\"" ws ":" ws string "}"
    string ::= "\"" ( [^"\\] | "\\" . )* "\""
    number ::= [0-9]+
    decision ::= "\"ДА\"" | "\"НЕТ\""
    ws ::= [ \t\n]*
    '''

    data = {
        "messages": [{"role": "user", "content": prompt_text}],
        "temperature": 0.1,
        "max_tokens": 2048,
        "grammar": grammar,
    }
    try:
        resp = http_requests.post(LLM_URL, json=data, timeout=_get_timeout('llm_classify'))
        resp.raise_for_status()
        content = resp.json()['choices'][0]['message']['content']
        parsed = _repair_json(content)
        if parsed is None:
            print(f"LLM error: не удалось распарсить JSON из ответа (длина={len(content)})")
        return parsed
    except Exception as e:
        print(f"LLM error: {e}")
        traceback.print_exc()
        return None


def _load_db_examples(report_type):
    """Загружает активные few-shot примеры из базы знаний для данного типа отчёта."""
    try:
        yes_examples = FewShotExample.query.filter_by(
            report_type=report_type, decision='ДА', is_active=True
        ).order_by(FewShotExample.created_at.desc()).limit(10).all()

        no_examples = FewShotExample.query.filter_by(
            report_type=report_type, decision='НЕТ', is_active=True
        ).order_by(FewShotExample.created_at.desc()).limit(10).all()

        return yes_examples, no_examples
    except Exception:
        return [], []


# ─── Группировка похожих новостей ──────────────────────────────

def _normalize_caption(caption):
    """Нормализация заголовка для сравнения."""
    import re
    text = caption.lower().strip()
    text = re.sub(r'[«»"\'""„\-–—:!?,.]', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text


def _extract_key_entities(caption):
    """Извлекает ключевые слова/сущности из заголовка для сравнения тем."""
    import re
    text = caption.lower().strip()
    text = re.sub(r'[«»"\'""„\-–—:!?,.\(\)]', ' ', text)
    # Стоп-слова (общие слова, не несущие тематического смысла)
    stop_words = {
        'в', 'на', 'по', 'за', 'из', 'от', 'до', 'при', 'для', 'об', 'о', 'с', 'к',
        'и', 'а', 'но', 'или', 'что', 'как', 'это', 'не', 'ни', 'бы', 'же', 'ли',
        'его', 'её', 'их', 'он', 'она', 'они', 'мы', 'вы', 'я', 'ты',
        'был', 'была', 'были', 'будет', 'быть', 'есть', 'стал', 'стала', 'стали',
        'может', 'могут', 'должен', 'после', 'перед', 'между', 'через',
        'все', 'всех', 'всё', 'более', 'менее', 'чем', 'также', 'уже',
        'свои', 'свой', 'свою', 'этот', 'этой', 'того', 'тот', 'та',
        'сообщил', 'сообщила', 'сообщили', 'сообщает', 'заявил', 'заявила',
        'рассказал', 'рассказала', 'стало', 'известно', 'пишет', 'пишут',
        'источник', 'источники', 'сми', 'газета', 'канал', 'telegram',
    }
    words = text.split()
    # Оставляем только значимые слова длиннее 2 символов
    key_words = {w for w in words if len(w) > 2 and w not in stop_words}
    return key_words


def _cosine_similarity(vec_a, vec_b):
    """Косинусное сходство между двумя векторами."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = sum(a * a for a in vec_a) ** 0.5
    norm_b = sum(b * b for b in vec_b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def group_similar_news(news_items, threshold=0.55):
    """
    Группирует похожие новости об одном событии.
    Улучшенный алгоритм:
      1) SequenceMatcher — посимвольное сравнение заголовков
      2) Эмбеддинги (Ollama) — семантическое сходство
      3) Пересечение ключевых слов — дополнительная проверка тематики
    
    Защита от неверной группировки:
      - Новости сравниваются со ВСЕМИ элементами группы, а не только первым
      - Требуется пересечение ключевых слов (минимум 2 общих) для подтверждения
      - Повышенные пороги для предотвращения объединения разных тем
    
    Возвращает список уникальных новостей с полями:
      - mention_count: сколько раз упоминалось
      - mention_sources: список источников
      - similar_headlines: альтернативные заголовки
      - group_ids: индексы оригинальных новостей в группе
    """
    if not news_items:
        return []

    n = len(news_items)
    used = set()
    groups = []

    # Pre-normalize captions and extract key entities
    captions = [_normalize_caption(item.get('caption', '')) for item in news_items]
    key_entities = [_extract_key_entities(item.get('caption', '')) for item in news_items]

    # Получаем эмбеддинги для семантической группировки
    embeddings = None
    try:
        from .rag import _get_embeddings_batch, _embeddings_available
        if _embeddings_available():
            embeddings = _get_embeddings_batch(captions)
            if not embeddings or len(embeddings) != len(captions):
                embeddings = None
    except Exception:
        embeddings = None

    # Порог для эмбеддингов: минимум 0.75 (повышен для качества)
    embed_threshold = max(threshold + 0.2, 0.75) if embeddings else None

    for i in range(n):
        if i in used:
            continue
        group = [i]
        used.add(i)

        for j in range(i + 1, n):
            if j in used:
                continue

            # Сравниваем с КАЖДЫМ элементом группы, берём максимальное сходство
            best_text_sim = 0.0
            best_embed_sim = 0.0

            for g_idx in group:
                text_sim = SequenceMatcher(None, captions[g_idx], captions[j]).ratio()
                best_text_sim = max(best_text_sim, text_sim)

                if embeddings:
                    cos_sim = _cosine_similarity(embeddings[g_idx], embeddings[j])
                    best_embed_sim = max(best_embed_sim, cos_sim)

            should_group = False

            if best_text_sim >= threshold:
                should_group = True
            elif embeddings and best_embed_sim >= embed_threshold:
                should_group = True

            # Дополнительная проверка: пересечение ключевых слов
            # Избегаем объединения разных тем с похожими словами
            if should_group and best_text_sim < 0.75:  # Высокое посимвольное сходство не проверяем
                # Проверяем пересечение ключевых слов с любым элементом группы
                has_keyword_overlap = False
                for g_idx in group:
                    overlap = key_entities[g_idx] & key_entities[j]
                    # Нужно минимум 2 общих значимых слова
                    if len(overlap) >= 2:
                        has_keyword_overlap = True
                        break
                if not has_keyword_overlap:
                    should_group = False

            if should_group:
                group.append(j)
                used.add(j)

        groups.append(group)

    # Создаём представителей для каждой группы
    result = []
    for group_indices in groups:
        group_items = [news_items[idx] for idx in group_indices]

        # Берём новость с самым длинным текстом как представителя
        representative = max(group_items, key=lambda x: len(x.get('text', '') or ''))
        representative = dict(representative)

        representative['mention_count'] = len(group_items)
        representative['mention_sources'] = list(set(
            item.get('source_name', '') for item in group_items
            if item.get('source_name')
        ))
        representative['group_ids'] = group_indices

        if len(group_items) > 1:
            representative['similar_headlines'] = [
                item.get('caption', '')
                for item in group_items
                if item.get('caption', '') != representative.get('caption', '')
            ]
        else:
            representative['similar_headlines'] = []

        result.append(representative)

    return result


def _deduplicate_decisions(decisions, approved_ids, grouped_news):
    """
    Постобработка: удаляет дублирующиеся решения LLM по одной теме.
    Если одна тема получила и ДА и НЕТ — оставляет ДА.
    Возвращает (deduped_decisions, updated_approved_ids).
    """
    if len(decisions) <= 1:
        return decisions, approved_ids

    captions = [_normalize_caption(d.get('caption', '')) for d in decisions]

    # Эмбеддинги для семантического сравнения
    embeddings = None
    try:
        from .rag import _get_embeddings_batch, _embeddings_available
        if _embeddings_available():
            embeddings = _get_embeddings_batch(captions)
            if not embeddings or len(embeddings) != len(captions):
                embeddings = None
    except Exception:
        embeddings = None

    n = len(decisions)
    # Для каждого элемента: на кого он «замэплен» (canonical index)
    duplicate_of = {}

    for i in range(n):
        if i in duplicate_of:
            continue
        for j in range(i + 1, n):
            if j in duplicate_of:
                continue

            is_dup = False
            text_sim = SequenceMatcher(None, captions[i], captions[j]).ratio()
            if text_sim >= 0.6:
                is_dup = True
            elif embeddings:
                cos_sim = _cosine_similarity(embeddings[i], embeddings[j])
                if cos_sim >= 0.75:
                    is_dup = True

            if is_dup:
                # Оставляем ДА, удаляем НЕТ (или оставляем первый при одинаковых)
                if decisions[j].get('decision') == 'ДА' and decisions[i].get('decision') != 'ДА':
                    duplicate_of[i] = j
                else:
                    duplicate_of[j] = i

    # Собираем результат, пропуская дубликаты
    deduped = []
    new_approved = set()
    for i, d in enumerate(decisions):
        if i in duplicate_of:
            continue
        deduped.append(d)
        if d.get('decision') == 'ДА':
            new_approved.add(d.get('id', -1))

    return deduped, new_approved


def _get_report_type_prompt(report_type):
    """Возвращает специализированный системный промпт для каждого типа сводки."""
    # Проверяем кастомный промпт из БД (приоритет)
    custom = _get_custom_prompt(report_type)
    if custom:
        return custom
    return _get_builtin_prompt(report_type)


def _get_builtin_prompt(report_type):
    """Возвращает встроенный дефолтный промпт (без учёта кастомных)."""
    if report_type == 'Экономика' or 'Экономическ' in report_type:
        return (
            "Ты — старший аналитик-экономист, готовящий ежедневную экономическую сводку "
            "для руководства. Твоя задача — отобрать новости, значимые для МАКРОЭКОНОМИЧЕСКОЙ "
            "и ФИНАНСОВОЙ повестки Российской Федерации.\n\n"
            "КРИТЕРИИ ВКЛЮЧЕНИЯ (ДА):\n"
            "- Решения ЦБ РФ, изменения ключевой ставки, денежно-кредитная политика\n"
            "- Курс рубля, валютные интервенции, динамика биржевых индексов\n"
            "- Санкции и их влияние на экономику, контрсанкционные меры\n"
            "- Крупные государственные расходы, бюджетная политика (от 1 млрд руб.)\n"
            "- Цены на нефть, газ, ключевые сырьевые товары\n"
            "- Крупные сделки M&A, IPO, банкротства значимых компаний\n"
            "- Макроэкономические показатели: ВВП, инфляция, безработица\n"
            "- Госпрограммы поддержки отраслей экономики\n"
            "- Международные экономические соглашения с участием РФ\n\n"
            "КРИТЕРИИ ИСКЛЮЧЕНИЯ (НЕТ):\n"
            "- Локальные бизнес-новости отдельных компаний без макроэффекта\n"
            "- Маркетинговые акции, распродажи, скидки в ритейле\n"
            "- Персональные финансовые советы, лайфхаки\n"
            "- Криминальные новости без экономического значения\n"
            "- Спортивные, развлекательные новости\n"
            "- Региональные новости без федерального значения\n"
            "- Новости один-в-один дублирующие друг друга\n"
        )
    elif report_type == 'Обзор СМИ' or 'Обзор' in report_type:
        return (
            "Ты — старший аналитик медиамониторинга, готовящий обзор сетевых СМИ "
            "для руководства. Твоя задача — отобрать новости, значимые для ФЕДЕРАЛЬНОЙ "
            "информационной повестки.\n\n"
            "КРИТЕРИИ ВКЛЮЧЕНИЯ (ДА):\n"
            "- Решения и заявления Президента, Правительства, Совета Безопасности\n"
            "- Деятельность силовых структур (ФСБ, МВД, СК, Генпрокуратура)\n"
            "- Военно-промышленный комплекс, оборонные заказы, вооружение\n"
            "- Международные отношения РФ: дипломатия, военное сотрудничество\n"
            "- Ситуация на Украине и приграничных территориях\n"
            "- Санкционная политика западных стран\n"
            "- Кадровые назначения в органах госвласти\n"
            "- Резонансные коррупционные дела\n"
            "- Социальная напряжённость, протесты федерального масштаба\n"
            "- Террористические угрозы, борьба с терроризмом\n"
            "- Крупные промышленные и инфраструктурные проекты\n"
            "- Космическая отрасль, атомная энергетика\n"
            "- Информационное противоборство\n\n"
            "КРИТЕРИИ ИСКЛЮЧЕНИЯ (НЕТ):\n"
            "- Местные/региональные новости без федерального резонанса\n"
            "- Светская хроника, шоу-бизнес, спорт (кроме допинговых скандалов)\n"
            "- Реклама, PR-материалы\n"
            "- Бытовые происшествия без общественного резонанса\n"
            "- Погода (кроме стихийных бедствий)\n"
            "- Новости-дубликаты, повторяющие уже включённые\n"
        )
    elif report_type == 'ЧП' or 'ЧП' in report_type:
        return (
            "Ты — аналитик ситуационного центра, готовящий сводку о чрезвычайных "
            "происшествиях на территории РФ. Твоя задача — отобрать новости о РЕАЛЬНЫХ "
            "инцидентах, имеющих значение для безопасности.\n\n"
            "КРИТЕРИИ ВКЛЮЧЕНИЯ (ДА):\n"
            "- Террористические акты и предотвращённые теракты\n"
            "- Крупные техногенные аварии (промышленность, энергетика, транспорт)\n"
            "- Авиакатастрофы и серьёзные инциденты с ВС\n"
            "- Крупные пожары (лесные, промышленные, жилые с жертвами)\n"
            "- ДТП с массовыми жертвами или резонансные\n"
            "- Происшествия на ж/д, водном транспорте\n"
            "- Инциденты с БПЛА, особенно на приграничных территориях\n"
            "- Паводки, наводнения, стихийные бедствия\n"
            "- Крупные задержания по линии ФСБ, МВД (наркотики, контрабанда, коррупция)\n"
            "- Экологические катастрофы (разливы, выбросы)\n"
            "- Эпидемиологические угрозы\n"
            "- Обстрелы приграничных территорий\n\n"
            "КРИТЕРИИ ИСКЛЮЧЕНИЯ (НЕТ):\n"
            "- Мелкие бытовые происшествия без жертв и разрушений\n"
            "- Единичные уголовные дела без общественного резонанса\n"
            "- Прогнозы и предупреждения (только свершившиеся факты)\n"
            "- Аналитика и комментарии без конкретного происшествия\n"
            "- Исторические справки о прошлых ЧП\n"
            "- Новости-дубликаты\n"
        )
    else:
        return (
            f"Ты — опытный аналитик, готовящий сводку '{report_type}'. "
            "Отбери новости, значимые для федеральной повестки.\n"
        )


def classify_with_ollama(news_batch, report_type, good_examples=None, bad_examples=None,
                         rag_context=None, clean_text=False):
    """
    Доклассификация через LLM (llama-server при LLM_BACKEND='llamacpp', иначе Ollama).
    Принимает батч новостей [{id, caption, text_preview, mention_count?, mention_sources?}].
    rag_context: dict {id: [похожие заголовки из прошлых отчётов]}
    clean_text: если True, LLM также очищает текст новости от мусора.
    """
    # Загружаем примеры из базы знаний
    db_yes, db_no = _load_db_examples(report_type)

    # Приоритет: БД > явно переданные > захардкоженные из конфига
    has_db_examples = bool(db_yes or db_no)

    if good_examples is None and not db_yes:
        if 'Обзор' in report_type or report_type == 'Обзор СМИ':
            good_examples = GOOD_EXAMPLES_SMI
        elif 'ЧП' in report_type:
            good_examples = GOOD_EXAMPLES_CHP
        else:
            good_examples = GOOD_EXAMPLES_ECONOMICS
    if bad_examples is None and not db_no:
        if 'Обзор' in report_type or report_type == 'Обзор СМИ':
            bad_examples = BAD_EXAMPLES_SMI
        elif 'ЧП' in report_type:
            bad_examples = BAD_EXAMPLES_CHP
        else:
            bad_examples = BAD_EXAMPLES_ECONOMICS

    # Специализированный промпт для каждого типа сводки
    role_prompt = _get_report_type_prompt(report_type)

    prompt_text = role_prompt
    prompt_text += (
        "ОБЩИЕ ПРАВИЛА:\n"
        "- Если новость упоминается несколькими источниками — это повышает её значимость.\n"
        "- Если указаны ПОХОЖИЕ НОВОСТИ ИЗ ПРОШЛЫХ СВОДОК с высоким баллом схожести (>0.7) — "
        "значит такие темы ранее включались, это ПОДДЕРЖИВАЕТ включение.\n"
        "- Если ПОХОЖИХ НЕТ — это НЕ значит что новость неважна. Это новая тема, оцени по существу.\n"
        "- Балл схожести 0.5-0.7 = частичное совпадение темы, >0.7 = очень похожая тема.\n\n"
        "Проанализируй каждую новость и прими решение: ДА (включить) или НЕТ (исключить).\n"
        "Верни ответ СТРОГО в виде JSON-массива без каких-либо пояснений. "
        "Каждый элемент: {{\"id\": число, \"decision\": \"ДА\" или \"НЕТ\", \"reasoning\": \"краткое пояснение\"}}."
        "\n\nПРИМЕРЫ ВАЖНЫХ:\n"
    )

    # Примеры из БД
    if db_yes:
        for ex in db_yes:
            r = ex.reasoning or 'Подходит для сводки'
            prompt_text += f"- '{ex.caption}' -> ДА. {r}\n"
    elif good_examples:
        for ex in good_examples:
            r = json.loads(ex['json_reasoning'])['reasoning']
            prompt_text += f"- '{ex['caption']}' -> ДА. {r}\n"

    prompt_text += "\nПРИМЕРЫ НЕВАЖНЫХ:\n"
    if db_no:
        for ex in db_no:
            r = ex.reasoning or 'Не подходит для сводки'
            prompt_text += f"- '{ex.caption}' -> НЕТ. {r}\n"
    elif bad_examples:
        for ex in bad_examples:
            r = json.loads(ex['json_reasoning'])['reasoning']
            prompt_text += f"- '{ex['caption']}' -> НЕТ. {r}\n"

    if has_db_examples:
        prompt_text += f"\n(Примеры из базы знаний: {len(db_yes)} ДА, {len(db_no)} НЕТ)\n"

    prompt_text += "\nПРОАНАЛИЗИРУЙ СЛЕДУЮЩИЕ НОВОСТИ:\n"
    for item in news_batch:
        text_short = (item.get('text_preview') or item.get('text', ''))[:800]
        mention_count = item.get('mention_count', 1)
        mention_sources = item.get('mention_sources', [])

        line = f"- id={item['id']}: \"{item.get('caption', '')}\" | {text_short}"

        # Добавляем информацию об упоминаемости
        if mention_count > 1:
            sources_str = ', '.join(mention_sources[:5])
            line += f" [📊 Упоминается: {mention_count} раз, источники: {sources_str}]"

        # Добавляем RAG-контекст (с баллами схожести)
        item_id = item['id']
        if rag_context and item_id in rag_context and rag_context[item_id]:
            rag_items = rag_context[item_id][:5]
            rag_str = '; '.join(
                f"«{r['headline'][:80]}» (сх.={r['similarity']}, {r['report_date']}, рубрика: {r['rubric']})"
                for r in rag_items
            )
            line += f" [📁 Похожее в прошлых сводках: {rag_str}]"
        elif rag_context is not None:
            line += " [📁 Похожих тем в прошлых сводках НЕ найдено — новая тема]"

        prompt_text += line + "\n"

    prompt_text += "\nОТВЕТ (ТОЛЬКО JSON-МАССИВ, без markdown):"

    # JSON Schema для structured output
    response_format = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "decision": {"type": "string", "enum": ["ДА", "НЕТ"]},
                "reasoning": {"type": "string"}
            },
            "required": ["id", "decision", "reasoning"]
        }
    }

    try:
        t0 = time.time()
        content, resp = _call_llm(
            prompt_text, stage='classify', timeout=_get_timeout('llm_classify'),
            temperature=0.1, schema=response_format, max_tokens=2048,
        )
        _log_llm_timing('classify', resp, t0)
        parsed = _repair_json(content)
        if parsed is None:
            print(f"LLM error: не удалось распарсить JSON из ответа LLM (длина={len(content)})")
        return parsed
    except Exception as e:
        print(f"LLM error: {e}")
        traceback.print_exc()
        return None


def deduplicate_headlines_with_llm(classified_news):
    """
    Отправляет заголовки каждой рубрики в LLM для удаления дублирующихся новостей.
    Работает по рубрикам: в пределах каждой рубрики LLM определяет,
    какие заголовки описывают одно и то же событие, и оставляет только уникальные.
    Возвращает очищенный classified_news.
    """
    if not classified_news:
        return classified_news

    result = {}
    for rubric, items in classified_news.items():
        if len(items) <= 1:
            result[rubric] = items
            continue

        # Формируем список заголовков с индексами
        headlines = []
        for idx, item in enumerate(items):
            title = item.get('title', '') if isinstance(item, dict) else item[0]
            headlines.append({"id": idx, "title": title})

        prompt_text = (
            "Ты — редактор информационной сводки. Перед тобой список заголовков новостей "
            "из одной рубрики. Некоторые новости описывают ОДНО И ТО ЖЕ событие, "
            "но разными словами или с разных ракурсов.\n\n"
            "ЗАДАЧА: Определи дублирующиеся новости и верни список ID тех, которые нужно ОСТАВИТЬ. "
            "Из группы дублей оставь ОДНУ — с самым информативным заголовком.\n\n"
            "ПРАВИЛА:\n"
            "- Дублями считаются новости об одном и том же событии/факте\n"
            "- НЕ считай дублями новости на похожую тему, но о РАЗНЫХ событиях/фактах\n"
            "- Если сомневаешься — оставь обе\n\n"
            "ЗАГОЛОВКИ:\n"
        )
        for h in headlines:
            prompt_text += f"  id={h['id']}: {h['title']}\n"

        prompt_text += (
            "\nВерни ТОЛЬКО JSON-массив ID новостей, которые нужно ОСТАВИТЬ. "
            "Например: [0, 2, 3, 5]\n"
            "ОТВЕТ (ТОЛЬКО JSON-МАССИВ):"
        )

        try:
            t0 = time.time()
            content, resp = _call_llm(
                prompt_text, stage='dedup', timeout=_get_timeout('llm_dedup'),
                temperature=0.1,
                schema={"type": "array", "items": {"type": "integer"}},
                max_tokens=512,
            )
            _log_llm_timing('dedup', resp, t0)
            parsed = _repair_json(content)
            if parsed is None:
                print(f"LLM dedup: не удалось распарсить JSON для рубрики '{rubric}'")
                result[rubric] = items
                continue
            keep_ids = set(parsed)
            # Фильтруем: оставляем только те, что LLM одобрила
            filtered = [item for idx, item in enumerate(items) if idx in keep_ids]
            # Если LLM убрала всё — оставляем как было (защита)
            result[rubric] = filtered if filtered else items
        except Exception as e:
            print(f"LLM dedup error for rubric '{rubric}': {e}")
            result[rubric] = items

    return result


def generate_executive_summary(classified_news, report_type, rag_context=None):
    """
    Генерирует краткое экспертное резюме по всем новостям отчёта через LLM.
    Включает ключевые события, на что обратить внимание, и экспертный
    комментарий на основе RAG-контекста (похожие темы из прошлых сводок).
    """
    # Собираем заголовки и краткие тексты по рубрикам
    news_summary_parts = []
    for rubric, items in classified_news.items():
        if not items:
            continue
        headlines = []
        for item in items:
            title = item.get('title', '') if isinstance(item, dict) else (item[0] if item else '')
            headlines.append(title)
        news_summary_parts.append(f"Рубрика «{rubric}» ({len(items)} новостей):\n" +
                                  '\n'.join(f'  - {h}' for h in headlines))

    if not news_summary_parts:
        return None

    news_block = '\n\n'.join(news_summary_parts)

    # RAG-контекст: похожие темы из прошлых сводок
    rag_block = ''
    if rag_context:
        rag_items = []
        for idx, matches in rag_context.items():
            for m in matches[:2]:
                rag_items.append(
                    f"  - «{m['headline'][:100]}» (схожесть: {m['similarity']}, "
                    f"дата: {m['report_date']}, рубрика: {m['rubric']})"
                )
        if rag_items:
            rag_block = (
                "\n\nИНФОРМАЦИЯ ИЗ ПРОШЛЫХ СВОДОК (для экспертного анализа):\n" +
                '\n'.join(rag_items[:20])
            )

    prompt = (
        "Ты — аналитик информационной сводки. Напиши КРАТКОЕ РЕЗЮМЕ для руководства.\n\n"
        f"ТИП СВОДКИ: {report_type}\n\n"
        "ТРЕБОВАНИЯ К РЕЗЮМЕ:\n"
        "1. КЛЮЧЕВЫЕ СОБЫТИЯ (3-7 пунктов): самые важные новости дня, коротко суть\n"
        "2. НА ЧТО ОБРАТИТЬ ВНИМАНИЕ (2-4 пункта): тенденции, риски, возможности\n"
        "3. ЭКСПЕРТНЫЙ КОММЕНТАРИЙ (1-2 абзаца): общая оценка информационного фона, "
        "сравнение с предыдущими периодами (если есть данные из прошлых сводок)\n\n"
        "ПРАВИЛА:\n"
        "- Пиши по-русски, деловым стилем\n"
        "- Без вводных фраз вроде «В данном отчёте…»\n"
        "- Каждый пункт — 1-2 предложения\n"
        "- Используй маркеры • для списков\n"
        "- Не выдумывай факты, только по предоставленным данным\n"
        "- Общий объём: 200-400 слов\n\n"
        f"НОВОСТИ ДЛЯ АНАЛИЗА:\n{news_block[:6000]}"
        f"{rag_block}\n\n"
        "Верни ТОЛЬКО JSON-объект {\"summary\": \"текст резюме\"} без markdown:"
    )

    summary_schema = {
        "type": "object",
        "properties": {"summary": {"type": "string"}},
        "required": ["summary"],
    }

    try:
        t0 = time.time()
        content, resp = _call_llm(
            prompt, stage='summary', timeout=_get_timeout('llm_summary'),
            temperature=0.3, max_tokens=2000, num_ctx=LLM_CTX_SUMMARY,
            schema=summary_schema,
        )
        _log_llm_timing('summary', resp, t0)
        parsed = _repair_json(content)
        if isinstance(parsed, dict):
            summary = (parsed.get('summary') or '').strip()
        else:
            summary = content.strip()
        if len(summary) < 50:
            return None
        return summary
    except Exception as e:
        logger.warning('Не удалось сгенерировать резюме: %s', e)
        return None


def clean_news_text_with_llm(text, caption=''):
    """
    Очищает текст новости через LLM:
    - Убирает упоминания источников («по данным РИА Новости», «как пишет ТАСС» и т.д.)
    - Удаляет рекламный/редакционный мусор (подписки, ссылки, призывы к действию)
    - Убирает нерелевантные вставки (описания фото, подписи, теги)
    - Оставляет только суть новости
    """
    if not text or len(text.strip()) < 50:
        return text

    prompt_text = (
        "Ты — редактор информационной сводки. Очисти текст новости от всего лишнего.\n\n"
        "УБЕРИ:\n"
        "- Упоминания источников в тексте: «по данным ТАСС», «как сообщает РИА Новости», "
        "«пишет газета», «по информации источника», «сообщил корреспондент» и т.п.\n"
        "- Рекламные и редакционные вставки: «подписывайтесь», «читайте также», "
        "«ранее мы сообщали», «напомним», «следите за новостями»\n"
        "- Описания фотографий и видео: «на фото», «фото:», «видео:», «иллюстрация»\n"
        "- Теги, хэштеги, ссылки на другие материалы\n"
        "- Повторяющиеся фразы и заголовки внутри текста\n"
        "- Любой текст, не относящийся непосредственно к содержанию новости\n\n"
        "СОХРАНИ:\n"
        "- Фактическую информацию (кто, что, где, когда)\n"
        "- Цитаты должностных лиц (но без «сообщил журналистам»)\n"
        "- Цифры, даты, названия организаций\n"
        "- Логическую структуру текста\n\n"
        "ПРАВИЛА:\n"
        "- НЕ переписывай текст, НЕ добавляй новую информацию\n"
        "- НЕ меняй стиль, только убирай лишнее\n"
        "- Если текст уже чистый — верни его без изменений\n"
        "- Верни JSON с полем \"cleaned_text\" содержащим очищенный текст\n\n"
        f"ЗАГОЛОВОК: {caption}\n\n"
        f"ТЕКСТ ДЛЯ ОЧИСТКИ:\n{text[:3000]}\n\n"
        "ОТВЕТ (JSON):"
    )

    response_format = {
        "type": "object",
        "properties": {
            "cleaned_text": {"type": "string"}
        },
        "required": ["cleaned_text"]
    }

    clean_timeout = _get_timeout('llm_clean')
    for attempt, timeout in enumerate([clean_timeout, clean_timeout + 120], start=1):
        try:
            t0 = time.time()
            content, resp = _call_llm(
                prompt_text, stage='clean', timeout=timeout,
                temperature=0.1, schema=response_format, max_tokens=4096,
            )
            _log_llm_timing('clean', resp, t0)
            parsed = _repair_json(content)
            if parsed and isinstance(parsed, dict) and 'cleaned_text' in parsed:
                cleaned = parsed['cleaned_text'].strip()
            else:
                cleaned = content.strip()
            # Если LLM вернул слишком короткий текст — вернём оригинал
            if len(cleaned) < len(text) * 0.2:
                return text
            return cleaned
        except http_requests.exceptions.Timeout:
            print(f"LLM text clean timeout (попытка {attempt}, timeout={timeout}s)")
            if attempt >= 2:
                return text
        except Exception as e:
            print(f"LLM text clean error: {e}")
            return text
    return text


def run_full_pipeline(news_items, report_type, progress_callback=None,
                      ml_threshold=0.75, group_threshold=0.55, rag_threshold=0.5,
                      skip_grouping=False, clean_text=False):
    """
    Полный pipeline классификации:
      1) ML-фильтр с настраиваемым порогом
      2) Группировка похожих новостей (можно пропустить)
      3) LLM-доклассификация через Ollama + RAG
      4) Рубрикация
      5) (опционально) Очистка текстов через LLM
    progress_callback(stage, progress_pct, message) — для отслеживания прогресса.
    """
    if progress_callback is None:
        progress_callback = lambda *a: None

    # ── Этап 1: ML-фильтр ──
    progress_callback(1, 0, f'ML-фильтр: обработка {len(news_items)} новостей (порог {int(ml_threshold*100)}%)…')

    try:
        stage1_results = classify_news_stage1(news_items, report_type, threshold=ml_threshold)
    except Exception as e:
        progress_callback(1, 100, f'Ошибка ML: {e}')
        raise

    ml_rejected_count = len(news_items) - len(stage1_results)
    logger.info('═══ ML-фильтр: пропущено %d, отсеяно %d из %d (порог %d%%) ═══',
                len(stage1_results), ml_rejected_count, len(news_items), int(ml_threshold * 100))
    progress_callback(1, 100, f'ML-фильтр: {len(stage1_results)} из {len(news_items)} прошли порог {int(ml_threshold*100)}%')

    if not stage1_results:
        progress_callback(2, 100, 'Нет новостей после ML-фильтра')
        progress_callback(3, 100, 'Пропущено')
        progress_callback(4, 100, 'Пропущено')
        return {
            'stage1_count': 0,
            'stage2_grouped': 0,
            'stage3_count': 0,
            'final_news': [],
            'classified_news': {},
            'llm_decisions': [],
            'groups': [],
        }

    # ── Этап 2: Группировка похожих новостей ──
    progress_callback(2, 0, f'Группировка: анализ {len(stage1_results)} новостей…')

    if skip_grouping:
        grouped_news = stage1_results
        duplicates_removed = 0
        for item in grouped_news:
            item['mention_count'] = 1
            item['mention_sources'] = [item.get('source_name', '')]
            item['similar_headlines'] = []
            item['group_ids'] = []
        progress_callback(2, 100, 'Группировка: пропущена (по запросу)')
    else:
        grouped_news = group_similar_news(stage1_results, threshold=group_threshold)
        duplicates_removed = len(stage1_results) - len(grouped_news)
        progress_callback(2, 100,
            f'Группировка: {len(grouped_news)} уникальных событий '
            f'(объединено {duplicates_removed} дубликатов)')

    # Собираем информацию о группах для UI
    groups_info = []
    for item in grouped_news:
        if item.get('mention_count', 1) > 1:
            groups_info.append({
                'caption': item.get('caption', ''),
                'mention_count': item['mention_count'],
                'mention_sources': item['mention_sources'],
                'similar_headlines': item.get('similar_headlines', []),
            })

    # ── Этап 3: LLM-доклассификация + RAG ──
    backend_label = (
        f"llama-server ({LLAMA_SERVER_MODEL})" if LLM_BACKEND == 'llamacpp'
        else f"Ollama ({OLLAMA_MODEL})"
    )
    progress_callback(3, 0, f'LLM-анализ: {len(grouped_news)} новостей через {backend_label}…')

    # RAG: ищем похожие из прошлых отчётов
    rag_context = {}
    try:
        from .rag import find_similar_from_reports
        progress_callback(3, 5, 'RAG: поиск похожих в прошлых сводках…')
        for idx, item in enumerate(grouped_news):
            caption = item.get('caption', '')
            if caption:
                similar = find_similar_from_reports(
                    caption, report_type, top_n=5, threshold=rag_threshold
                )
                if similar:
                    rag_context[idx] = similar
    except Exception as e:
        print(f"RAG поиск не удался (не критично): {e}")

    batch_size = LLM_BATCH_SIZE
    all_llm_decisions = []
    approved_ids = set()
    llm_failed = False

    for i in range(0, len(grouped_news), batch_size):
        batch = grouped_news[i:i + batch_size]
        batch_for_llm = [
            {
                "id": j,
                "caption": item.get('caption', ''),
                "text_preview": (item.get('text', '') or '')[:800],
                "mention_count": item.get('mention_count', 1),
                "mention_sources": item.get('mention_sources', []),
            }
            for j, item in enumerate(batch, start=i)
        ]

        pct = int(10 + (i / len(grouped_news)) * 90)
        progress_callback(3, pct, f'LLM: обработано {i}/{len(grouped_news)}…')

        results = classify_with_ollama(batch_for_llm, report_type, rag_context=rag_context)
        if results is None:
            llm_failed = True
            progress_callback(3, pct, 'LLM недоступен — используем только ML-результаты')
            break

        # Обогащаем решения LLM данными из оригинальных новостей
        for res in results:
            try:
                idx = int(res.get('id', -1))
            except (ValueError, TypeError):
                idx = -1
            if 0 <= idx < len(grouped_news):
                orig = grouped_news[idx]
                res['caption'] = orig.get('caption', '')
                res['text_preview'] = (orig.get('text', '') or '')[:800]
                res['source_name'] = orig.get('source_name', '')
                res['mention_count'] = orig.get('mention_count', 1)
                res['mention_sources'] = orig.get('mention_sources', [])
                res['similar_headlines'] = orig.get('similar_headlines', [])
                # RAG info
                if idx in rag_context:
                    res['rag_matches'] = rag_context[idx]

        # ── Логируем каждое решение LLM ──
        for res in results:
            decision = res.get('decision', '?')
            caption = res.get('caption', '(без заголовка)')
            reasoning = res.get('reasoning', '')
            src = res.get('source_name', '')
            if decision == 'НЕТ':
                logger.info('[LLM ОТКЛОНЕНО] "%s" | источник: %s | причина: %s',
                            caption, src, reasoning)
            else:
                logger.info('[LLM ОДОБРЕНО]  "%s" | источник: %s | причина: %s',
                            caption, src, reasoning)

        all_llm_decisions.extend(results)
        for res in results:
            if res.get('decision') == 'ДА':
                approved_ids.add(res['id'])

    # Дедупликация решений LLM: убираем повторные решения по одной теме
    if not llm_failed and len(all_llm_decisions) > 1:
        all_llm_decisions, approved_ids = _deduplicate_decisions(
            all_llm_decisions, approved_ids, grouped_news
        )

    if llm_failed:
        final_news = grouped_news
        approved_ids = set(range(len(grouped_news)))
        logger.warning('LLM недоступен — все %d новостей пропущены без фильтрации', len(grouped_news))
    else:
        final_news = [item for i, item in enumerate(grouped_news) if i in approved_ids]
        rejected = [item for i, item in enumerate(grouped_news) if i not in approved_ids]
        logger.info('═══ ИТОГО LLM: одобрено %d, отклонено %d из %d ═══',
                    len(final_news), len(rejected), len(grouped_news))
        if rejected:
            logger.info('── Отклонённые новости ──')
            for item in rejected:
                logger.info('  ✗ "%s" [%s]', item.get('caption', '?'), item.get('source_name', '?'))

    progress_callback(3, 100, f'LLM: одобрено {len(final_news)} из {len(grouped_news)} новостей')

    # ── Этап 4: Рубрикация ──
    progress_callback(4, 0, f'Рубрикация {len(final_news)} новостей…')

    classified_news = {}
    if final_news:
        try:
            classified_raw = classify_news_for_report(final_news, report_type)
            for rubric, items in classified_raw.items():
                classified_news[rubric] = [
                    {"title": t, "text": tx, "source": s, "pdate": p}
                    for t, tx, s, p in items
                ]
        except Exception as e:
            progress_callback(4, 50, f'Ошибка рубрикации: {e}')
            classified_news = {"Без рубрики": [
                {"title": item.get('caption', ''), "text": item.get('text', ''),
                 "source": item.get('source_name', ''), "pdate": item.get('pub_date', '')}
                for item in final_news
            ]}

    logger.info('═══ Рубрикация: %d рубрик ═══', len(classified_news))
    for rubric, items in classified_news.items():
        logger.info('  Рубрика "%s": %d новостей', rubric, len(items))
    progress_callback(4, 100, f'Рубрикация завершена: {len(classified_news)} рубрик')

    # ── Этап 4.5: LLM-дедупликация заголовков в рубриках ──
    if classified_news:
        total_before = sum(len(items) for items in classified_news.values())
        progress_callback(4, 100, f'Дедупликация заголовков: {total_before} новостей…')
        classified_news = deduplicate_headlines_with_llm(classified_news)
        total_after = sum(len(items) for items in classified_news.values())
        dedup_removed = total_before - total_after
        if dedup_removed > 0:
            logger.info('═══ Дедупликация заголовков: убрано %d дублей, осталось %d ═══', dedup_removed, total_after)
            progress_callback(4, 100, f'Дедупликация: убрано {dedup_removed} дублей, осталось {total_after}')
        else:
            logger.info('Дедупликация заголовков: дубли не найдены')
            progress_callback(4, 100, 'Дедупликация: дубли не найдены')

    # ── Этап 5 (опционально): Очистка текстов через LLM ──
    texts_cleaned = 0
    if clean_text and classified_news:
        total_items = sum(len(items) for items in classified_news.values())
        progress_callback(4, 100, f'Очистка текстов: {total_items} новостей через LLM…')
        processed = 0
        for rubric, items in classified_news.items():
            for item in items:
                original_text = item.get('text', '')
                if original_text and len(original_text.strip()) > 50:
                    cleaned = clean_news_text_with_llm(original_text, item.get('title', ''))
                    if cleaned != original_text:
                        item['text'] = cleaned
                        texts_cleaned += 1
                        title = item.get('title', '(без заголовка)')
                        diff_chars = len(original_text) - len(cleaned)
                        logger.info('[ОЧИСТКА] "%s" | убрано %d символов (было %d → стало %d)',
                                    title, diff_chars, len(original_text), len(cleaned))
                processed += 1
                pct = int((processed / total_items) * 100) if total_items > 0 else 100
                if processed % 3 == 0 or processed == total_items:
                    progress_callback(4, pct, f'Очистка текстов: {processed}/{total_items}…')

        # Также очищаем тексты в final_news
        if texts_cleaned > 0:
            for item in final_news:
                original_text = item.get('text', '')
                if original_text and len(original_text.strip()) > 50:
                    item['text'] = clean_news_text_with_llm(original_text, item.get('caption', ''))

        progress_callback(4, 100, f'Очистка завершена: {texts_cleaned} текстов отредактировано')

    # ── Этап 6: Генерация экспертного резюме ──
    executive_summary = None
    if classified_news:
        progress_callback(4, 100, 'Генерация экспертного резюме…')
        try:
            executive_summary = generate_executive_summary(
                classified_news, report_type, rag_context=rag_context
            )
            if executive_summary:
                logger.info('═══ Экспертное резюме сгенерировано (%d символов) ═══', len(executive_summary))
            else:
                logger.info('Резюме не сгенерировано (LLM вернул пустой ответ)')
        except Exception as e:
            logger.warning('Ошибка генерации резюме: %s', e)

    return {
        'stage1_count': len(stage1_results),
        'stage2_grouped': len(grouped_news),
        'stage2_duplicates': duplicates_removed,
        'stage3_count': len(final_news),
        'final_news': final_news,
        'classified_news': classified_news,
        'llm_decisions': all_llm_decisions,
        'llm_failed': llm_failed,
        'groups': groups_info,
        'texts_cleaned': texts_cleaned,
        'executive_summary': executive_summary,
    }
