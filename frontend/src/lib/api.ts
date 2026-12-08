export interface NewsItem {
  text: string | null
  load_date: string
  pub_date: string
  caption: string | null
  source_id: number
  source_name: string
  text_preview: string | null
}

export interface Me {
  id: number
  username: string
  full_name: string
  role?: string
  created_at: string
}

export interface TaskState {
  id: string
  name: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'interrupted'
  progress: number
  message: string
  result?: unknown
  error?: string | null
  user_id?: number | null
}

export interface Schedule {
  id: string
  report_type: string
  time: string
  hours_back: number
  active: boolean
  created_by: string
  last_status?: string
  last_error?: string
  last_fired_at?: string
}

export interface KnowledgeExample {
  id: number
  report_type: string
  decision: string
  caption: string
  text_preview?: string
  reasoning?: string
  source_name?: string
  user?: string
  created_at?: string
  is_active?: boolean
}

export interface ArchiveEntry {
  id: number
  user: string
  user_id: number
  report_type: string
  file_name: string
  save_path?: string | null
  news_count: number
  status: string
  error_message?: string | null
  created_at: string
}

export interface UserRow {
  id: number
  username: string
  full_name: string
  role: string
  created_at: string
  is_active?: boolean
}

export interface SettingsPayload {
  ml_thresholds: Record<string, number>
  timeouts: Record<string, number>
  custom_prompts: Record<string, string>
  default_prompts: Record<string, string>
  defaults: {
    ml_thresholds: Record<string, number>
    timeouts: Record<string, number>
  }
}

export interface RagStats {
  total: number
  with_embeddings: number
  by_type: Record<string, number>
}

export function getCsrf(): string {
  return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') ?? ''
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const method = (init.method ?? 'GET').toUpperCase()

  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    headers.set('X-CSRFToken', getCsrf())
  }

  const res = await fetch(path, { ...init, headers, credentials: 'same-origin' })
  const data = await res.json().catch(() => ({}))

  if (!res.ok) {
    throw new Error((data as { error?: string }).error || `HTTP ${res.status}`)
  }
  return data as T
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

// ─── Новости ─────────────────────────────────────────────────
export interface NewsStats {
  ok: boolean
  today: number
  error: string
}

export function getNewsStats() {
  return api<NewsStats>('/api/news/stats')
}

export async function getNews(params: {
  start: string
  end: string
  sources?: number[]
  search?: string
}): Promise<NewsItem[]> {
  const qs = new URLSearchParams({ start: params.start, end: params.end })
  if (params.search) qs.set('search', params.search)
  for (const id of params.sources ?? []) qs.append('sources[]', String(id))

  const data = await api<{ news: NewsItem[]; count: number }>(`/api/news?${qs}`)
  return data.news
}

export async function getSources(): Promise<Record<string, string>> {
  const data = await api<{ sources: Record<string, string> }>('/api/sources')
  return data.sources
}

// ─── Классификация и pipeline ────────────────────────────────
export interface ClassifyResult {
  results: Array<{
    id: number
    caption: string
    source_name: string
    pub_date: string
    probability: number
    decision: string
    reasoning: string
  }>
  classified_news: NewsItem[]
  stage1_count: number
  final_count: number
  llm_results?: Array<{ id: number; decision: string; reasoning: string }>
  llm_warning?: string
}

export function classifyNews(body: {
  news: unknown[]
  report_type: string
  threshold: number
  use_llm: boolean
  include_rejected?: boolean
}) {
  return post<ClassifyResult>('/api/classify', body)
}

export function classifyForReport(body: { news: unknown[]; report_type: string }) {
  return post<{ classified_news: Record<string, unknown[]>; rubrics: string[] }>(
    '/api/classify_for_report',
    body,
  )
}

export function runPipeline(body: {
  news: unknown[]
  report_type: string
  ml_threshold: number
  group_threshold: number
  rag_threshold: number
  skip_grouping: boolean
  clean_text: boolean
}) {
  return post<{ ok: boolean; task_id: string }>('/api/pipeline', body)
}

