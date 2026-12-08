/**
 * GeNA 2.0 — Frontend JavaScript
 * Вся интерактивность: загрузка новостей, поиск, фильтры, сводка, отчёты, экспорт.
 */

// ═══ Состояние приложения ═══════════════════════════════════════
const state = {
    news: [],           // Загруженные новости
    summary: [],        // Новости в сводке
    selectedNews: new Set(), // Индексы отмеченных в ленте
    selectedSummary: new Set(), // Индексы отмеченных в сводке
    currentView: 'feed',
};

// ═══ DOM References ═════════════════════════════════════════════
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const DOM = {
    startDate: $('#startDate'),
    endDate: $('#endDate'),
    searchInput: $('#searchInput'),
    newsFeed: $('#newsFeed'),
    summaryFeed: $('#summaryFeed'),
    newsCount: $('#newsCount'),
    summaryCount: $('#summaryCount'),
    loadingOverlay: $('#loadingOverlay'),
    statTotal: $('#statTotal'),
    statSummary: $('#statSummary'),
    statReports: $('#statReports'),
    topSources: $('#topSources'),
    thresholdSlider: $('#thresholdSlider'),
    thresholdVal: $('#thresholdVal'),
    modalOverlay: $('#modalOverlay'),
    modalTitle: $('#modalTitle'),
    modalSource: $('#modalSource'),
    modalDate: $('#modalDate'),
    modalBody: $('#modalBody'),
    filterModalOverlay: $('#filterModalOverlay'),
    reportsList: $('#reportsList'),
};

// ═══ Инициализация ══════════════════════════════════════════════
document.addEventListener('DOMContentLoaded', () => {
    initDates();
    bindEvents();
    loadTheme();
});

function initDates() {
    const now = new Date();
    const todayStart = new Date(now);
    todayStart.setHours(0, 0, 0, 0);
    DOM.startDate.value = toLocalISOString(todayStart);
    DOM.endDate.value = toLocalISOString(now);
}

