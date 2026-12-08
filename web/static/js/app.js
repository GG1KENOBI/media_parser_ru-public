/**
 * GeNA 2.0 — Frontend JavaScript
 * Лента новостей, сводка, классификация, экспорт, архив, пользователи, фоновые задачи.
 */

// ═══ CSRF: добавляем токен во все изменяющие запросы ═══
(function () {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (!meta) return;
    const token = meta.content;
    const originalFetch = window.fetch.bind(window);
    window.fetch = function (input, init = {}) {
        const method = (init.method || 'GET').toUpperCase();
        if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
            init.headers = new Headers(init.headers || {});
            init.headers.set('X-CSRFToken', token);
        }
        return originalFetch(input, init);
    };
})();

// ═══ Состояние приложения ═══════════════════════════════════════
const state = {
    news: [],
    summary: [],
    selectedNews: new Set(),
    selectedSummary: new Set(),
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
    // Прогресс-бар
    taskProgress: $('#globalTaskProgress'),
    taskProgressName: $('#taskProgressName'),
    taskProgressPct: $('#taskProgressPct'),
    taskProgressFill: $('#taskProgressFill'),
    taskProgressMsg: $('#taskProgressMsg'),
};

// ═══ Инициализация ══════════════════════════════════════════════
document.addEventListener('DOMContentLoaded', () => {
    initDates();
    bindEvents();
    loadTheme();
    restoreStateFromStorage();
    // При загрузке подтягиваем сохранённые ML-пороги в ползунки pipeline
    updateMlThresholdFromSettings();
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

    // Документация
    $('#btnHelp').addEventListener('click', () => switchView('help'));

    // Админка: добавить пользователя
    const btnAddUser = $('#btnAddUser');
    if (btnAddUser) btnAddUser.addEventListener('click', addUser);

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

    // LLM Pipeline
    const btnPipeline = $('#btnRunPipeline');
    if (btnPipeline) btnPipeline.addEventListener('click', runLlmPipeline);

    // При смене типа отчёта — подтягиваем порог из настроек
    const pipelineTypeSelect = $('#pipelineType');
    if (pipelineTypeSelect) {
        pipelineTypeSelect.addEventListener('change', updateMlThresholdFromSettings);
    }

    // Авто-режим (расписания)
    const btnAddSchedule = $('#btnAddSchedule');
    if (btnAddSchedule) btnAddSchedule.addEventListener('click', addSchedule);
    const btnRunNow = $('#btnRunNow');
    if (btnRunNow) btnRunNow.addEventListener('click', runScheduleNow);
}

// ═══ Навигация ══════════════════════════════════════════════════
function switchView(view) {
    state.currentView = view;
    $$('.nav-item').forEach(n => n.classList.remove('active'));
    $$(`.nav-item[data-view="${view}"]`).forEach(n => n.classList.add('active'));
    $$('.view-container').forEach(v => v.style.display = 'none');

    const viewMap = {
        feed: '#viewFeed',
        summary: '#viewSummary',
        reports: '#viewReports',
        classify: '#viewClassify',
        'llm-pipeline': '#viewLlmPipeline',
        knowledge: '#viewKnowledge',
        archive: '#viewArchive',
        admin: '#viewAdmin',
        help: '#viewHelp',
        settings: '#viewSettings',
    };

    const target = $(viewMap[view]);
    if (target) target.style.display = 'block';

    const headerActions = $('.header-actions');
    const searchBar = $('.search-bar');
    if (view === 'feed') {
        headerActions.style.display = 'flex';
        searchBar.style.display = 'block';
    } else {
        headerActions.style.display = 'none';
        searchBar.style.display = view === 'summary' ? 'block' : 'none';
    }

    // Загружаем данные для архива / админки / базы знаний при переключении
    if (view === 'archive') loadArchive();
    if (view === 'admin') loadUsers();
    if (view === 'knowledge') loadKnowledgeBase();
    if (view === 'help') loadHelp();
    if (view === 'llm-pipeline') loadSchedules();
    if (view === 'settings') loadSettings();
}

// ═══ Загрузка новостей ══════════════════════════════════════════
async function loadNews() {
    const start = DOM.startDate.value;
    const end = DOM.endDate.value;

    if (!start || !end) {
        showToast('Укажите период', 'warning');
        return;
    }

    const startStr = start.replace('T', ' ') + ':00';
    const endStr = end.replace('T', ' ') + ':00';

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
        saveStateToStorage();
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

    DOM.newsFeed.querySelectorAll('.news-card-checkbox input').forEach(cb => {
        cb.addEventListener('change', (e) => {
            const idx = parseInt(e.target.dataset.idx);
            e.target.checked ? state.selectedNews.add(idx) : state.selectedNews.delete(idx);
            e.stopPropagation();
        });
    });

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
    saveStateToStorage();
    showToast(`Добавлено ${added} новостей в сводку`, 'success');
}

function addSingleToSummary(idx) {
    const item = state.news[idx];
    const key = item.caption + item.pub_date;
    const existing = new Set(state.summary.map(s => s.caption + s.pub_date));
    if (!existing.has(key)) {
        state.summary.push({...item});
        renderSummaryFeed();
        saveStateToStorage();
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
    saveStateToStorage();
    showToast('Удалено из сводки', 'success');
}

function removeSingleFromSummary(idx) {
    state.summary.splice(idx, 1);
    state.selectedSummary.clear();
    renderSummaryFeed();
    saveStateToStorage();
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
        $$('.source-cb').forEach(cb => cb.checked = true);
        showToast('Фильтр удалён', 'success');
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

function applyFilter() {
    const sel = $('#filterSelect');
    const name = sel.value;
    if (!name) { $$('.source-cb').forEach(cb => cb.checked = true); return; }
    fetch(`/api/filters`).then(r => r.json()).then(data => {
        const sources = data.filters[name] || [];
        $$('.source-cb').forEach(cb => { cb.checked = sources.includes(parseInt(cb.value)); });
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

document.querySelectorAll('.report-card').forEach(card => {
    bindReportCardEvents(card, card.dataset.name);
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
    if (state.summary.length === 0) { showToast('Сводка пуста', 'warning'); return; }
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

// ═══ Классификация ══════════════════════════════════════════════
async function classifyNews() {
    let newsToClassify = state.summary.length > 0 ? state.summary : [];
    if (newsToClassify.length === 0) {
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

        if (data.error) { showToast(data.error, 'error'); return; }

        if (data.classified_news && data.classified_news.length > 0) {
            state.summary = data.classified_news;
            state.selectedSummary.clear();
            renderSummaryFeed();
            saveStateToStorage();
        }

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

// ═══ Экспорт в Word (с рубрикацией + фоновая задача + прогресс) ═
async function exportDocx() {
    if (state.summary.length === 0) {
        showToast('Сводка пуста', 'warning');
        return;
    }

    const reportTypes = [
        '09-00 - Экономическая обстановка',
        '12-00 - Экономическая обстановка',
        '15-00 - Экономическая обстановка',
        '18-00 - Экономическая обстановка',
        'Обзор СМИ',
        'ЧП',
    ];
    const reportType = await showReportTypeDialog(reportTypes);
    if (!reportType) return;

    // Рубрикация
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
            showToast(`${classifyData.error}. Используем простой экспорт.`, 'warning');
            await exportDocxAsync(reportType, null, state.summary);
            return;
        }

        classifiedNews = classifyData.classified_news;
        rubrics = classifyData.rubrics;
    } catch (e) {
        showToast('Ошибка рубрикации: ' + e.message + '. Используем простой экспорт.', 'warning');
        await exportDocxAsync(reportType, null, state.summary);
        return;
    }

    // Редактирование рубрик
    const editedNews = await showEditRubricsDialog(classifiedNews, rubrics);
    if (!editedNews) return;

    // Запуск фоновой задачи
    await exportDocxAsync(reportType, editedNews, null);
}

/**
 * Запускает экспорт через фоновую задачу и показывает прогресс-бар.
 */
async function exportDocxAsync(reportType, classifiedNews, rawNews) {
    showToast(`Генерация отчёта «${reportType}»…`, 'info');

    try {
        const body = { report_type: reportType };
        if (classifiedNews) body.classified_news = classifiedNews;
        if (rawNews) body.news = rawNews;

        const resp = await fetch('/api/export_async', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const data = await resp.json();

        if (!resp.ok || !data.ok) {
            showToast(data.error || 'Ошибка запуска задачи', 'error');
            return;
        }

        // Подписываемся на SSE-поток прогресса
        subscribeToTask(data.task_id);
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

/**
 * Подписывается на SSE (Server-Sent Events) для задачи task_id.
 * Обновляет глобальный прогресс-бар.
 */
function subscribeToTask(taskId) {
    DOM.taskProgress.style.display = 'block';
    DOM.taskProgressFill.style.width = '0%';
    DOM.taskProgressPct.textContent = '0%';
    DOM.taskProgressName.textContent = 'Задача…';
    DOM.taskProgressMsg.textContent = '';

    const source = new EventSource(`/api/tasks/${taskId}/stream`);

    source.onmessage = (event) => {
        const data = JSON.parse(event.data);

        DOM.taskProgressName.textContent = data.name || 'Задача';
        DOM.taskProgressPct.textContent = data.progress + '%';
        DOM.taskProgressFill.style.width = data.progress + '%';
        DOM.taskProgressMsg.textContent = data.message || '';

        if (data.status === 'completed') {
            source.close();
            DOM.taskProgressFill.style.background = 'var(--accent)';

            const result = data.result;
            if (result && result.save_path) {
                showToast(`Отчёт сохранён: ${result.save_path}`, 'success');
            } else {
                showToast('Отчёт сгенерирован, но не удалось сохранить на сетевой диск', 'warning');
            }

            setTimeout(() => {
                DOM.taskProgress.style.display = 'none';
            }, 3000);
        }

        if (data.status === 'failed') {
            source.close();
            DOM.taskProgressFill.style.background = 'var(--danger)';
            showToast(`Ошибка: ${data.error}`, 'error');

            setTimeout(() => {
                DOM.taskProgress.style.display = 'none';
            }, 5000);
        }
    };

    source.onerror = () => {
        source.close();
        // Фоллбэк: запрашиваем статус через polling
        pollTaskStatus(taskId);
    };
}

/**
 * Фоллбэк для SSE: polling статуса задачи каждые 2 секунды.
 */
async function pollTaskStatus(taskId) {
    const poll = async () => {
        try {
            const resp = await fetch(`/api/tasks/${taskId}`);
            const data = await resp.json();

            DOM.taskProgressName.textContent = data.name || 'Задача';
            DOM.taskProgressPct.textContent = data.progress + '%';
            DOM.taskProgressFill.style.width = data.progress + '%';
            DOM.taskProgressMsg.textContent = data.message || '';

            if (data.status === 'completed') {
                const result = data.result;
                if (result && result.save_path) {
                    showToast(`Отчёт сохранён: ${result.save_path}`, 'success');
                }
                setTimeout(() => { DOM.taskProgress.style.display = 'none'; }, 3000);
                return;
            }
            if (data.status === 'failed') {
                showToast(`Ошибка: ${data.error}`, 'error');
                setTimeout(() => { DOM.taskProgress.style.display = 'none'; }, 5000);
                return;
            }

            setTimeout(poll, 2000);
        } catch (e) {
            setTimeout(poll, 5000);
        }
    };
    poll();
}

// ═══ Таблица редактирования рубрик ══════════════════════════════
function showEditRubricsDialog(classifiedNews, rubrics) {
    return new Promise((resolve) => {
        const overlay = document.createElement('div');
        overlay.className = 'modal-overlay';
        overlay.style.display = 'flex';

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

        rows.forEach((row, idx) => {
            const sel = content.querySelector(`select[data-idx="${idx}"]`);
            if (sel) sel.value = row.rubric;
        });

        const close = (value) => { overlay.remove(); resolve(value); };

        content.querySelector('#editRubricsClose').addEventListener('click', () => close(null));
        content.querySelector('#editRubricsCancel').addEventListener('click', () => close(null));
        content.querySelector('#editRubricsOk').addEventListener('click', () => {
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

// ═══ Архив отчётов ══════════════════════════════════════════════
async function loadArchive() {
    const tbody = $('#archiveBody');
    if (!tbody) return;

    try {
        const resp = await fetch('/api/archive');
        const data = await resp.json();

        if (!data.archive || data.archive.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="text-muted" style="text-align:center;padding:40px;">Архив пуст</td></tr>';
            return;
        }

        tbody.innerHTML = data.archive.map(r => {
            const statusIcon = r.status === 'success'
                ? '<span style="color:#00ba7c;" title="Успех"><i class="fa-solid fa-circle-check"></i></span>'
                : '<span style="color:#f4212e;" title="Ошибка"><i class="fa-solid fa-circle-xmark"></i></span>';
            return `
            <tr>
                <td style="white-space:nowrap;">${escapeHtml(r.created_at)}</td>
                <td>${escapeHtml(r.user)}</td>
                <td>${escapeHtml(r.report_type)}</td>
                <td>${escapeHtml(r.file_name)}</td>
                <td style="text-align:center;">${r.news_count}</td>
                <td style="text-align:center;">${statusIcon}</td>
                <td style="font-size:11px;max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
                    title="${escapeHtml(r.save_path || r.error_message || '')}">${escapeHtml(r.save_path || r.error_message || '—')}</td>
            </tr>`;
        }).join('');
    } catch (e) {
        tbody.innerHTML = `<tr><td colspan="7" style="color:var(--danger);text-align:center;padding:20px;">Ошибка: ${escapeHtml(e.message)}</td></tr>`;
    }
}

// ═══ Управление пользователями (админка) ════════════════════════
async function loadUsers() {
    const tbody = $('#usersBody');
    if (!tbody) return;

    try {
        const resp = await fetch('/api/users');
        const data = await resp.json();

        if (data.error) {
            tbody.innerHTML = `<tr><td colspan="6" style="color:var(--danger);padding:20px;">${escapeHtml(data.error)}</td></tr>`;
            return;
        }

        tbody.innerHTML = data.users.map(u => `
            <tr>
                <td>${u.id}</td>
                <td>${escapeHtml(u.username)}</td>
                <td>${escapeHtml(u.full_name)}</td>
                <td><span class="badge ${u.role === 'admin' ? 'badge-yes' : ''}">${u.role}</span></td>
                <td style="white-space:nowrap;">${escapeHtml(u.created_at)}</td>
                <td>
                    <button class="btn btn-sm btn-outline" onclick="editUser(${u.id})">
                        <i class="fa-solid fa-pen"></i>
                    </button>
                    <button class="btn btn-sm btn-outline btn-danger" onclick="deleteUser(${u.id}, '${escapeHtml(u.username)}')">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </td>
            </tr>`).join('');
    } catch (e) {
        tbody.innerHTML = `<tr><td colspan="6" style="color:var(--danger);padding:20px;">Ошибка: ${escapeHtml(e.message)}</td></tr>`;
    }
}

async function addUser() {
    const username = prompt('Логин нового пользователя:');
    if (!username) return;
    const password = prompt('Пароль:');
    if (!password) return;
    const fullName = prompt('Полное имя (ФИО):') || username;
    const role = confirm('Сделать администратором?') ? 'admin' : 'user';

    try {
        const resp = await fetch('/api/users', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password, full_name: fullName, role }),
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'error'); return; }
        showToast(`Пользователь ${username} создан`, 'success');
        loadUsers();
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function editUser(userId) {
    const newPassword = prompt('Новый пароль (оставьте пустым, чтобы не менять):');
    const newName = prompt('Новое полное имя (оставьте пустым, чтобы не менять):');

    const body = {};
    if (newPassword) body.password = newPassword;
    if (newName) body.full_name = newName;

    if (Object.keys(body).length === 0) return;

    try {
        const resp = await fetch(`/api/users/${userId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'error'); return; }
        showToast('Пользователь обновлён', 'success');
        loadUsers();
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function deleteUser(userId, username) {
    if (!confirm(`Удалить пользователя «${username}»?`)) return;
    try {
        const resp = await fetch(`/api/users/${userId}`, { method: 'DELETE' });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'error'); return; }
        showToast('Пользователь удалён', 'success');
        loadUsers();
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

// ═══ Документация ═══════════════════════════════════════════════
const helpCache = {};
let helpCurrentDoc = 'user';

async function loadHelp() {
    loadDoc(helpCurrentDoc);
    // Привязка табов (один раз)
    $$('.help-tab').forEach(tab => {
        if (tab._helpBound) return;
        tab._helpBound = true;
        tab.addEventListener('click', () => {
            $$('.help-tab').forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            helpCurrentDoc = tab.dataset.doc;
            loadDoc(helpCurrentDoc);
        });
    });
}

async function loadDoc(docType) {
    const container = $('#helpContent');
    if (helpCache[docType]) {
        container.innerHTML = helpCache[docType];
        return;
    }
    container.innerHTML = '<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i><p>Загрузка…</p></div>';
    try {
        const resp = await fetch('/api/help?doc=' + docType);
        const data = await resp.json();
        if (data.error) {
            container.innerHTML = `<div class="empty-state"><i class="fa-solid fa-triangle-exclamation"></i><p>${data.error}</p></div>`;
            return;
        }
        helpCache[docType] = data.html;
        container.innerHTML = data.html;
    } catch (e) {
        container.innerHTML = `<div class="empty-state"><i class="fa-solid fa-triangle-exclamation"></i><p>Ошибка загрузки: ${e.message}</p></div>`;
    }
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

// ═══ localStorage: сохранение и восстановление состояния ════════
function saveStateToStorage() {
    try {
        const toSave = {
            news: state.news,
            summary: state.summary,
            startDate: DOM.startDate.value,
            endDate: DOM.endDate.value,
            savedAt: Date.now(),
        };
        localStorage.setItem('gena-state', JSON.stringify(toSave));
    } catch (e) {
        console.warn('Не удалось сохранить состояние:', e);
    }
}

function restoreStateFromStorage() {
    try {
        const raw = localStorage.getItem('gena-state');
        if (!raw) return;
        const saved = JSON.parse(raw);
        // Проверяем свежесть: не старше 12 часов
        if (saved.savedAt && (Date.now() - saved.savedAt) > 12 * 60 * 60 * 1000) {
            localStorage.removeItem('gena-state');
            return;
        }
        if (saved.news && saved.news.length > 0) {
            state.news = saved.news;
            state.selectedNews.clear();
            if (saved.startDate) DOM.startDate.value = saved.startDate;
            if (saved.endDate) DOM.endDate.value = saved.endDate;
            renderNewsFeed();
            showToast(`Восстановлено ${saved.news.length} новостей из кэша`, 'info');
        }
        if (saved.summary && saved.summary.length > 0) {
            state.summary = saved.summary;
            state.selectedSummary.clear();
            renderSummaryFeed();
        }
        updateStats();
    } catch (e) {
        console.warn('Не удалось восстановить состояние:', e);
    }
}

function updateTopSources() {
    const counts = {};
    state.news.forEach(item => {
        const name = item.source_name || 'Неизвестно';
        counts[name] = (counts[name] || 0) + 1;
    });
    const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 8);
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
    return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn.apply(null, args), ms); };
}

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
        maxWidth: '600px',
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

// CSS для анимации и прогресс-бара (inject)
const styleTag = document.createElement('style');
styleTag.textContent = `
    @keyframes fadeInUp {
        from { opacity: 0; transform: translateX(-50%) translateY(20px); }
        to   { opacity: 1; transform: translateX(-50%) translateY(0); }
    }

    /* ═══ LLM Pipeline styles ═══ */
    .pipeline-header {
        padding: 20px 16px 12px;
        border-bottom: 1px solid var(--border-color);
    }
    .pipeline-header h2 {
        font-size: 20px;
        font-weight: 700;
    }
    .pipeline-header h2 i {
        color: var(--accent);
        margin-right: 8px;
    }
    .pipeline-controls {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 12px 16px;
        border-bottom: 1px solid var(--border-color);
        flex-wrap: wrap;
    }
    .pipeline-progress {
        padding: 16px;
        border-bottom: 1px solid var(--border-color);
    }
    .pipeline-steps {
        display: flex;
        flex-direction: column;
        gap: 12px;
        margin-bottom: 16px;
    }
    .pipeline-step {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 12px 16px;
        background: var(--bg-secondary);
        border-radius: var(--border-radius-sm);
        border: 1px solid var(--border-color);
        transition: border-color 0.3s;
    }
    .pipeline-step.step-active {
        border-color: var(--accent);
    }
    .pipeline-step.step-done {
        border-color: var(--success);
    }
    .pipeline-step.step-error {
        border-color: var(--danger);
    }
    .step-icon {
        width: 40px;
        height: 40px;
        display: flex;
        align-items: center;
        justify-content: center;
        border-radius: 50%;
        background: var(--bg-tertiary);
        color: var(--text-muted);
        font-size: 18px;
        flex-shrink: 0;
        transition: background 0.3s, color 0.3s;
    }
    .step-active .step-icon {
        background: var(--accent-light);
        color: var(--accent);
    }
    .step-done .step-icon {
        background: rgba(0,186,124,0.15);
        color: var(--success);
    }
    .step-info {
        flex: 1;
        min-width: 0;
    }
    .step-title {
        font-size: 14px;
        font-weight: 600;
        color: var(--text-primary);
    }
    .step-status {
        font-size: 12px;
        color: var(--text-secondary);
        margin-top: 2px;
    }
    .step-progress {
        width: 120px;
        height: 6px;
        background: var(--bg-tertiary);
        border-radius: 3px;
        overflow: hidden;
        flex-shrink: 0;
    }
    .step-progress-fill {
        height: 100%;
        background: var(--accent);
        border-radius: 3px;
        transition: width 0.3s ease;
    }
    .step-done .step-progress-fill {
        background: var(--success);
    }
    .pipeline-overall {
        display: flex;
        align-items: center;
        gap: 12px;
        flex-wrap: wrap;
    }
    .pipeline-overall-label {
        font-size: 13px;
        font-weight: 600;
        color: var(--text-primary);
    }
    .pipeline-overall-pct {
        font-size: 13px;
        font-weight: 700;
        color: var(--accent);
        min-width: 40px;
    }
    .pipeline-overall-track {
        flex: 1;
        height: 8px;
        background: var(--bg-tertiary);
        border-radius: 4px;
        overflow: hidden;
        min-width: 200px;
    }
    .pipeline-overall-fill {
        height: 100%;
        background: linear-gradient(90deg, var(--accent), var(--success));
        border-radius: 4px;
        transition: width 0.3s ease;
    }
    .pipeline-results {
        padding: 12px 16px;
    }
    .pipeline-result-section {
        margin-bottom: 16px;
    }
    .pipeline-result-section h3 {
        font-size: 15px;
        font-weight: 600;
        padding: 8px 0;
        color: var(--text-primary);
        border-bottom: 1px solid var(--border-color);
        margin-bottom: 8px;
    }

    /* ═══ Feedback & Knowledge base styles ═══ */
    .btn-xs {
        padding: 2px 6px;
        font-size: 14px;
        border-radius: 4px;
        border: 1px solid var(--border-color);
        background: var(--bg-tertiary);
        cursor: pointer;
        transition: transform 0.15s, background 0.2s;
    }
    .btn-xs:hover {
        transform: scale(1.15);
        background: var(--bg-hover);
    }
    .btn-xs:disabled {
        opacity: 0.4;
        cursor: default;
        transform: none;
    }
    .llm-feedback-btns {
        opacity: 0.6;
        transition: opacity 0.2s;
    }
    .pipeline-llm-card:hover .llm-feedback-btns {
        opacity: 1;
    }
    .knowledge-table tr:hover {
        background: var(--bg-hover);
    }
    .badge-yes {
        background: rgba(0,186,124,0.15);
        color: var(--success);
        padding: 2px 8px;
        border-radius: 4px;
        font-size: 12px;
        font-weight: 600;
    }
    .badge-no {
        background: rgba(239,68,68,0.15);
        color: var(--danger);
        padding: 2px 8px;
        border-radius: 4px;
        font-size: 12px;
        font-weight: 600;
    }
    .badge-mention {
        background: rgba(99,102,241,0.15);
        color: #818cf8;
        padding: 2px 6px;
        border-radius: 4px;
        font-size: 11px;
        font-weight: 700;
    }

    /* ═══ Expandable LLM cards ═══ */
    .pipeline-llm-card {
        display: flex;
        flex-direction: column;
        padding: 8px 12px;
        border-radius: var(--border-radius-xs);
        border: 1px solid var(--border-color);
        margin-bottom: 6px;
        font-size: 13px;
        background: var(--bg-secondary);
    }
    .pipeline-llm-card .badge {
        flex-shrink: 0;
    }
    .pipeline-llm-card .llm-caption {
        flex: 1;
        font-weight: 500;
        color: var(--text-primary);
    }
    .pipeline-llm-card .llm-reasoning {
        color: var(--text-secondary);
        font-size: 12px;
        max-width: 300px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .pipeline-llm-card .llm-expand-icon {
        transition: transform 0.2s;
    }
    .pipeline-llm-card.expanded .llm-expand-icon {
        transform: rotate(180deg);
    }
    .pipeline-llm-card.expanded .llm-card-details {
        display: block !important;
    }
    .llm-card-details {
        margin-top: 8px;
        padding-top: 8px;
        border-top: 1px solid var(--border-color);
    }
    .llm-text-preview {
        font-size: 12px;
        color: var(--text-secondary);
        line-height: 1.5;
        max-height: 200px;
        overflow-y: auto;
        padding: 8px;
        background: var(--bg-tertiary);
        border-radius: 4px;
        margin-bottom: 8px;
        white-space: pre-wrap;
        word-break: break-word;
    }
    .llm-detail-row {
        font-size: 12px;
        padding: 2px 0;
        color: var(--text-primary);
    }

    /* ═══ Group cards ═══ */
    .pipeline-group-card {
        padding: 8px 12px;
        border-radius: var(--border-radius-xs);
        border: 1px solid var(--border-color);
        margin-bottom: 6px;
        background: var(--bg-secondary);
    }
`;document.head.appendChild(styleTag);

// ═══ LLM Pipeline ═══════════════════════════════════════════════
async function runLlmPipeline() {
    let newsToProcess = state.summary.length > 0 ? state.summary : [];
    if (newsToProcess.length === 0) {
        state.selectedNews.forEach(idx => newsToProcess.push(state.news[idx]));
    }
    if (newsToProcess.length === 0 && state.news.length > 0) {
        newsToProcess = state.news;
    }
    if (newsToProcess.length === 0) {
        showToast('Нет новостей для pipeline. Сначала загрузите новости.', 'warning');
        return;
    }

    const reportType = $('#pipelineType')?.value || 'Экономика';

    // Показать прогресс
    const progressDiv = $('#pipelineProgress');
    progressDiv.style.display = 'block';
    resetPipelineProgress();

    showToast(`Pipeline запущен: ${newsToProcess.length} новостей → ${reportType}`, 'info');

    // Читаем значения ползунков (в процентах → в доли)
    const mlThreshold = ($('#mlThreshold')?.value || 75) / 100;
    const groupThreshold = ($('#groupThreshold')?.value || 55) / 100;
    const ragThreshold = ($('#ragThreshold')?.value || 50) / 100;
    const skipGrouping = $('#skipGrouping')?.checked || false;
    const cleanText = $('#cleanText')?.checked || false;

    try {
        const resp = await fetch('/api/pipeline', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                news: newsToProcess,
                report_type: reportType,
                ml_threshold: mlThreshold,
                group_threshold: groupThreshold,
                rag_threshold: ragThreshold,
                skip_grouping: skipGrouping,
                clean_text: cleanText,
            }),
        });
        const data = await resp.json();

        if (!resp.ok || !data.ok) {
            showToast(data.error || 'Ошибка запуска pipeline', 'error');
            return;
        }

        // Подписываемся на SSE-поток прогресса pipeline
        subscribeToPipeline(data.task_id);
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

function resetPipelineProgress() {
    for (let i = 1; i <= 4; i++) {
        const step = $(`#pipelineStep${i}`);
        if (step) {
            step.className = 'pipeline-step';
        }
        const fill = $(`#pipelineStep${i}Fill`);
        if (fill) fill.style.width = '0%';
        const status = $(`#pipelineStep${i}Status`);
        if (status) status.textContent = 'Ожидание…';
    }
    const overallFill = $('#pipelineOverallFill');
    const overallPct = $('#pipelineOverallPct');
    if (overallFill) overallFill.style.width = '0%';
    if (overallPct) overallPct.textContent = '0%';
}

function subscribeToPipeline(taskId) {
    const source = new EventSource(`/api/tasks/${taskId}/stream`);

    source.onmessage = (event) => {
        const data = JSON.parse(event.data);
        updatePipelineProgress(data);

        if (data.status === 'completed') {
            source.close();
            renderPipelineResults(data.result);
            showToast('Pipeline завершён!', 'success');
        }

        if (data.status === 'failed') {
            source.close();
            showToast(`Pipeline ошибка: ${data.error}`, 'error');
        }
    };

    source.onerror = () => {
        source.close();
        pollPipelineStatus(taskId);
    };
}

function pollPipelineStatus(taskId) {
    const poll = async () => {
        try {
            const resp = await fetch(`/api/tasks/${taskId}`);
            const data = await resp.json();
            updatePipelineProgress(data);

            if (data.status === 'completed') {
                renderPipelineResults(data.result);
                showToast('Pipeline завершён!', 'success');
                return;
            }
            if (data.status === 'failed') {
                showToast(`Pipeline ошибка: ${data.error}`, 'error');
                return;
            }
            setTimeout(poll, 1500);
        } catch (e) {
            setTimeout(poll, 3000);
        }
    };
    poll();
}

function updatePipelineProgress(data) {
    const progress = data.progress || 0;
    const message = data.message || '';

    // Обновить общий прогресс
    const overallFill = $('#pipelineOverallFill');
    const overallPct = $('#pipelineOverallPct');
    if (overallFill) overallFill.style.width = progress + '%';
    if (overallPct) overallPct.textContent = progress + '%';

    // 4 этапа: 1=0-20%, 2=20-35%, 3=35-80%, 4=80-100%
    let currentStage = 1;
    if (progress >= 80) currentStage = 4;
    else if (progress >= 35) currentStage = 3;
    else if (progress >= 20) currentStage = 2;

    // Обновить шаги
    for (let i = 1; i <= 4; i++) {
        const step = $(`#pipelineStep${i}`);
        const fill = $(`#pipelineStep${i}Fill`);
        const status = $(`#pipelineStep${i}Status`);

        if (i < currentStage) {
            step.className = 'pipeline-step step-done';
            if (fill) fill.style.width = '100%';
        } else if (i === currentStage) {
            step.className = 'pipeline-step step-active';
            let stagePct = 0;
            if (i === 1) stagePct = Math.min(100, (progress / 20) * 100);
            else if (i === 2) stagePct = Math.min(100, ((progress - 20) / 15) * 100);
            else if (i === 3) stagePct = Math.min(100, ((progress - 35) / 45) * 100);
            else stagePct = Math.min(100, ((progress - 80) / 20) * 100);
            if (fill) fill.style.width = stagePct + '%';
        } else {
            step.className = 'pipeline-step';
            if (fill) fill.style.width = '0%';
        }
    }

    // Обновить статус текущего этапа из message
    if (message) {
        const stageMatch = message.match(/\[Этап (\d)\] (.+)/);
        if (stageMatch) {
            const stageNum = parseInt(stageMatch[1]);
            const stageMsg = stageMatch[2];
            const status = $(`#pipelineStep${stageNum}Status`);
            if (status) status.textContent = stageMsg;
        }
    }

    if (data.status === 'completed') {
        for (let i = 1; i <= 4; i++) {
            const step = $(`#pipelineStep${i}`);
            const fill = $(`#pipelineStep${i}Fill`);
            step.className = 'pipeline-step step-done';
            if (fill) fill.style.width = '100%';
        }
    }

    if (data.status === 'failed') {
        const step = $(`#pipelineStep${currentStage}`);
        if (step) step.className = 'pipeline-step step-error';
    }
}

function renderPipelineResults(result) {
    if (!result) return;
    const container = $('#pipelineResults');

    let html = '<div class="pipeline-result-section">';
    html += `<h3><i class="fa-solid fa-chart-bar"></i> Результаты Pipeline</h3>`;
    html += `<div class="classify-summary">`;
    html += `<p><strong>Этап 1 (ML, порог 75%):</strong> отобрано <strong>${result.stage1_count || 0}</strong> новостей</p>`;
    html += `<p><strong>Этап 2 (Группировка):</strong> <strong>${result.stage2_grouped || 0}</strong> уникальных событий`;
    if (result.stage2_duplicates > 0) {
        html += ` <span style="color:var(--accent);">(объединено ${result.stage2_duplicates} дубликатов)</span>`;
    }
    html += `</p>`;
    html += `<p><strong>Этап 3 (LLM + RAG):</strong> одобрено <strong>${result.stage3_count || 0}</strong> новостей`;
    if (result.llm_failed) {
        html += ` <span class="text-warning"><i class="fa-solid fa-triangle-exclamation"></i> LLM недоступен, использованы ML-результаты</span>`;
    }
    html += `</p>`;

    const rubricCount = result.classified_news ? Object.keys(result.classified_news).length : 0;
    html += `<p><strong>Этап 4 (Рубрикация):</strong> ${rubricCount} рубрик</p>`;
    if (result.texts_cleaned > 0) {
        html += `<p><strong>Очистка текстов:</strong> <span style="color:var(--accent);">${result.texts_cleaned} текстов отредактировано LLM</span></p>`;
    }
    html += `</div></div>`;

    // Группы (объединённые новости)
    if (result.groups && result.groups.length > 0) {
        html += '<div class="pipeline-result-section">';
        html += `<h3><i class="fa-solid fa-object-group"></i> Сгруппированные новости (${result.groups.length})</h3>`;
        html += `<div style="font-size:12px;color:var(--text-secondary);margin-bottom:8px;">
            Новости об одном событии из разных источников объединены в группы
        </div>`;
        result.groups.forEach(g => {
            html += `<div class="pipeline-group-card">
                <div style="display:flex;align-items:center;gap:8px;">
                    <span class="badge badge-mention">×${g.mention_count}</span>
                    <span style="font-weight:500;font-size:13px;">${escapeHtml(g.caption)}</span>
                </div>
                <div style="font-size:12px;color:var(--text-secondary);margin-top:4px;">
                    Источники: ${g.mention_sources.map(s => escapeHtml(s)).join(', ')}
                </div>`;
            if (g.similar_headlines && g.similar_headlines.length > 0) {
                html += `<div style="font-size:11px;color:var(--text-muted);margin-top:4px;padding-left:12px;border-left:2px solid var(--border-color);">`;
                g.similar_headlines.forEach(h => {
                    html += `<div>↳ ${escapeHtml(h)}</div>`;
                });
                html += '</div>';
            }
            html += '</div>';
        });
        html += '</div>';
    }

    // LLM-решения с раскрываемым текстом
    if (result.llm_decisions && result.llm_decisions.length > 0) {
        html += '<div class="pipeline-result-section">';
        html += `<h3><i class="fa-solid fa-brain"></i> Решения LLM (${result.llm_decisions.length})</h3>`;
        html += `<div style="margin-bottom:8px;font-size:12px;color:var(--text-secondary);">
            <i class="fa-solid fa-lightbulb"></i> Нажмите 👍/👎 для базы знаний · кликните на заголовок чтобы развернуть текст
        </div>`;
        const pipelineType = $('#pipelineType')?.value || 'Экономика';
        result.llm_decisions.forEach((d, idx) => {
            const badge = d.decision === 'ДА' ? 'badge-yes' : 'badge-no';
            const captionText = d.caption || (result.final_news && result.final_news[d.id] ? result.final_news[d.id].caption : 'id=' + d.id);
            const textPreview = d.text_preview || (result.final_news && result.final_news[d.id] ? (result.final_news[d.id].text || '').substring(0, 800) : '');
            const sourceName = d.source_name || (result.final_news && result.final_news[d.id] ? result.final_news[d.id].source_name : '');
            const mentionCount = d.mention_count || 1;
            const mentionSources = d.mention_sources || [];
            const similarHeadlines = d.similar_headlines || [];
            const ragMatches = d.rag_matches || [];

            html += `
            <div class="pipeline-llm-card" data-idx="${idx}">
                <div class="llm-card-main" style="display:flex;align-items:center;gap:10px;width:100%;cursor:pointer;" onclick="this.closest('.pipeline-llm-card').classList.toggle('expanded')">
                    <span class="badge ${badge}">${escapeHtml(d.decision)}</span>`;
            if (mentionCount > 1) {
                html += `<span class="badge badge-mention" title="Упоминается ${mentionCount} раз">×${mentionCount}</span>`;
            }
            html += `
                    <span class="llm-caption">${escapeHtml(captionText)}</span>
                    <span class="llm-reasoning" title="${escapeHtml(d.reasoning || '')}">${escapeHtml(d.reasoning || '')}</span>
                    <div class="llm-feedback-btns" style="margin-left:auto;display:flex;gap:4px;flex-shrink:0;" onclick="event.stopPropagation()">
                        <button class="btn btn-xs btn-feedback-yes" title="В базу как ВАЖНАЯ"
                            data-caption="${escapeHtml(captionText)}"
                            data-text="${escapeHtml(textPreview)}"
                            data-reasoning="${escapeHtml(d.reasoning || '')}"
                            data-source="${escapeHtml(sourceName)}"
                            data-report-type="${escapeHtml(pipelineType)}">👍</button>
                        <button class="btn btn-xs btn-feedback-no" title="В базу как НЕВАЖНАЯ"
                            data-caption="${escapeHtml(captionText)}"
                            data-text="${escapeHtml(textPreview)}"
                            data-reasoning="${escapeHtml(d.reasoning || '')}"
                            data-source="${escapeHtml(sourceName)}"
                            data-report-type="${escapeHtml(pipelineType)}">👎</button>
                    </div>
                    <i class="fa-solid fa-chevron-down llm-expand-icon" style="color:var(--text-muted);font-size:11px;flex-shrink:0;transition:transform 0.2s;"></i>
                </div>
                <div class="llm-card-details" style="display:none;">`;
            // Текст новости
            if (textPreview) {
                html += `<div class="llm-text-preview">${escapeHtml(textPreview)}</div>`;
            }
            // Источники (если группа)
            if (mentionCount > 1) {
                html += `<div class="llm-detail-row"><strong>Источники (${mentionCount}):</strong> ${mentionSources.map(s => escapeHtml(s)).join(', ')}</div>`;
            }
            // Альтернативные заголовки
            if (similarHeadlines.length > 0) {
                html += `<div class="llm-detail-row"><strong>Альтернативные заголовки:</strong></div>`;
                similarHeadlines.forEach(h => {
                    html += `<div class="llm-detail-row" style="padding-left:12px;font-size:12px;color:var(--text-secondary);">↳ ${escapeHtml(h)}</div>`;
                });
            }
            // RAG совпадения
            if (ragMatches.length > 0) {
                html += `<div class="llm-detail-row"><strong>📁 Из прошлых сводок (${ragMatches.length}):</strong></div>`;
                ragMatches.forEach(r => {
                    const simPct = Math.round((r.similarity || 0) * 100);
                    const simColor = simPct >= 70 ? '#22c55e' : simPct >= 50 ? '#f59e0b' : 'var(--text-muted)';
                    html += `<div class="llm-detail-row" style="padding-left:12px;font-size:12px;">
                        <span style="color:${simColor};font-weight:600;min-width:36px;display:inline-block;">${simPct}%</span>
                        <span style="color:var(--accent);margin:0 4px;">${r.report_date || ''}</span>
                        ${escapeHtml(r.headline || '')}
                        <span style="color:var(--text-muted);margin-left:8px;">(${r.rubric || ''})</span>
                    </div>`;
                });
            } else {
                html += `<div class="llm-detail-row" style="font-size:12px;color:var(--text-muted);"><em>📁 Похожих тем в прошлых сводках не найдено</em></div>`;
            }
            html += `</div></div>`;
        });
        html += '</div>';
    }

    // Рубрифицированные новости
    if (result.classified_news) {
        html += '<div class="pipeline-result-section">';
        html += `<h3><i class="fa-solid fa-tags"></i> Рубрикация</h3>`;
        for (const [rubric, items] of Object.entries(result.classified_news)) {
            if (!items || items.length === 0) continue;
            html += `<div style="margin-bottom:12px;">`;
            html += `<div style="font-weight:600;font-size:14px;color:var(--accent);padding:6px 0;">${escapeHtml(rubric)} (${items.length})</div>`;
            items.forEach(item => {
                html += `
                <div class="news-card" style="margin-bottom:4px;">
                    <div class="news-card-body">
                        <div class="news-card-header">
                            <span class="news-source">${escapeHtml(item.source || '')}</span>
                            <span class="news-dot">·</span>
                            <span class="news-date">${escapeHtml(item.pdate || '')}</span>
                        </div>
                        <div class="news-caption">${escapeHtml(item.title || '')}</div>
                    </div>
                </div>`;
            });
            html += `</div>`;
        }
        html += '</div>';
    }

    // Кнопка для переноса результатов в сводку
    if (result.final_news && result.final_news.length > 0) {
        html += `<div style="padding:12px 0;display:flex;gap:8px;flex-wrap:wrap;">
            <button class="btn btn-primary" id="btnPipelineToSummary">
                <i class="fa-solid fa-file-alt"></i> Перенести ${result.final_news.length} новостей в сводку
            </button>
            <button class="btn btn-outline" id="btnPipelineExport">
                <i class="fa-solid fa-file-word"></i> Экспортировать в Word
            </button>
            <button class="btn btn-outline" id="btnPipelineSaveAll" style="border-color:var(--accent);">
                <i class="fa-solid fa-book"></i> Сохранить все решения LLM в базу знаний
            </button>
        </div>`;
    }

    container.innerHTML = html;

    // Привязать кнопки
    const btnToSummary = $('#btnPipelineToSummary');
    if (btnToSummary && result.final_news) {
        btnToSummary.addEventListener('click', () => {
            state.summary = result.final_news;
            state.selectedSummary.clear();
            renderSummaryFeed();
            saveStateToStorage();
            switchView('summary');
            showToast(`${result.final_news.length} новостей перенесено в сводку`, 'success');
        });
    }

    const btnExport = $('#btnPipelineExport');
    if (btnExport && result.classified_news) {
        btnExport.addEventListener('click', async () => {
            const reportTypes = [
                '09-00 - Экономическая обстановка',
                '12-00 - Экономическая обстановка',
                '15-00 - Экономическая обстановка',
                '18-00 - Экономическая обстановка',
                'Обзор СМИ', 'ЧП',
            ];
            const reportType = await showReportTypeDialog(reportTypes);
            if (!reportType) return;
            await exportDocxAsync(reportType, result.classified_news, null);
        });
    }

    // Обработчики кнопок обратной связи (👍/👎)
    container.querySelectorAll('.btn-feedback-yes, .btn-feedback-no').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const decision = btn.classList.contains('btn-feedback-yes') ? 'ДА' : 'НЕТ';
            const data = {
                caption: btn.dataset.caption,
                text_preview: btn.dataset.text,
                reasoning: btn.dataset.reasoning,
                source_name: btn.dataset.source,
                report_type: btn.dataset.reportType,
                decision: decision,
            };
            try {
                const resp = await fetch('/api/knowledge', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(data),
                });
                const res = await resp.json();
                if (res.ok) {
                    btn.closest('.pipeline-llm-card').style.opacity = '0.5';
                    btn.disabled = true;
                    showToast(`Сохранено как ${decision}`, 'success');
                } else {
                    showToast(res.error || 'Ошибка', 'error');
                }
            } catch (err) {
                showToast('Ошибка сети', 'error');
            }
        });
    });

    // Кнопка "Сохранить все решения LLM"
    const btnSaveAll = $('#btnPipelineSaveAll');
    if (btnSaveAll && result.llm_decisions) {
        btnSaveAll.addEventListener('click', async () => {
            const pipelineType = $('#pipelineType')?.value || 'Экономика';
            const decisions = result.llm_decisions.map(d => ({
                caption: d.caption || '',
                text_preview: d.text_preview || '',
                reasoning: d.reasoning || '',
                source_name: d.source_name || '',
                decision: d.decision,
            }));
            try {
                const resp = await fetch('/api/knowledge/batch', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ decisions, report_type: pipelineType }),
                });
                const res = await resp.json();
                if (res.ok) {
                    showToast(`Добавлено ${res.added} примеров в базу знаний`, 'success');
                    btnSaveAll.disabled = true;
                    btnSaveAll.innerHTML = '<i class="fa-solid fa-check"></i> Сохранено';
                } else {
                    showToast(res.error || 'Ошибка', 'error');
                }
            } catch (err) {
                showToast('Ошибка сети', 'error');
            }
        });
    }
}

// ═══ База знаний ════════════════════════════════════════════════
async function loadKnowledgeBase() {
    const typeFilter = $('#knowledgeTypeFilter')?.value || '';
    const decisionFilter = $('#knowledgeDecisionFilter')?.value || '';
    const params = new URLSearchParams();
    if (typeFilter) params.set('report_type', typeFilter);
    if (decisionFilter) params.set('decision', decisionFilter);

    try {
        const resp = await fetch('/api/knowledge?' + params.toString());
        const data = await resp.json();
        renderKnowledgeBase(data.examples || [], data.stats || {});
    } catch (err) {
        showToast('Ошибка загрузки базы знаний', 'error');
    }
}

function renderKnowledgeBase(examples, stats) {
    // Статистика
    const statsEl = $('#knowledgeStats');
    if (statsEl && stats) {
        let statsHtml = '';
        for (const [type, s] of Object.entries(stats)) {
            statsHtml += `<span style="margin-right:12px;"><strong>${type}:</strong> ${s.yes} ДА / ${s.no} НЕТ (${s.total})</span>`;
        }
        statsEl.innerHTML = statsHtml;
    }

    const container = $('#knowledgeList');
    if (!container) return;

    if (!examples || examples.length === 0) {
        container.innerHTML = `
            <div class="empty-state">
                <i class="fa-solid fa-brain"></i>
                <p>База знаний пуста. Используйте LLM Pipeline и кнопки 👍/👎 для наполнения.</p>
            </div>`;
        return;
    }

    let html = `<div class="knowledge-table-wrap" style="overflow-x:auto;">
    <table class="knowledge-table" style="width:100%;border-collapse:collapse;font-size:13px;">
        <thead>
            <tr style="text-align:left;border-bottom:2px solid var(--border);">
                <th style="padding:8px;width:90px;">Решение</th>
                <th style="padding:8px;width:110px;">Тип</th>
                <th style="padding:8px;">Заголовок</th>
                <th style="padding:8px;width:200px;">Пояснение</th>
                <th style="padding:8px;width:100px;">Источник</th>
                <th style="padding:8px;width:130px;">Дата</th>
                <th style="padding:8px;width:80px;">Действия</th>
            </tr>
        </thead>
        <tbody>`;

    examples.forEach(ex => {
        const badge = ex.decision === 'ДА' ? 'badge-yes' : 'badge-no';
        const dt = ex.created_at ? new Date(ex.created_at).toLocaleString('ru-RU') : '';
        html += `
        <tr style="border-bottom:1px solid var(--border);" data-id="${ex.id}">
            <td style="padding:6px 8px;"><span class="badge ${badge}">${escapeHtml(ex.decision)}</span></td>
            <td style="padding:6px 8px;">${escapeHtml(ex.report_type)}</td>
            <td style="padding:6px 8px;" title="${escapeHtml(ex.text_preview || '')}">${escapeHtml(ex.caption)}</td>
            <td style="padding:6px 8px;color:var(--text-secondary);font-size:12px;">${escapeHtml(ex.reasoning || '')}</td>
            <td style="padding:6px 8px;">${escapeHtml(ex.source_name || '')}</td>
            <td style="padding:6px 8px;font-size:11px;color:var(--text-secondary);">${dt}</td>
            <td style="padding:6px 8px;">
                <button class="btn btn-xs btn-toggle-example" data-id="${ex.id}" data-active="${ex.is_active}" title="${ex.is_active ? 'Деактивировать' : 'Активировать'}">
                    ${ex.is_active ? '🟢' : '⚪'}
                </button>
                <button class="btn btn-xs btn-delete-example" data-id="${ex.id}" title="Удалить">🗑️</button>
            </td>
        </tr>`;
    });

    html += '</tbody></table></div>';
    container.innerHTML = html;

    // Обработчики
    container.querySelectorAll('.btn-toggle-example').forEach(btn => {
        btn.addEventListener('click', async () => {
            const id = btn.dataset.id;
            const isActive = btn.dataset.active === 'true';
            try {
                const resp = await fetch(`/api/knowledge/${id}`, {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ is_active: !isActive }),
                });
                if (resp.ok) {
                    loadKnowledgeBase();
                }
            } catch (err) {
                showToast('Ошибка', 'error');
            }
        });
    });

    container.querySelectorAll('.btn-delete-example').forEach(btn => {
        btn.addEventListener('click', async () => {
            const id = btn.dataset.id;
            if (!confirm('Удалить этот пример из базы знаний?')) return;
            try {
                const resp = await fetch(`/api/knowledge/${id}`, { method: 'DELETE' });
                if (resp.ok) {
                    showToast('Удалено', 'success');
                    loadKnowledgeBase();
                }
            } catch (err) {
                showToast('Ошибка', 'error');
            }
        });
    });
}

// === RAG: сканирование DOCX-отчётов ===
function startRagScan() {
    const btn = $('#btnRagScan');
    const info = $('#ragStatsInfo');
    if (btn) btn.disabled = true;
    if (info) info.textContent = 'Сканирование запущено...';

    fetch('/api/rag/scan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
        .then(r => r.json())
        .then(data => {
            if (data.error) {
                if (info) info.textContent = 'Ошибка: ' + data.error;
                if (btn) btn.disabled = false;
                return;
            }
            if (data.task_id) {
                pollRagTask(data.task_id);
            } else {
                if (info) info.textContent = data.message || 'Готово';
                if (btn) btn.disabled = false;
            }
        })
        .catch(err => {
            if (info) info.textContent = 'Ошибка: ' + err.message;
            if (btn) btn.disabled = false;
        });
}

function pollRagTask(taskId) {
    const info = $('#ragStatsInfo');
    const btn = $('#btnRagScan');
    const btnReindex = $('#btnRagReindex');

    fetch(`/api/tasks/${taskId}`)
        .then(r => r.json())
        .then(data => {
            if (data.status === 'running') {
                if (info) info.textContent = data.message || `Прогресс: ${data.progress || 0}%`;
                setTimeout(() => pollRagTask(taskId), 2000);
            } else if (data.status === 'completed') {
                const res = data.result || {};
                const emb = res.with_embeddings ? `, с эмбеддингами: ${res.with_embeddings}` : '';
                if (info) info.textContent = `Готово: ${res.entries || 0} новых заголовков из ${res.files || 0} файлов (всего в БД: ${res.total_in_db || 0}${emb})`;
                if (btn) btn.disabled = false;
                if (btnReindex) btnReindex.disabled = false;
            } else {
                if (info) info.textContent = 'Ошибка: ' + (data.error || 'неизвестная ошибка');
                if (btn) btn.disabled = false;
                if (btnReindex) btnReindex.disabled = false;
            }
        })
        .catch(() => {
            setTimeout(() => pollRagTask(taskId), 3000);
        });
}

function loadRagStats() {
    const info = $('#ragStatsInfo');
    if (info) info.textContent = 'Загрузка...';

    fetch('/api/rag/stats')
        .then(r => r.json())
        .then(data => {
            if (data.error) {
                if (info) info.textContent = 'Ошибка: ' + data.error;
                return;
            }
            const parts = [];
            if (data.by_type) {
                for (const [type, count] of Object.entries(data.by_type)) {
                    if (count > 0) parts.push(`${type}: ${count}`);
                }
            }
            const embInfo = data.with_embeddings != null ? `, эмбеддинги: ${data.with_embeddings}` : '';
            if (info) info.textContent = data.total === 0
                ? 'База пуста — нажмите «Сканировать»'
                : `Всего: ${data.total} заголовков (${parts.join(', ')}${embInfo})`;
        })
        .catch(err => {
            if (info) info.textContent = 'Ошибка: ' + err.message;
        });
}

function startRagReindex() {
    const btn = $('#btnRagReindex');
    const info = $('#ragStatsInfo');
    if (btn) btn.disabled = true;
    if (info) info.textContent = 'Генерация эмбеддингов...';

    fetch('/api/rag/reindex', { method: 'POST', headers: { 'Content-Type': 'application/json' } })
        .then(r => r.json())
        .then(data => {
            if (data.error) {
                if (info) info.textContent = 'Ошибка: ' + data.error;
                if (btn) btn.disabled = false;
                return;
            }
            if (data.task_id) {
                pollRagTask(data.task_id);
            }
        })
        .catch(err => {
            if (info) info.textContent = 'Ошибка: ' + err.message;
            if (btn) btn.disabled = false;
        });
}

// ═══ Авто-режим (расписания) ═════════════════════════════════
async function loadSchedules() {
    const container = $('#scheduleList');
    if (!container) return;
    try {
        const resp = await fetch('/api/schedule');
        const data = await resp.json();
        const schedules = data.schedules || [];
        if (schedules.length === 0) {
            container.innerHTML = '<div style="color:var(--text-muted);padding:8px 0;">Нет активных расписаний</div>';
            return;
        }
        container.innerHTML = schedules.map(s => `
            <div style="display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--border-color);">
                <span class="badge ${s.active ? 'badge-yes' : 'badge-no'}" style="font-size:10px;">${s.active ? 'ВКЛ' : 'ВЫКЛ'}</span>
                <strong>${escapeHtml(s.report_type)}</strong>
                <span style="color:var(--accent);">${escapeHtml(s.time)}</span>
                <span style="color:var(--text-muted);">(${s.hours_back}ч назад)</span>
                <span style="color:var(--text-muted);font-size:11px;">создал: ${escapeHtml(s.created_by || '')}</span>
                <div style="margin-left:auto;display:flex;gap:4px;">
                    <button class="btn btn-xs btn-outline" onclick="toggleSchedule('${s.id}', ${!s.active})" title="${s.active ? 'Выключить' : 'Включить'}">
                        <i class="fa-solid fa-${s.active ? 'pause' : 'play'}"></i>
                    </button>
                    <button class="btn btn-xs btn-outline btn-danger" onclick="deleteSchedule('${s.id}')" title="Удалить">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `).join('');
    } catch (e) {
        container.innerHTML = `<div style="color:var(--danger);">Ошибка: ${escapeHtml(e.message)}</div>`;
    }
}

async function addSchedule() {
    const reportType = $('#autoReportType')?.value || 'Экономика';
    const time = $('#autoTime')?.value || '09:00';
    const hoursBack = parseInt($('#autoHoursBack')?.value || '6');

    try {
        const resp = await fetch('/api/schedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                report_type: reportType,
                time: time,
                hours_back: hoursBack,
                skip_grouping: $('#skipGrouping')?.checked || false,
                clean_text: $('#cleanText')?.checked || false,
            }),
        });
        const data = await resp.json();
        if (data.ok) {
            showToast(`Расписание добавлено: ${reportType} в ${time}`, 'success');
            loadSchedules();
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function toggleSchedule(id, active) {
    try {
        await fetch(`/api/schedule/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ active }),
        });
        loadSchedules();
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function deleteSchedule(id) {
    if (!confirm('Удалить это расписание?')) return;
    try {
        await fetch(`/api/schedule/${id}`, { method: 'DELETE' });
        showToast('Расписание удалено', 'success');
        loadSchedules();
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function runScheduleNow() {
    const reportType = $('#autoReportType')?.value || 'Экономика';
    const hoursBack = parseInt($('#autoHoursBack')?.value || '6');

    showToast(`Запуск авто-сводки «${reportType}» (${hoursBack}ч назад)…`, 'info');

    try {
        const resp = await fetch('/api/schedule/run_now', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                report_type: reportType,
                hours_back: hoursBack,
                skip_grouping: $('#skipGrouping')?.checked || false,
                clean_text: $('#cleanText')?.checked || false,
            }),
        });
        const data = await resp.json();
        if (data.ok) {
            // Показываем прогресс
            const progressDiv = $('#pipelineProgress');
            if (progressDiv) progressDiv.style.display = 'block';
            resetPipelineProgress();
            subscribeToPipeline(data.task_id);
        } else {
            showToast(data.error || 'Ошибка', 'error');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

// Инициализация обработчиков базы знаний
// ═══ Настройки ══════════════════════════════════════════════════
let _settingsDefaults = {};
let _savedMlThresholds = {};

async function updateMlThresholdFromSettings() {
    const reportType = $('#pipelineType')?.value || 'Экономика';
    // Если ещё не загружены — подгрузим
    if (!Object.keys(_savedMlThresholds).length) {
        try {
            const resp = await fetch('/api/settings');
            const data = await resp.json();
            _savedMlThresholds = data.ml_thresholds || {};
        } catch { return; }
    }
    const val = _savedMlThresholds[reportType];
    if (val !== undefined) {
        const pct = Math.round(val * 100);
        const slider = $('#mlThreshold');
        if (slider) {
            slider.value = pct;
            const label = $('#mlThresholdVal');
            if (label) label.textContent = pct + '%';
        }
    }
}

async function loadSettings() {
    try {
        const resp = await fetch('/api/settings');
        const data = await resp.json();

        _settingsDefaults = data.default_prompts || {};
        _savedMlThresholds = data.ml_thresholds || {};

        // ML-пороги
        const th = data.ml_thresholds || {};
        setSlider('thEconomy', Math.round((th['Экономика'] || 0.75) * 100));
        setSlider('thSmi', Math.round((th['Обзор СМИ'] || 0.75) * 100));
        setSlider('thChp', Math.round((th['ЧП'] || 0.75) * 100));

        // Таймауты
        const to = data.timeouts || {};
        setInput('toClassify', to.llm_classify || 600);
        setInput('toDedup', to.llm_dedup || 120);
        setInput('toSummary', to.llm_summary || 300);
        setInput('toClean', to.llm_clean || 180);
        setInput('toEmbed', to.embeddings || 120);

        // Промпты
        const cp = data.custom_prompts || {};
        setTextarea('promptEconomy', cp['Экономика'] || '');
        setTextarea('promptSmi', cp['Обзор СМИ'] || '');
        setTextarea('promptChp', cp['ЧП'] || '');
    } catch (e) {
        showToast('Ошибка загрузки настроек: ' + e.message, 'error');
    }
}

function setSlider(id, val) {
    const el = $('#' + id);
    if (el) {
        el.value = val;
        const valEl = $('#' + id + 'Val');
        if (valEl) valEl.textContent = val + '%';
    }
}

function setInput(id, val) {
    const el = $('#' + id);
    if (el) el.value = val;
}

function setTextarea(id, val) {
    const el = $('#' + id);
    if (el) el.value = val;
}

async function saveSettings() {
    const payload = {
        ml_thresholds: {
            'Экономика': ($('#thEconomy')?.value || 75) / 100,
            'Обзор СМИ': ($('#thSmi')?.value || 75) / 100,
            'ЧП': ($('#thChp')?.value || 75) / 100,
        },
        timeouts: {
            llm_classify: parseInt($('#toClassify')?.value) || 600,
            llm_dedup: parseInt($('#toDedup')?.value) || 120,
            llm_summary: parseInt($('#toSummary')?.value) || 300,
            llm_clean: parseInt($('#toClean')?.value) || 180,
            embeddings: parseInt($('#toEmbed')?.value) || 120,
        },
        custom_prompts: {
            'Экономика': ($('#promptEconomy')?.value || '').trim(),
            'Обзор СМИ': ($('#promptSmi')?.value || '').trim(),
            'ЧП': ($('#promptChp')?.value || '').trim(),
        },
    };

    // Убираем пустые промпты (= будет использован дефолт)
    for (const key of Object.keys(payload.custom_prompts)) {
        if (!payload.custom_prompts[key]) delete payload.custom_prompts[key];
    }

    try {
        const resp = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (data.ok) {
            showToast('Настройки сохранены', 'success');
        } else {
            showToast(data.error || 'Ошибка сохранения', 'error');
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

async function resetSettingsKey(key) {
    try {
        const resp = await fetch('/api/settings/reset', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key }),
        });
        const data = await resp.json();
        if (data.ok) {
            showToast('Настройки сброшены', 'success');
            loadSettings();
        }
    } catch (e) {
        showToast('Ошибка: ' + e.message, 'error');
    }
}

function loadDefaultPrompt(reportType) {
    const idMap = { 'Экономика': 'promptEconomy', 'Обзор СМИ': 'promptSmi', 'ЧП': 'promptChp' };
    const id = idMap[reportType];
    if (id && _settingsDefaults[reportType]) {
        const el = $('#' + id);
        if (el) el.value = _settingsDefaults[reportType];
        showToast(`Загружен дефолтный промпт для «${reportType}»`, 'info');
    }
}

document.addEventListener('DOMContentLoaded', () => {
    const btnRefresh = $('#btnRefreshKnowledge');
    if (btnRefresh) btnRefresh.addEventListener('click', loadKnowledgeBase);

    const typeFilter = $('#knowledgeTypeFilter');
    if (typeFilter) typeFilter.addEventListener('change', loadKnowledgeBase);

    const decisionFilter = $('#knowledgeDecisionFilter');
    if (decisionFilter) decisionFilter.addEventListener('change', loadKnowledgeBase);

    // RAG
    const btnRagScan = $('#btnRagScan');
    if (btnRagScan) btnRagScan.addEventListener('click', startRagScan);

    const btnRagReindex = $('#btnRagReindex');
    if (btnRagReindex) btnRagReindex.addEventListener('click', startRagReindex);

    const btnRagStats = $('#btnRagStats');
    if (btnRagStats) btnRagStats.addEventListener('click', loadRagStats);

    // Настройки
    const btnSave = $('#btnSaveSettings');
    if (btnSave) btnSave.addEventListener('click', saveSettings);

    const btnResetTh = $('#btnResetThresholds');
    if (btnResetTh) btnResetTh.addEventListener('click', () => resetSettingsKey('ml_thresholds'));

    const btnResetTo = $('#btnResetTimeouts');
    if (btnResetTo) btnResetTo.addEventListener('click', () => resetSettingsKey('timeouts'));

    const btnResetPr = $('#btnResetPrompts');
    if (btnResetPr) btnResetPr.addEventListener('click', () => resetSettingsKey('custom_prompts'));

    const btnResetAll = $('#btnResetAll');
    if (btnResetAll) btnResetAll.addEventListener('click', () => {
        if (confirm('Сбросить ВСЕ настройки к дефолтным значениям?')) {
            resetSettingsKey('all');
        }
    });
});