export function exportDocx(body: {
  report_type: string
  classified_news?: Record<string, unknown[]>
  news?: unknown[]
}) {
  return post<{ ok: boolean; save_path: string | null; warning?: string }>('/api/export', body)
}

export function exportAsync(body: {
  report_type: string
  classified_news?: Record<string, unknown[]>
  news?: unknown[]
}) {
  return post<{ ok: boolean; task_id: string }>('/api/export_async', body)
}

// ─── Задачи ──────────────────────────────────────────────────
export function getTask(id: string) {
  return api<TaskState>(`/api/tasks/${id}`)
}

export function getTasks(includeSystem = false) {
  const qs = includeSystem ? '?include_system=1' : ''
  return api<{ tasks: TaskState[] }>(`/api/tasks${qs}`)
}

// ─── Расписания ──────────────────────────────────────────────
export function getSchedules() {
  return api<{ schedules: Schedule[] }>('/api/schedule')
}

export function createSchedule(body: Record<string, unknown>) {
  return post<{ ok: boolean; id: string }>('/api/schedule', body)
}

export function updateSchedule(id: string, body: Record<string, unknown>) {
  return api<{ ok: boolean }>(`/api/schedule/${id}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deleteSchedule(id: string) {
  return api<{ ok: boolean }>(`/api/schedule/${id}`, { method: 'DELETE' })
}

export function runScheduleNow(body: Record<string, unknown>) {
  return post<{ ok: boolean; task_id: string }>('/api/schedule/run_now', body)
}

// ─── База знаний ─────────────────────────────────────────────
export function getKnowledge(params?: {
  report_type?: string
  decision?: string
  active_only?: boolean
}) {
  const qs = new URLSearchParams()
  if (params?.report_type) qs.set('report_type', params.report_type)
  if (params?.decision) qs.set('decision', params.decision)
  if (params?.active_only === false) qs.set('active_only', '0')
  return api<{
    examples: KnowledgeExample[]
    stats: Record<string, { yes: number; no: number; total: number }>
  }>(`/api/knowledge?${qs}`)
}

export function addKnowledge(example: Record<string, unknown>) {
  return post<{ ok: boolean; added: number }>('/api/knowledge', { examples: [example] })
}

export function updateKnowledge(id: number, body: Record<string, unknown>) {
  return api<{ ok: boolean; example: KnowledgeExample }>(`/api/knowledge/${id}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deleteKnowledge(id: number) {
  return api<{ ok: boolean }>(`/api/knowledge/${id}`, { method: 'DELETE' })
}

export function addKnowledgeBatch(decisions: unknown[], reportType: string) {
  return post<{ ok: boolean; added: number }>('/api/knowledge/batch', {
    decisions,
    report_type: reportType,
  })
}

// ─── Сохранённые фильтры источников ────────────────────────────
export function getFilters() {
  return api<{ filters: Record<string, number[]> }>('/api/filters')
}

export function createFilter(name: string, sources: number[]) {
  return post<{ ok: boolean }>('/api/filters', { name, sources })
}

export function deleteFilter(name: string) {
  return api<{ ok: boolean }>(`/api/filters/${encodeURIComponent(name)}`, { method: 'DELETE' })
}

// ─── Telegram-каталог (TG Atlas) ─────────────────────────────
export interface TgChannel {
  id: number
  username: string
  name: string
  category: string
  subcategory: string
  topic: string
  topic_label: string
  topic_group: string
  topic_group_label: string
  topic_path?: string[]
  topic_suggested?: string
  topic_score?: number | null
  topic_source?: string
  classification_version?: string
  secondary_topics?: string[]
  geography_country?: string
  geography_regions?: string[]
  geography_scope?: string
  geography_relevance?: string
  topic_review_required?: boolean
  country: string
  region: string
  region_hint: string
  channel_type: string
  source: string
  description: string
  subscribers: number
  is_active: boolean
  telegram_id: number | null
  last_meta_at: string
  tg_last_sync_at: string | null
  tg_last_message_id: number | null
  tg_last_error: string
  tg_monitor: boolean
  tg_interval_min: number
  url: string
}

export interface TgPost {
  id: number
  channel_id: number
  channel_username: string
  tg_message_id: number
  url: string
  text: string
  title: string
  posted_at: string
  views: number
  spam_score: number | null
  spam_label: string
  spam_reasons: string
  ai_score: number | null
  ai_label: string
  ai_reasons: string
}

export interface TgStats {
  total: number
  posts: number
  subscribers: number
  by_type: Record<string, number>
  top_regions: Array<{ region: string; count: number }>
  top_subcategories: Array<{ subcategory: string; count: number }>
}

export interface TgFilters {
  regions: string[]
  subcategories: string[]
  types: string[]
  groups: Array<{ id: string; label: string; count: number }>
  topics: Array<{ id: string; label: string; count: number; group?: string }>
}

export function getTgStats() {
  return api<TgStats>('/api/tg/stats')
}

export function getTgFilters() {
  return api<TgFilters>('/api/tg/filters')
}

export function getTgChannels(params: {
  q?: string
  region?: string
  subcategory?: string
  group?: string
  topic?: string
  channel_type?: string
  min_subs?: number
  sort?: string
  page?: number
  per_page?: number
}) {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '' && v !== 0) qs.set(k, String(v))
  })
  return api<{
    channels: TgChannel[]
    total: number
    page: number
    per_page: number
  }>(`/api/tg/channels?${qs}`)
}