function toLocalISOString(date) {
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// ═══ Привязка событий ═══════════════════════════════════════════
function bindEvents() {
    // Навигация
    $$('.nav-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            switchView(item.dataset.view);
        });
    });

    // Загрузка новостей
    $('#btnLoadNews').addEventListener('click', loadNews);

    // Поиск
    DOM.searchInput.addEventListener('input', debounce(filterBySearch, 300));

    // Выбрать / Снять все
    $('#btnSelectAll').addEventListener('click', () => toggleAllNews(true));
    $('#btnDeselectAll').addEventListener('click', () => toggleAllNews(false));

    // Добавить в сводку
    $('#btnAddToSummary').addEventListener('click', addToSummary);

    // Сводка — действия
    $('#btnRemoveFromSummary').addEventListener('click', removeFromSummary);
    $('#btnExportDocx').addEventListener('click', exportDocx);
    $('#btnClassifySummary').addEventListener('click', classifyNews);

    // Отчёты
    $('#btnCreateReport').addEventListener('click', createReport);

    // Порог
    DOM.thresholdSlider.addEventListener('input', () => {
        DOM.thresholdVal.textContent = DOM.thresholdSlider.value;
    });

    // Модальное окно
    $('#modalClose').addEventListener('click', closeModal);
    DOM.modalOverlay.addEventListener('click', (e) => {
        if (e.target === DOM.modalOverlay) closeModal();
    });

    // Фильтры
    $('#btnCreateFilter').addEventListener('click', () => {
        DOM.filterModalOverlay.style.display = 'flex';
    });
    $('#filterModalClose').addEventListener('click', () => {
        DOM.filterModalOverlay.style.display = 'none';
    });
    DOM.filterModalOverlay.addEventListener('click', (e) => {
        if (e.target === DOM.filterModalOverlay) DOM.filterModalOverlay.style.display = 'none';
    });
    $('#btnSaveFilter').addEventListener('click', saveFilter);
    $('#btnDeleteFilter').addEventListener('click', deleteFilter);
    $('#filterSelect').addEventListener('change', applyFilter);

    // Тема
    $('#btnToggleTheme').addEventListener('click', toggleTheme);

    // Горячие клавиши
    document.addEventListener('keydown', (e) => {
        if (e.key === 'F5') { e.preventDefault(); loadNews(); }
        if (e.key === 'F4') { e.preventDefault(); classifyNews(); }
        if (e.key === '/' && !['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) {
            e.preventDefault();
            DOM.searchInput.focus();
        }
        if (e.key === 'Escape') closeModal();
        if (e.ctrlKey && e.key === 'a' && !['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) {
            e.preventDefault();
            toggleAllNews(true);
        }
    });

    // Классификация (отдельная вкладка)
    $('#btnRunClassify').addEventListener('click', classifyNews);
}

// ═══ Навигация ══════════════════════════════════════════════════
function switchView(view) {
    state.currentView = view;
    // Убираем active со всех
    $$('.nav-item').forEach(n => n.classList.remove('active'));
    $$(`.nav-item[data-view="${view}"]`).forEach(n => n.classList.add('active'));

    // Скрываем все view
    $$('.view-container').forEach(v => v.style.display = 'none');

    const viewMap = {
        feed: '#viewFeed',
        summary: '#viewSummary',
        reports: '#viewReports',
        classify: '#viewClassify',
    };

    const target = $(viewMap[view]);
    if (target) target.style.display = 'block';

    // Показывать/скрывать header элементы
    const headerActions = $('.header-actions');
    const searchBar = $('.search-bar');
    if (view === 'feed') {
        headerActions.style.display = 'flex';
        searchBar.style.display = 'block';
    } else {
        headerActions.style.display = 'none';
        searchBar.style.display = view === 'summary' ? 'block' : 'none';
    }
}

// ═══ Загрузка новостей ══════════════════════════════════════════
async function loadNews() {
    const start = DOM.startDate.value;
    const end = DOM.endDate.value;

    if (!start || !end) {
        showToast('Укажите период', 'warning');
        return;
    }

    // Формат для API
    const startStr = start.replace('T', ' ') + ':00';
    const endStr = end.replace('T', ' ') + ':00';

    // Собираем выбранные источники
    const checkedSources = [];
    $$('.source-cb:checked').forEach(cb => checkedSources.push(parseInt(cb.value)));

    DOM.loadingOverlay.style.display = 'flex';
    DOM.newsFeed.innerHTML = '';

    try {
        let url = `/api/news?start=${encodeURIComponent(startStr)}&end=${encodeURIComponent(endStr)}`;
        checkedSources.forEach(s => url += `&sources[]=${s}`);

        const resp = await fetch(url);
        const data = await resp.json();

        if (data.error) {
            showToast(data.error, 'error');
            return;
        }

        state.news = data.news;
        state.selectedNews.clear();
        renderNewsFeed();
        updateStats();
        showToast(`Загружено ${data.count} новостей`, 'success');
    } catch (e) {
        showToast('Ошибка загрузки: ' + e.message, 'error');
    } finally {
        DOM.loadingOverlay.style.display = 'none';
    }
}

// ═══ Рендер ленты новостей ══════════════════════════════════════
function renderNewsFeed() {
    if (state.news.length === 0) {
        DOM.newsFeed.innerHTML = `
            <div class="empty-state">
                <i class="fa-solid fa-inbox"></i>
                <p>Нет новостей за выбранный период</p>
            </div>`;
        DOM.newsCount.textContent = 'Новостей: 0';
        return;
    }

    let html = '';
    state.news.forEach((item, idx) => {
        const checked = state.selectedNews.has(idx) ? 'checked' : '';
        html += createNewsCardHTML(item, idx, checked, 'feed');
    });
    DOM.newsFeed.innerHTML = html;
    DOM.newsCount.textContent = `Новостей: ${state.news.length}`;

    // Bind checkbox events
    DOM.newsFeed.querySelectorAll('.news-card-checkbox input').forEach(cb => {
        cb.addEventListener('change', (e) => {
            const idx = parseInt(e.target.dataset.idx);
            e.target.checked ? state.selectedNews.add(idx) : state.selectedNews.delete(idx);
            e.stopPropagation();
        });
    });

    // Bind card click (open modal)
    DOM.newsFeed.querySelectorAll('.news-card-body').forEach(body => {
        body.addEventListener('click', () => {
            const idx = parseInt(body.dataset.idx);
            openNewsModal(state.news[idx]);
        });
    });
}

function createNewsCardHTML(item, idx, checked, context) {
    const preview = item.text_preview || (item.text ? item.text.substring(0, 300) + '…' : '');
    return `
    <div class="news-card" data-idx="${idx}">
        <div class="news-card-checkbox">
            <input type="checkbox" data-idx="${idx}" data-context="${context}" ${checked}>
        </div>
        <div class="news-card-body" data-idx="${idx}">
            <div class="news-card-header">
                <span class="news-source">${escapeHtml(item.source_name || '')}</span>
                <span class="news-dot">·</span>
                <span class="news-date">${escapeHtml(item.pub_date || '')}</span>
            </div>
            <div class="news-caption">${escapeHtml(item.caption || '')}</div>
            <div class="news-text-preview">${escapeHtml(preview)}</div>
            <div class="news-card-actions">
                <button class="card-action" onclick="openNewsModal(${context === 'feed' ? 'state.news' : 'state.summary'}[${idx}]); event.stopPropagation();">
                    <i class="fa-regular fa-eye"></i> Читать
                </button>
                ${context === 'feed' ? `
                <button class="card-action" onclick="addSingleToSummary(${idx}); event.stopPropagation();">
                    <i class="fa-solid fa-plus"></i> В сводку
                </button>` : `
                <button class="card-action action-danger" onclick="removeSingleFromSummary(${idx}); event.stopPropagation();">
                    <i class="fa-solid fa-trash"></i> Убрать
                </button>`}
            </div>
        </div>
    </div>`;
}

// ═══ Сводка ═════════════════════════════════════════════════════
function renderSummaryFeed() {
    if (state.summary.length === 0) {
        DOM.summaryFeed.innerHTML = `
            <div class="empty-state">
                <i class="fa-solid fa-inbox"></i>
                <p>Добавьте новости из ленты</p>
            </div>`;
        DOM.summaryCount.textContent = 'Новостей в сводке: 0';
        return;
    }

    let html = '';
    state.summary.forEach((item, idx) => {
        const checked = state.selectedSummary.has(idx) ? 'checked' : '';
        html += createNewsCardHTML(item, idx, checked, 'summary');
    });
    DOM.summaryFeed.innerHTML = html;
    DOM.summaryCount.textContent = `Новостей в сводке: ${state.summary.length}`;

    // Bind checkbox events
    DOM.summaryFeed.querySelectorAll('.news-card-checkbox input').forEach(cb => {
        cb.addEventListener('change', (e) => {
            const idx = parseInt(e.target.dataset.idx);
            e.target.checked ? state.selectedSummary.add(idx) : state.selectedSummary.delete(idx);
            e.stopPropagation();
        });
    });

    DOM.summaryFeed.querySelectorAll('.news-card-body').forEach(body => {
        body.addEventListener('click', () => {
            const idx = parseInt(body.dataset.idx);
            openNewsModal(state.summary[idx]);
        });
    });

    updateStats();
}

function addToSummary() {
    if (state.selectedNews.size === 0) {
        showToast('Выберите новости для добавления', 'warning');
        return;
    }
    const existing = new Set(state.summary.map(s => s.caption + s.pub_date));
    let added = 0;
    state.selectedNews.forEach(idx => {
        const item = state.news[idx];
        const key = item.caption + item.pub_date;
        if (!existing.has(key)) {
            state.summary.push({...item});
            existing.add(key);
            added++;
        }
    });
    state.selectedNews.clear();
    renderNewsFeed();
    renderSummaryFeed();
    showToast(`Добавлено ${added} новостей в сводку`, 'success');
}

function addSingleToSummary(idx) {
    const item = state.news[idx];
    const key = item.caption + item.pub_date;
    const existing = new Set(state.summary.map(s => s.caption + s.pub_date));
    if (!existing.has(key)) {
        state.summary.push({...item});
        renderSummaryFeed();
        showToast('Добавлено в сводку', 'success');
    } else {
        showToast('Уже в сводке', 'warning');
    }
}

function removeFromSummary() {
    if (state.selectedSummary.size === 0) {
        showToast('Выберите новости для удаления', 'warning');
        return;
    }
    state.summary = state.summary.filter((_, idx) => !state.selectedSummary.has(idx));
    state.selectedSummary.clear();
    renderSummaryFeed();
    showToast('Удалено из сводки', 'success');
}

function removeSingleFromSummary(idx) {
    state.summary.splice(idx, 1);
    state.selectedSummary.clear();
    renderSummaryFeed();
}

// ═══ Поиск ══════════════════════════════════════════════════════
function filterBySearch() {
    const q = DOM.searchInput.value.toLowerCase().trim();
    const cards = DOM.newsFeed.querySelectorAll('.news-card');
    let visible = 0;
    cards.forEach(card => {
        const idx = parseInt(card.dataset.idx);
        const item = state.news[idx];
        if (!q || (item.caption || '').toLowerCase().includes(q) || (item.text || '').toLowerCase().includes(q)) {
            card.style.display = 'flex';
            visible++;
        } else {
            card.style.display = 'none';
        }
    });
    DOM.newsCount.textContent = `Новостей: ${visible}`;
}

// ═══ Выбрать / Снять все ════════════════════════════════════════
function toggleAllNews(checked) {
    state.news.forEach((_, idx) => {
        checked ? state.selectedNews.add(idx) : state.selectedNews.delete(idx);
    });
    DOM.newsFeed.querySelectorAll('.news-card-checkbox input').forEach(cb => {
        cb.checked = checked;
    });
}

// ═══ Модальное окно: полный текст ═══════════════════════════════
function openNewsModal(item) {
    DOM.modalTitle.textContent = item.caption || '';
    DOM.modalSource.textContent = item.source_name || '';
    DOM.modalDate.textContent = item.pub_date || '';

    // Форматируем текст с абзацами
    const text = (item.text || 'Текст не загружен').replace(/\r?\n/g, '</p><p>');
    DOM.modalBody.innerHTML = `<p>${text}</p>`;

    DOM.modalOverlay.style.display = 'flex';
}

function closeModal() {
    DOM.modalOverlay.style.display = 'none';
    DOM.filterModalOverlay.style.display = 'none';
}

// ═══ Фильтры ════════════════════════════════════════════════════
async function saveFilter() {
    const name = $('#filterName').value.trim();
    if (!name) { showToast('Введите название', 'warning'); return; }

    const sources = [];
    $$('.filter-source-cb:checked').forEach(cb => sources.push(parseInt(cb.value)));
    if (sources.length === 0) { showToast('Выберите источники', 'warning'); return; }

    try {
        const resp = await fetch('/api/filters', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, sources }),
        });
        const data = await resp.json();
        if (data.ok) {
            // Добавляем в select
            const opt = document.createElement('option');
            opt.value = name;
            opt.textContent = name;
            $('#filterSelect').appendChild(opt);
            DOM.filterModalOverlay.style.display = 'none';
            showToast('Фильтр создан', 'success');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function deleteFilter() {
    const sel = $('#filterSelect');
    const name = sel.value;
    if (!name) { showToast('Выберите фильтр для удаления', 'warning'); return; }

    try {
        await fetch(`/api/filters/${encodeURIComponent(name)}`, { method: 'DELETE' });
        sel.querySelector(`option[value="${name}"]`)?.remove();
        sel.value = '';
        // Показать все источники
        $$('.source-cb').forEach(cb => cb.checked = true);
        showToast('Фильтр удалён', 'success');
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

function applyFilter() {
    const sel = $('#filterSelect');
    const name = sel.value;
    if (!name) {
        $$('.source-cb').forEach(cb => cb.checked = true);
        return;
    }
    // Загружаем фильтр
    fetch(`/api/filters`).then(r => r.json()).then(data => {
        const sources = data.filters[name] || [];
        $$('.source-cb').forEach(cb => {
            cb.checked = sources.includes(parseInt(cb.value));
        });
    });
}

// ═══ Отчёты ═════════════════════════════════════════════════════
async function createReport() {
    const name = prompt('Название отчёта:');
    if (!name) return;

    try {
        const resp = await fetch('/api/reports', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, news: [] }),
        });
        const data = await resp.json();
        if (data.ok) {
            addReportCard(name);
            DOM.statReports.textContent = parseInt(DOM.statReports.textContent) + 1;
            showToast('Отчёт создан', 'success');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

function addReportCard(name) {
    // Убираем empty-state если есть
    const empty = DOM.reportsList.querySelector('.empty-state');
    if (empty) empty.remove();

    const card = document.createElement('div');
    card.className = 'report-card';
    card.dataset.name = name;
    card.innerHTML = `
        <div class="report-info">
            <i class="fa-solid fa-file-lines"></i>
            <span>${escapeHtml(name)}</span>
        </div>
        <div class="report-actions">
            <button class="btn btn-sm btn-outline btn-load-report">Загрузить</button>
            <button class="btn btn-sm btn-outline btn-save-to-report">Сохранить сводку</button>
            <button class="btn btn-sm btn-outline btn-danger btn-del-report">
                <i class="fa-solid fa-trash"></i>
            </button>
        </div>`;
    DOM.reportsList.appendChild(card);
    bindReportCardEvents(card, name);
}

function bindReportCardEvents(card, name) {
    card.querySelector('.btn-load-report').addEventListener('click', () => loadReport(name));
    card.querySelector('.btn-save-to-report').addEventListener('click', () => saveToReport(name));
    card.querySelector('.btn-del-report').addEventListener('click', () => deleteReport(name, card));
}

// Привязываем события для существующих карточек
document.querySelectorAll('.report-card').forEach(card => {
    const name = card.dataset.name;
    bindReportCardEvents(card, name);
});

async function loadReport(name) {
    try {
        const resp = await fetch(`/api/reports/${encodeURIComponent(name)}`);
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'error'); return; }
        state.summary = data.news;
        state.selectedSummary.clear();
        renderSummaryFeed();
        switchView('summary');
        showToast(`Отчёт «${name}» загружен`, 'success');
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function saveToReport(name) {
    if (state.summary.length === 0) {
        showToast('Сводка пуста', 'warning');
        return;
    }
    try {
        const resp = await fetch(`/api/reports/${encodeURIComponent(name)}/add`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ news: state.summary }),
        });
        const data = await resp.json();
        if (data.ok) showToast(`Сохранено в «${name}» (${data.count} новостей)`, 'success');
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function deleteReport(name, card) {
    if (!confirm(`Удалить отчёт «${name}»?`)) return;
    try {
        await fetch(`/api/reports/${encodeURIComponent(name)}`, { method: 'DELETE' });
        card.remove();
        DOM.statReports.textContent = Math.max(0, parseInt(DOM.statReports.textContent) - 1);
        showToast('Отчёт удалён', 'success');
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

// ═══ Классификация (двухэтапная, как в uishka.py) ═══════════════
async function classifyNews() {
    let newsToClassify = state.summary.length > 0 ? state.summary : [];
    if (newsToClassify.length === 0) {
        // Если в сводке пусто — берём выбранные
        state.selectedNews.forEach(idx => newsToClassify.push(state.news[idx]));
    }
    if (newsToClassify.length === 0) {
        showToast('Нет новостей для классификации', 'warning');
        return;
    }

    const reportType = $('#reportTypeSelect')?.value || $('#classifyType')?.value || 'Экономика';
    const threshold = parseInt(DOM.thresholdSlider?.value || '50');
    const useLlm = $('#useLlmCheckbox')?.checked || false;

    showToast(`Этап 1: ML-классификация «${reportType}» (порог ${threshold}%)…`, 'info');

    try {
        const resp = await fetch('/api/classify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                news: newsToClassify,
                report_type: reportType,
                threshold: threshold,
                use_llm: useLlm,
            }),
        });
        const data = await resp.json();

        if (data.error) {
            showToast(data.error, 'error');
            return;
        }

        // Обновляем сводку классифицированными новостями (если есть)
        if (data.classified_news && data.classified_news.length > 0) {
            state.summary = data.classified_news;
            state.selectedSummary.clear();
            renderSummaryFeed();
        }

        // Отобразить результаты
        const resultsDiv = $('#classifyResults');
        if (data.results && data.results.length > 0) {
            let html = `<div class="classify-summary">
                <p>Этап 1 (ML): отобрано <strong>${data.stage1_count}</strong> из ${newsToClassify.length} новостей</p>`;
            if (data.llm_warning) {
                html += `<p class="text-warning"><i class="fa-solid fa-triangle-exclamation"></i> ${escapeHtml(data.llm_warning)}</p>`;
            } else if (useLlm) {
                html += `<p>Этап 2 (LLM): итого <strong>${data.final_count}</strong> новостей</p>`;
            }
            html += `</div>`;

            data.results.forEach(r => {
                const badge = r.decision === 'ДА' ? 'badge-yes' : 'badge-no';
                const prob = r.probability ? `${(r.probability * 100).toFixed(1)}%` : '';
                html += `
                <div class="news-card">
                    <div class="news-card-body">
                        <div class="news-card-header">
                            <span class="badge ${badge}">${r.decision}</span>
                            <span class="news-source">${escapeHtml(r.source_name || '')}</span>
                            <span class="news-dot">·</span>
                            <span class="news-date">${escapeHtml(r.pub_date || '')}</span>
                            ${prob ? `<span class="badge badge-prob">${prob}</span>` : ''}
                        </div>
                        <div class="news-caption">${escapeHtml(r.caption || '')}</div>
                        <div class="news-text-preview text-muted">${escapeHtml(r.reasoning || '')}</div>
                    </div>
                </div>`;
            });
            resultsDiv.innerHTML = html;
        } else {
            resultsDiv.innerHTML = `
                <div class="empty-state">
                    <i class="fa-solid fa-filter-circle-xmark"></i>
                    <p>Ни одна новость не прошла фильтр. Попробуйте снизить порог уверенности.</p>
                </div>`;
        }

        switchView('classify');
        const msg = data.llm_warning
            ? `ML-классификация: ${data.stage1_count} новостей (LLM недоступен)`
            : `Классификация завершена: ${data.final_count} новостей`;
        showToast(msg, data.llm_warning ? 'warning' : 'success');
    } catch (e) {
        showToast('Ошибка классификации: ' + e.message, 'error');
    }
}

// ═══ Экспорт в Word (с рубрикацией, как в uishka.py) ═════════════
async function exportDocx() {
    if (state.summary.length === 0) {
        showToast('Сводка пуста', 'warning');
        return;
    }

    // Выбор типа отчёта через диалог — точно как QInputDialog в uishka.py
    const reportTypes = [
        '09-00 - Экономическая обстановка',
        '12-00 - Экономическая обстановка',
        '15-00 - Экономическая обстановка',
        '18-00 - Экономическая обстановка',
        'Обзор СМИ',
        'ЧП',
    ];
    const reportType = await showReportTypeDialog(reportTypes);
    if (!reportType) return;  // Пользователь отменил

    // Шаг 1: Рубрикация (classify_news_for_report) — как в uishka.py
    showToast('Рубрикация новостей…', 'info');

    let classifiedNews = null;
    let rubrics = null;

    try {
        const classifyResp = await fetch('/api/classify_for_report', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ news: state.summary, report_type: reportType }),
        });
        const classifyData = await classifyResp.json();

        if (classifyData.error) {
            // Модели не найдены — экспортируем без рубрик (простой экспорт)
            showToast(`${classifyData.error}. Используем простой экспорт.`, 'warning');
            await exportDocxSimple(reportType);
            return;
        }

        classifiedNews = classifyData.classified_news;
        rubrics = classifyData.rubrics;
    } catch (e) {
        showToast('Ошибка рубрикации: ' + e.message + '. Используем простой экспорт.', 'warning');
        await exportDocxSimple(reportType);
        return;
    }

    // Шаг 2: Показать таблицу редактирования рубрик (как edit_classified_news в uishka.py)
    const editedNews = await showEditRubricsDialog(classifiedNews, rubrics);
    if (!editedNews) return;  // Пользователь отменил

    // Шаг 3: Генерация и сохранение отчёта на сетевой диск
    showToast(`Генерация и сохранение отчёта «${reportType}»…`, 'info');

    try {
        const resp = await fetch('/api/export', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ classified_news: editedNews, report_type: reportType }),
        });

        const data = await resp.json();

        if (!resp.ok) {
            showToast(data.error || 'Ошибка экспорта', 'error');
            return;
        }

        if (data.save_path) {
            showToast(`Отчёт сохранён: ${data.save_path}`, 'success');
        } else {
            showToast(data.warning || 'Отчёт сгенерирован, но не удалось сохранить на сетевой диск', 'warning');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

// Простой экспорт (без рубрикации) — фоллбэк
async function exportDocxSimple(reportType) {
    try {
        const resp = await fetch('/api/export', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ news: state.summary, report_type: reportType }),
        });

        const data = await resp.json();

        if (!resp.ok) {
            showToast(data.error || 'Ошибка экспорта', 'error');
            return;
        }

        if (data.save_path) {
            showToast(`Отчёт сохранён: ${data.save_path}`, 'success');
        } else {
            showToast(data.warning || 'Отчёт сгенерирован, но не удалось сохранить на сетевой диск', 'warning');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

// ═══ Таблица редактирования рубрик (аналог edit_classified_news в uishka.py) ═══
function showEditRubricsDialog(classifiedNews, rubrics) {
    return new Promise((resolve) => {
        const overlay = document.createElement('div');
        overlay.className = 'modal-overlay';
        overlay.style.display = 'flex';

        // Собираем все новости в плоский список с текущей рубрикой
        const rows = [];
        for (const rubric of rubrics) {
            if (classifiedNews[rubric]) {
                for (const item of classifiedNews[rubric]) {
                    rows.push({ ...item, rubric });
                }
            }
        }

        const content = document.createElement('div');
        content.className = 'modal-content';
        content.style.maxWidth = '95vw';
        content.style.width = '1200px';
        content.style.maxHeight = '90vh';
        content.style.display = 'flex';
        content.style.flexDirection = 'column';

        const rubricOptions = rubrics.map(r => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join('');

        let tableRows = '';
        rows.forEach((row, idx) => {
            const titleShort = (row.title || '').substring(0, 80) + ((row.title || '').length > 80 ? '…' : '');
            const textShort = (row.text || '').substring(0, 120) + ((row.text || '').length > 120 ? '…' : '');
            tableRows += `
            <tr data-idx="${idx}">
                <td title="${escapeHtml(row.title || '')}" style="max-width:250px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(titleShort)}</td>
                <td style="max-width:100px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(row.source || '')}</td>
                <td style="white-space:nowrap;">${escapeHtml(row.pdate || '')}</td>
                <td title="${escapeHtml(row.text || '')}" style="max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(textShort)}</td>
                <td>
                    <select class="input-styled rubric-select" data-idx="${idx}" style="width:100%;font-size:12px;">
                        ${rubricOptions}
                    </select>
                </td>
            </tr>`;
        });

        content.innerHTML = `
            <div class="modal-header">
                <h3>Редактирование классифицированных новостей</h3>
                <button class="btn btn-icon modal-close" id="editRubricsClose">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
            <div class="modal-body" style="overflow:auto;flex:1;padding:0;">
                <table style="width:100%;border-collapse:collapse;font-size:13px;">
                    <thead style="position:sticky;top:0;background:var(--bg-secondary);z-index:1;">
                        <tr>
                            <th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border-color);min-width:200px;">Заголовок</th>
                            <th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border-color);min-width:80px;">Источник</th>
                            <th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border-color);min-width:100px;">Дата</th>
                            <th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border-color);min-width:200px;">Текст</th>
                            <th style="padding:8px 6px;text-align:left;border-bottom:1px solid var(--border-color);min-width:200px;">Рубрика</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${tableRows}
                    </tbody>
                </table>
            </div>
            <div style="display:flex;gap:8px;justify-content:flex-end;padding:12px 16px;border-top:1px solid var(--border-color);">
                <span style="flex:1;color:var(--text-muted);font-size:13px;align-self:center;">Новостей: ${rows.length}</span>
                <button class="btn btn-outline" id="editRubricsCancel">Отмена</button>
                <button class="btn btn-primary" id="editRubricsOk">
                    <i class="fa-solid fa-file-word"></i> Сформировать отчёт
                </button>
            </div>
        `;

        overlay.appendChild(content);
        document.body.appendChild(overlay);

        // Устанавливаем текущую рубрику в каждом select
        rows.forEach((row, idx) => {
            const sel = content.querySelector(`select[data-idx="${idx}"]`);
            if (sel) sel.value = row.rubric;
        });

        const close = (value) => { overlay.remove(); resolve(value); };

        content.querySelector('#editRubricsClose').addEventListener('click', () => close(null));
        content.querySelector('#editRubricsCancel').addEventListener('click', () => close(null));
        content.querySelector('#editRubricsOk').addEventListener('click', () => {
            // Собираем отредактированные данные обратно в {rubric: [...]}
            const edited = {};
            rubrics.forEach(r => edited[r] = []);

            rows.forEach((row, idx) => {
                const sel = content.querySelector(`select[data-idx="${idx}"]`);
                const selectedRubric = sel ? sel.value : row.rubric;
                if (!edited[selectedRubric]) edited[selectedRubric] = [];
                edited[selectedRubric].push({
                    title: row.title,
                    text: row.text,
                    source: row.source,
                    pdate: row.pdate,
                });
            });

            close(edited);
        });

        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(null); });
    });
}