export interface TgMapNode {
  username: string
  name: string
  subscribers: number
  subcategory: string
  topic?: string
  topic_label?: string
  topic_group?: string
  topic_group_label?: string
  cluster?: number | string
  region: string
  channel_type: string
  x: number
  y: number
  radius?: number
  neighbourhood?: string
  color?: string
}

export interface TgMapGroup {
  name: string
  label?: string
  kind?: string
  count: number
  x: number
  y: number
}

export interface TgMapCluster {
  id: string
  label: string
  color: string
  count: number
  cx: number
  cy: number
  labelY: number
  x?: number
  y?: number
  width?: number
  height?: number
}

export interface TgMapCloud {
  id: string
  cluster: string
  label: string
  color: string
  count: number
  x: number
  y: number
  radius: number
  labelY: number
  outline: Array<{ x: number; y: number }>
}

export interface TgMapResponse {
  mode: string
  nodes: TgMapNode[]
  groups?: TgMapGroup[]
  clusters?: TgMapCluster[]
  clouds?: TgMapCloud[]
  width?: number
  height?: number
}

export function getTgMap(mode: 'topics' | 'regions' | 'semantic') {
  return api<TgMapResponse>(`/api/tg/map?mode=${mode}`)
}

export function getTgChannel(username: string) {
  return api<TgChannel & { posts: TgPost[]; posts_total: number }>(
    `/api/tg/channels/${encodeURIComponent(username)}`,
  )
}

// ─── Парсеры новостей ────────────────────────────────────────
export interface ParserSource {
  id: number
  name: string
  path: string
  kind: string
  source_id: number | null
  enabled: boolean
  interval_min: number
  schedule_times: string
  schedules: string[]
  last_run_at: string | null
  last_status: string
  last_added: number
  last_error: string
}

export interface ParserRun {
  id: number
  source_id: number
  started_at: string | null
  finished_at: string | null
  status: string
  added: number
  duplicates: number
  error: string
  log?: string
}

export function getParsers() {
  return api<{ sources: ParserSource[]; runs: ParserRun[] }>('/api/parsers')
}

export function runParsers(sourceIds?: number | number[]) {
  const body = Array.isArray(sourceIds) ? { source_ids: sourceIds } : { source_id: sourceIds }
  return post<{ ok: boolean; task_id: string }>('/api/parsers/run', body)
}

export function setParserEnabled(id: number, enabled: boolean) {
  return api<ParserSource>(`/api/parsers/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ enabled }),
  })
}

export function updateParser(id: number, patch: {
  enabled?: boolean
  schedule_times?: string
  interval_min?: number
  name?: string
  path?: string
  kind?: string
}) {
  return api<ParserSource>(`/api/parsers/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}

export function createParser(data: {
  name: string
  path: string
  kind?: string
  interval_min?: number
  times?: string[]
}) {
  return post<ParserSource>('/api/parsers', data)
}

export function deleteParser(id: number) {
  return api<{ ok: boolean }>(`/api/parsers/${id}`, { method: 'DELETE' })
}

export function setParserSchedule(id: number, times: string[]) {
  return api<ParserSource>(`/api/parsers/${id}/schedule`, {
    method: 'PUT',
    body: JSON.stringify({ times }),
  })
}

export function getParserDbStatus() {
  return api<{ ok: boolean; host: string; database: string; user: string; error: string }>(
    '/api/parsers/db-status',
  )
}

export function cleanupParserDuplicates() {
  return post<{ ok: boolean; deleted: number }>('/api/parsers/cleanup-duplicates')
}

export function getParserRun(id: number) {
  return api<ParserRun & { log: string }>(`/api/parsers/runs/${id}`)
}

// ─── Лента постов Telegram ───────────────────────────────────
export function getTgPosts(params: {
  channel?: string
  q?: string
  spam?: string
  ai?: string
  page?: number
  per_page?: number
}) {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '' && v !== 0) qs.set(k, String(v))
  })
  return api<{ posts: TgPost[]; total: number; page: number; per_page: number }>(
    `/api/tg/posts?${qs}`,
  )
}

export function moderateTgPost(id: number, label: 'spam' | 'review' | 'clean') {
  return post<TgPost>(`/api/tg/posts/${id}/spam`, { label })
}

export function syncTgPosts(limit?: number) {
  return post<{ ok: boolean; task_id: string }>('/api/tg/posts/sync', { limit })
}

export interface TgPostStats {
  total: number
  today: number
  monitored: number
  errors: number
  synced: number
  last_sync: string | null
  spam: number
  review: number
  clean: number
  unchecked: number
  ai: number
  ai_review: number
  ai_human: number
  ai_unchecked: number
}

export interface TgPostSettings {
  transport: string
  mirrors: string[]
  relay_url: string
  batch: number
  interval_min: number
}

export interface TgMonitorChannel extends TgChannel {
  post_count: number
}

export function getTgPostStats() {
  return api<TgPostStats>('/api/tg/posts/stats')
}

export function getTgPostSettings() {
  return api<TgPostSettings>('/api/tg/posts/settings')
}

export function getTgMonitor(params: { q?: string; page?: number; per_page?: number }) {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '') qs.set(k, String(v))
  })
  return api<{ channels: TgMonitorChannel[]; total: number; page: number; per_page: number }>(
    `/api/tg/monitor?${qs}`,
  )
}