// ═══ Тема ═══════════════════════════════════════════════════════
function toggleTheme() {
    const html = document.documentElement;
    const current = html.getAttribute('data-theme');
    const next = current === 'dark' ? 'light' : 'dark';
    html.setAttribute('data-theme', next);
    localStorage.setItem('gena-theme', next);
    updateThemeIcon(next);
}

function loadTheme() {
    const saved = localStorage.getItem('gena-theme') || 'dark';
    document.documentElement.setAttribute('data-theme', saved);
    updateThemeIcon(saved);
}

function updateThemeIcon(theme) {
    const icon = $('#themeIcon');
    icon.className = theme === 'dark' ? 'fa-solid fa-moon' : 'fa-solid fa-sun';
}

// ═══ Статистика ═════════════════════════════════════════════════
function updateStats() {
    DOM.statTotal.textContent = state.news.length;
    DOM.statSummary.textContent = state.summary.length;
    updateTopSources();
}

function updateTopSources() {
    const counts = {};
    state.news.forEach(item => {
        const name = item.source_name || 'Неизвестно';
        counts[name] = (counts[name] || 0) + 1;
    });

    const sorted = Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 8);

    if (sorted.length === 0) {
        DOM.topSources.innerHTML = '<p class="text-muted">Загрузите новости</p>';
        return;
    }

    DOM.topSources.innerHTML = sorted.map(([name, count]) => `
        <div class="top-source-item">
            <span class="source-name">${escapeHtml(name)}</span>
            <span class="source-count">${count}</span>
        </div>`).join('');
}