export function updateTgChannel(id: number, patch: { tg_monitor?: boolean; tg_interval_min?: number }) {
  return api<TgChannel>(`/api/tg/channels/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}

export function syncTgChannel(id: number) {
  return post<{ ok: boolean; added: number; updated: number; channel: TgChannel }>(
    `/api/tg/channels/${id}/sync`,
  )
}

// ─── Архив ───────────────────────────────────────────────────
export function getArchive(page = 1, perPage = 50) {
  return api<{ archive: ArchiveEntry[]; total: number; page: number; per_page: number }>(
    `/api/archive?page=${page}&per_page=${perPage}`,
  )
}

// ─── Отчёты (в памяти) ───────────────────────────────────────
export function getReports() {
  return api<{ reports: string[] }>('/api/reports')
}

export function getReport(name: string) {
  return api<{ name: string; news: NewsItem[] }>(`/api/reports/${encodeURIComponent(name)}`)
}

export function createReport(name: string, news: unknown[]) {
  return post<{ ok: boolean; name: string }>('/api/reports', { name, news })
}

export function deleteReport(name: string) {
  return api<{ ok: boolean }>(`/api/reports/${encodeURIComponent(name)}`, { method: 'DELETE' })
}

export function addNewsToReport(name: string, news: unknown[]) {
  return post<{ ok: boolean; count: number }>(
    `/api/reports/${encodeURIComponent(name)}/add`,
    { news },
  )
}

// ─── Настройки ───────────────────────────────────────────────
export function getSettings() {
  return api<SettingsPayload>('/api/settings')
}

export function saveSettings(body: Record<string, unknown>) {
  return post<{ ok: boolean; updated: string[] }>('/api/settings', body)
}

export function resetSettings(key: string) {
  return post<{ ok: boolean }>('/api/settings/reset', { key })
}

// ─── RAG ─────────────────────────────────────────────────────
export function getRagStats() {
  return api<RagStats>('/api/rag/stats')
}

export function ragAction(action: 'scan' | 'reindex' | 'cleanup' | 'full-reindex') {
  return post<{ ok: boolean; task_id: string }>(`/api/rag/${action}`, {})
}

export function ragSearch(body: { headline: string; report_type?: string; top_n?: number }) {
  return post<{ results: unknown[] }>('/api/rag/search', body)
}

// ─── Пользователи ────────────────────────────────────────────
export function getUsers() {
  return api<{ users: UserRow[] }>('/api/users')
}

export function createUser(body: Record<string, unknown>) {
  return post<{ ok: boolean; user: UserRow }>('/api/users', body)
}

export function updateUser(id: number, body: Record<string, unknown>) {
  return api<{ ok: boolean; user: UserRow }>(`/api/users/${id}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deleteUser(id: number) {
  return api<{ ok: boolean }>(`/api/users/${id}`, { method: 'DELETE' })
}

// ─── Документация ────────────────────────────────────────────
export function getHelp(doc: 'user' | 'tech') {
  return api<{ html: string }>(`/api/help?doc=${doc}`)
}

// ─── Доставка сводок ─────────────────────────────────────────
export interface DeliverySyncTask {
  id: number
  keyword: string
  time: string
  active: boolean
  last_run_date: string
}

export interface DeliveryLog {
  id: number
  kind: 'email' | 'sync' | string
  target_date: string
  recipient: string
  status: string
  message: string
  detail: string
  created_at: string
  finished_at: string
}

export interface DeliveryOverview {
  smtp_configured: boolean
  smtp_host: string
  smtp_port: number
  smtp_user: string
  smtp_from: string
  mail_to: string[]
  source: string
  source_available: boolean
  sync_dest: string
  sync_dest_available: boolean
  sync_update_word: boolean
  email_keyword: string
  email_window: string
  tasks: DeliverySyncTask[]
  logs: DeliveryLog[]
}

export function getDelivery() {
  return api<DeliveryOverview>('/api/delivery')
}

export function sendDeliveryEmail(date: string, force = false, dryRun = false) {
  return post<{ ok: boolean; task_id: string }>('/api/delivery/email', {
    date,
    force,
    dry_run: dryRun,
  })
}

export function syncDeliveryNow(keyword: string, date: string) {
  return post<{ ok: boolean; task_id: string }>('/api/delivery/sync', {
    keyword,
    date,
  })
}

export function createDeliverySyncTask(data: {
  keyword: string
  time: string
  active?: boolean
}) {
  return post<DeliverySyncTask>('/api/delivery/sync-tasks', data)
}

export function updateDeliverySyncTask(
  id: number,
  patch: { keyword?: string; time?: string; active?: boolean },
) {
  return api<DeliverySyncTask>(`/api/delivery/sync-tasks/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}

export function deleteDeliverySyncTask(id: number) {
  return api<{ ok: boolean }>(`/api/delivery/sync-tasks/${id}`, { method: 'DELETE' })
}

export function testDeliverySmtp() {
  return post<{ ok: boolean; error?: string; host?: string; port?: number; user?: string }>(
    '/api/delivery/test-smtp',
  )
}

export function getDeliveryLogs(kind?: 'email' | 'sync', limit = 100) {
  const qs = new URLSearchParams({ limit: String(limit) })
  if (kind) qs.set('kind', kind)
  return api<{ logs: DeliveryLog[] }>(`/api/delivery/logs?${qs}`)
}

// ─── Выгрузка UIML в Spider ───────────────────────────────────
export interface UimlItem {
  id: number
  batch_id: number
  text_id: number
  file_name: string
  title: string
  source_name: string
  status: string
  error: string
  created_at: string
}

export interface UimlBatch {
  id: number
  batch_key: string
  trigger: 'auto' | 'manual' | string
  status: string
  news_count: number
  error_count: number
  encoding_fixed: number
  zip_name: string
  zip_path: string
  remote_path: string
  zip_size: number
  window_start: string
  window_end: string
  started_at: string
  finished_at: string
  duration_sec: number | null
  error: string
  details: Record<string, unknown>
  items?: UimlItem[]
}

export interface UimlOverview {
  ok: boolean
  is_admin: boolean
  enabled: boolean
  share: string
  share_available: boolean
  staging_dir: string
  window_hours: number
  quiet_minutes: number
  pending: number
  total_exported: number
  running: boolean
  last_batch: UimlBatch | null
  batches: UimlBatch[]
  last_parser_activity: string
  parser_active: number
  schedule_hint: string
}

export function getUiml() {
  return api<UimlOverview>('/api/uiml')
}

export function exportUimlNow() {
  return post<{ ok: boolean; task_id: string }>('/api/uiml/export')
}

// ─── Фокус-сводки ────────────────────────────────────────────────────────────
export interface FocusChannelDetail {
  username: string
  name: string
  subscribers: number
  topic_group_label?: string
}

export interface FocusRun {
  id: number
  focus_report_id: number
  slot: string
  status: string
  file_name: string
  save_path: string
  post_count: number
  post_ids: number[]
  error: string
  created_at: string
}

export interface FocusReport {
  id: number
  user_id: number
  owner: string
  owner_username: string
  name: string
  channels: string[]
  keywords: string[]
  channel_count: number
  keyword_count: number
  is_active: boolean
  last_slot: string
  last_run_at: string
  last_status: string
  last_error: string
  created_at: string
  updated_at: string
  channel_details?: FocusChannelDetail[]
  runs?: FocusRun[]
}

export interface FocusPost {
  id: number
  channel_username: string
  channel_name: string
  title: string
  text: string
  url: string
  posted_at: string
  posted_at_display: string
  views: number
  matched_keywords: string[]
}

export interface FocusPreview {
  posts: FocusPost[]
  total: number
  truncated: boolean
  start: string
  end: string
  start_display: string
  keywords: string[]
  channels: string[]
}

export interface FocusListResponse {
  reports: FocusReport[]
  is_admin: boolean
  limit: number | null
  used: number
  can_create: boolean
  schedule_times: string[]
}

export function getFocusReports() {
  return api<FocusListResponse>('/api/focus/reports')
}

export function getFocusReport(id: number) {
  return api<{ report: FocusReport }>(`/api/focus/reports/${id}`)
}

export function createFocusReport(data: {
  name: string
  channels: string[]
  keywords: string[]
}) {
  return post<{
    ok: boolean
    report: FocusReport
    used: number
    limit: number | null
    can_create: boolean
  }>('/api/focus/reports', data)
}

export function updateFocusReport(
  id: number,
  data: { name?: string; channels?: string[]; keywords?: string[]; is_active?: boolean },
) {
  return api<{ ok: boolean; report: FocusReport }>(`/api/focus/reports/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  })
}

export function deleteFocusReport(id: number) {
  return api<{ ok: boolean }>(`/api/focus/reports/${id}`, { method: 'DELETE' })
}

export function runFocusReport(id: number) {
  return post<{ ok: boolean; task_id: string; report: FocusReport }>(
    `/api/focus/reports/${id}/run`,
  )
}

export function previewFocusReport(id: number, hours = 24) {
  return api<FocusPreview>(`/api/focus/reports/${id}/preview?hours=${hours}`)
}

export function previewFocusDraft(data: {
  channels: string[]
  keywords: string[]
  hours?: number
}) {
  return post<FocusPreview>('/api/focus/preview', data)
}