// ═══ Утилиты ════════════════════════════════════════════════════
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

function debounce(fn, ms) {
    let timer;
    return (...args) => {
        clearTimeout(timer);
        timer = setTimeout(() => fn.apply(null, args), ms);
    };
}

// Диалог выбора типа отчёта (аналог QInputDialog.getItem в uishka.py)
function showReportTypeDialog(reportTypes) {
    return new Promise((resolve) => {
        const overlay = document.createElement('div');
        overlay.className = 'modal-overlay';
        overlay.style.display = 'flex';

        const content = document.createElement('div');
        content.className = 'modal-content modal-sm';
        content.innerHTML = `
            <div class="modal-header">
                <h3>Выберите тип отчета</h3>
                <button class="btn btn-icon modal-close" id="reportDialogClose">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
            <div class="modal-body">
                <select id="reportDialogSelect" class="input-styled" style="width:100%;margin-bottom:12px;">
                    ${reportTypes.map(t => `<option value="${t}">${t}</option>`).join('')}
                </select>
                <div style="display:flex;gap:8px;justify-content:flex-end;">
                    <button class="btn btn-outline" id="reportDialogCancel">Отмена</button>
                    <button class="btn btn-primary" id="reportDialogOk">OK</button>
                </div>
            </div>
        `;
        overlay.appendChild(content);
        document.body.appendChild(overlay);

        const close = (value) => { overlay.remove(); resolve(value); };
        content.querySelector('#reportDialogClose').addEventListener('click', () => close(null));
        content.querySelector('#reportDialogCancel').addEventListener('click', () => close(null));
        content.querySelector('#reportDialogOk').addEventListener('click', () => {
            close(content.querySelector('#reportDialogSelect').value);
        });
        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(null); });
    });
}

// Toast-уведомления
function showToast(message, type = 'info') {

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.innerHTML = `
        <span>${escapeHtml(message)}</span>
        <button onclick="this.parentElement.remove()" style="background:none;border:none;color:inherit;cursor:pointer;font-size:16px;padding:4px;">✕</button>
    `;

    // Стили toast
    Object.assign(toast.style, {
        position: 'fixed',
        bottom: '20px',
        left: '50%',
        transform: 'translateX(-50%)',
        padding: '10px 20px',
        borderRadius: '9999px',
        display: 'flex',
        alignItems: 'center',
        gap: '10px',
        fontSize: '14px',
        fontWeight: '500',
        zIndex: '200',
        animation: 'fadeInUp 0.3s ease',
        maxWidth: '500px',
    });

    const colors = {
        success: { bg: 'rgba(0, 186, 124, 0.9)', color: '#fff' },
        error:   { bg: 'rgba(244, 33, 46, 0.9)', color: '#fff' },
        warning: { bg: 'rgba(255, 212, 0, 0.9)', color: '#000' },
        info:    { bg: 'rgba(29, 155, 240, 0.9)', color: '#fff' },
    };
    const c = colors[type] || colors.info;
    toast.style.background = c.bg;
    toast.style.color = c.color;

    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 4000);
}

// Добавляем CSS для анимации toast
const styleTag = document.createElement('style');
styleTag.textContent = `
    @keyframes fadeInUp {
        from { opacity: 0; transform: translateX(-50%) translateY(20px); }
        to   { opacity: 1; transform: translateX(-50%) translateY(0); }
    }
`;
document.head.appendChild(styleTag);
