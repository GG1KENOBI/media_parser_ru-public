import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Archive,
  CheckCircle2,
  Clock,
  Loader2,
  Mail,
  Plus,
  RefreshCw,
  Server,
  Trash2,
  UploadCloud,
  XCircle,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  createDeliverySyncTask,
  deleteDeliverySyncTask,
  exportUimlNow,
  getDelivery,
  getUiml,
  sendDeliveryEmail,
  syncDeliveryNow,
  testDeliverySmtp,
  updateDeliverySyncTask,
  type DeliveryLog,
  type DeliveryOverview,
  type UimlBatch,
  type UimlOverview,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

function todayInput() {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function statusBadge(status: string) {
  if (status === 'success') {
    return (
      <Badge variant="default" className="gap-1">
        <CheckCircle2 className="h-3 w-3" /> успех
      </Badge>
    )
  }
  if (status === 'partial') {
    return <Badge variant="secondary">частично</Badge>
  }
  if (status === 'error') {
    return (
      <Badge variant="destructive" className="gap-1">
        <XCircle className="h-3 w-3" /> ошибка
      </Badge>
    )
  }
  if (status === 'running') {
    return (
      <Badge variant="outline" className="gap-1">
        <Loader2 className="h-3 w-3 animate-spin" /> выполняется
      </Badge>
    )
  }
  if (status === 'skipped') {
    return <Badge variant="secondary">пропущено</Badge>
  }
  if (status === 'empty') {
    return <Badge variant="outline">нет новостей</Badge>
  }
  return <Badge variant="outline">{status || '—'}</Badge>
}

function kindLabel(kind: string) {
  return kind === 'email' ? 'почта' : kind === 'sync' ? 'синхронизация' : kind
}

export default function Delivery() {
  const [overview, setOverview] = useState<DeliveryOverview | null>(null)
  const [uiml, setUiml] = useState<UimlOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [uimlBusy, setUimlBusy] = useState(false)
  const [tab, setTab] = useState<'email' | 'sync' | 'uiml' | 'logs'>('email')

  const [emailDate, setEmailDate] = useState(todayInput)
  const [force, setForce] = useState(false)
  const [emailBusy, setEmailBusy] = useState(false)

  const [syncDate, setSyncDate] = useState(todayInput)
  const [syncKeyword, setSyncKeyword] = useState('обзор')
  const [syncBusy, setSyncBusy] = useState(false)

  const [newKeyword, setNewKeyword] = useState('')
  const [newTime, setNewTime] = useState('')
  const [taskBusy, setTaskBusy] = useState(false)
  const [logKind, setLogKind] = useState<'' | 'email' | 'sync'>('')

  const load = useCallback(async () => {
    try {
      setOverview(await getDelivery())
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  const loadUiml = useCallback(async () => {
    try {
      setUiml(await getUiml())
    } catch (e) {
      toast.error((e as Error).message)
    }
  }, [])

  useEffect(() => {
    load()
    loadUiml()
  }, [load, loadUiml])

  useEffect(() => {
    if (tab !== 'uiml') return
    const id = window.setInterval(loadUiml, uiml?.running ? 3000 : 10000)
    return () => window.clearInterval(id)
  }, [tab, uiml?.running, loadUiml])

  const logs = useMemo(() => {
    const rows = overview?.logs ?? []
    return logKind ? rows.filter((x) => x.kind === logKind) : rows
  }, [overview, logKind])

  async function runEmail(dryRun: boolean) {
    setEmailBusy(true)
    try {
      await sendDeliveryEmail(emailDate, force, dryRun)
      toast.info(dryRun ? 'Проверка запущена (письма не отправляются)' : 'Отправка запущена')
      window.setTimeout(load, 2500)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setEmailBusy(false)
    }
  }

  async function checkSmtp() {
    setEmailBusy(true)
    try {
      const result = await testDeliverySmtp()
      if (result.ok) toast.success(`SMTP OK: ${result.user}@${result.host}:${result.port}`)
      else toast.error(result.error || 'SMTP недоступен')
      load()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setEmailBusy(false)
    }
  }

  async function runSync() {
    if (!syncKeyword.trim()) {
      toast.error('Укажите ключевое слово')
      return
    }
    setSyncBusy(true)
    try {
      await syncDeliveryNow(syncKeyword.trim(), syncDate)
      toast.info('Синхронизация запущена')
      window.setTimeout(load, 2500)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setSyncBusy(false)
    }
  }

  async function runUimlExport() {
    setUimlBusy(true)
    try {
      await exportUimlNow()
      toast.info('Выгрузка UIML запущена')
      window.setTimeout(loadUiml, 2000)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setUimlBusy(false)
    }
  }

  async function addTask() {
    if (!newKeyword.trim() || !newTime.trim()) {
      toast.error('Заполните ключевое слово и время')
      return
    }
    setTaskBusy(true)
    try {
      await createDeliverySyncTask({ keyword: newKeyword.trim(), time: newTime.trim(), active: true })
      setNewKeyword('')
      setNewTime('')
      toast.success('Задача добавлена')
      load()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setTaskBusy(false)
    }
  }

  async function toggleTask(id: number, active: boolean) {
    try {
      await updateDeliverySyncTask(id, { active })
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function removeTask(id: number) {
    if (!window.confirm('Удалить задачу синхронизации?')) return
    try {
      await deleteDeliverySyncTask(id)
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  const emailLogs = (overview?.logs ?? []).filter((x) => x.kind === 'email')
  const syncLogs = (overview?.logs ?? []).filter((x) => x.kind === 'sync')

  return (
    <>
      <PageHeader
        title="Доставка"
        description="Отправка сводок на почту и синхронизация DOCX на другой сервер"
      >
        <Badge variant={overview?.smtp_configured ? 'secondary' : 'destructive'}>
          SMTP: {overview?.smtp_configured ? 'настроен' : 'не настроен'}
        </Badge>
        <Badge variant={overview?.sync_dest_available ? 'secondary' : 'destructive'}>
          сервер: {overview?.sync_dest_available ? 'доступен' : 'недоступен'}
        </Badge>
        <Button size="sm" variant="outline" onClick={load} disabled={loading}>
          <RefreshCw className="h-3.5 w-3.5" /> Обновить
        </Button>
      </PageHeader>

      <div className="mb-3 flex items-center gap-1 rounded-md border border-border p-0.5 text-[11.5px]">
        {[
          ['email', 'Почта', Mail],
          ['sync', 'Синхронизация', Server],
          ['uiml', 'UIML', Archive],
          ['logs', 'Журнал', Clock],
        ].map(([key, label, Icon]) => (
          <button
            key={key as string}
            onClick={() => setTab(key as 'email' | 'sync' | 'logs')}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 transition-colors ${
              tab === key ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label as string}
          </button>
        ))}
      </div>

      {loading && !overview ? (
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Загрузка…
        </div>
      ) : !overview ? (
        <EmptyState icon={Mail} title="Нет данных" hint="Проверьте настройки доставки." />
      ) : (
        <>
          {tab === 'email' && (
            <>
              <div className="grid gap-3 lg:grid-cols-2">
                <section className="rounded-lg border border-border bg-card p-3">
                  <div className="mb-2 flex items-center gap-2 text-[12px] font-medium">
                    <Mail className="h-3.5 w-3.5" /> SMTP
                  </div>
                  <div className="space-y-1 text-[12px] text-muted-foreground">
                    <div>
                      Сервер: <span className="text-foreground">{overview.smtp_host}:{overview.smtp_port}</span>
                    </div>
                    <div>
                      Отправитель: <span className="text-foreground">{overview.smtp_from}</span>
                    </div>
                    <div>
                      Логин: <span className="text-foreground">{overview.smtp_user || '—'}</span>
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="mt-3"
                    onClick={checkSmtp}
                    disabled={emailBusy}
                  >
                    {emailBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                    Проверить SMTP
                  </Button>
                </section>
                <section className="rounded-lg border border-border bg-card p-3">
                  <div className="mb-2 text-[12px] font-medium">Получатели</div>
                  <div className="flex flex-wrap gap-1.5">
                    {overview.mail_to.map((address) => (
                      <Badge key={address} variant="secondary">{address}</Badge>
                    ))}
                    {overview.mail_to.length === 0 && (
                      <span className="text-[12px] text-muted-foreground">Не заданы</span>
                    )}
                  </div>
                  <div className="mt-3 text-[11.5px] text-muted-foreground">
                    Файл: «{overview.email_keyword}» · автопроверка {overview.email_window}
                  </div>
                </section>
              </div>

              <div className="mt-3 rounded-lg border border-border bg-card p-3">
                <div className="flex flex-wrap items-end gap-3">
                  <label className="text-[11px] text-muted-foreground">
                    Дата сводки
                    <Input
                      type="date"
                      value={emailDate}
                      onChange={(e) => setEmailDate(e.target.value)}
                      className="mt-1 h-8 w-[150px] text-[12px]"
                    />
                  </label>
                  <label className="flex items-center gap-2 text-[12px]">
                    <input
                      type="checkbox"
                      checked={force}
                      onChange={(e) => setForce(e.target.checked)}
                      className="accent-primary"
                    />
                    Повторить, если уже отправлено
                  </label>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => runEmail(true)}
                    disabled={emailBusy}
                  >
                    Проверить без отправки
                  </Button>
                  <Button size="sm" onClick={() => runEmail(false)} disabled={emailBusy}>
                    {emailBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Mail className="h-3.5 w-3.5" />}
                    Отправить
                  </Button>
                </div>
                <div className="mt-2 text-[11px] text-muted-foreground">
                  Источник: <code className="text-[11px]">{overview.source}</code>
                  {!overview.source_available && (
                    <span className="ml-2 text-destructive">каталог недоступен из этой сессии</span>
                  )}
                </div>
              </div>

              <div className="mt-3 rounded-lg border border-border bg-card">
                <div className="border-b border-border px-3 py-2 text-[12px] font-medium">Последние отправки</div>
                {emailLogs.length === 0 ? (
                  <div className="p-4 text-[12px] text-muted-foreground">Пока нет записей.</div>
                ) : (
                  <LogRows rows={emailLogs.slice(0, 10)} />
                )}
              </div>
            </>
          )}

          {tab === 'sync' && (
            <>
              <div className="grid gap-3 lg:grid-cols-[1fr_330px]">
                <section className="rounded-lg border border-border bg-card">
                  <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-[12px] font-medium">
                    <Server className="h-3.5 w-3.5" /> Задачи синхронизации
                    <Badge variant={overview.sync_update_word ? 'secondary' : 'outline'} className="ml-auto">
                      Word: {overview.sync_update_word ? 'обновлять поля' : 'без обновления'}
                    </Badge>
                  </div>
                  <div className="divide-y divide-border/60">
                    {overview.tasks.length === 0 && (
                      <div className="p-4 text-[12px] text-muted-foreground">Задач нет.</div>
                    )}
                    {overview.tasks.map((task) => (
                      <div key={task.id} className="flex items-center gap-2 px-3 py-2 text-[12px]">
                        <Badge variant={task.active ? 'default' : 'secondary'}>
                          {task.active ? 'активна' : 'пауза'}
                        </Badge>
                        <span className="font-medium">{task.keyword}</span>
                        <span className="text-muted-foreground">{task.time}</span>
                        <span className="ml-auto text-[10.5px] text-muted-foreground">
                          {task.last_run_date ? `последний: ${task.last_run_date}` : 'ещё не запускалась'}
                        </span>
                        <button
                          onClick={() => toggleTask(task.id, !task.active)}
                          className="text-[11px] text-muted-foreground hover:text-foreground"
                        >
                          {task.active ? 'Пауза' : 'Включить'}
                        </button>
                        <button
                          onClick={() => removeTask(task.id)}
                          className="text-muted-foreground hover:text-destructive"
                          title="Удалить"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                  <div className="border-t border-border px-3 py-2 text-[11px] text-muted-foreground">
                    Куда: <code>{overview.sync_dest}</code>
                    {!overview.sync_dest_available && (
                      <span className="ml-2 text-destructive">каталог недоступен</span>
                    )}
                  </div>
                </section>

                <section className="rounded-lg border border-border bg-card p-3">
                  <div className="mb-2 text-[12px] font-medium">Добавить задачу</div>
                  <Input
                    placeholder="Ключевое слово, например обзор"
                    value={newKeyword}
                    onChange={(e) => setNewKeyword(e.target.value)}
                    className="mb-2 h-8 text-[12px]"
                  />
                  <Input
                    placeholder="Время, ЧЧ:ММ"
                    value={newTime}
                    onChange={(e) => setNewTime(e.target.value)}
                    className="mb-2 h-8 w-[120px] text-[12px]"
                  />
                  <Button size="sm" onClick={addTask} disabled={taskBusy}>
                    {taskBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                    Добавить
                  </Button>
                  <div className="mt-3 text-[11px] text-muted-foreground">
                    Задача ищет DOCX за сегодня по слову, обновляет поля Word и копирует на сервер.
                  </div>
                </section>
              </div>

              <div className="mt-3 rounded-lg border border-border bg-card p-3">
                <div className="mb-2 text-[12px] font-medium">Синхронизировать сейчас</div>
                <div className="flex flex-wrap items-end gap-3">
                  <label className="text-[11px] text-muted-foreground">
                    Ключевое слово
                    <Input
                      value={syncKeyword}
                      onChange={(e) => setSyncKeyword(e.target.value)}
                      className="mt-1 h-8 w-[180px] text-[12px]"
                    />
                  </label>
                  <label className="text-[11px] text-muted-foreground">
                    Дата
                    <Input
                      type="date"
                      value={syncDate}
                      onChange={(e) => setSyncDate(e.target.value)}
                      className="mt-1 h-8 w-[150px] text-[12px]"
                    />
                  </label>
                  <Button size="sm" onClick={runSync} disabled={syncBusy}>
                    {syncBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                    Синхронизировать
                  </Button>
                </div>
              </div>

              <div className="mt-3 rounded-lg border border-border bg-card">
                <div className="border-b border-border px-3 py-2 text-[12px] font-medium">Последние синхронизации</div>
                {syncLogs.length === 0 ? (
                  <div className="p-4 text-[12px] text-muted-foreground">Пока нет записей.</div>
                ) : (
                  <LogRows rows={syncLogs.slice(0, 10)} />
                )}
              </div>
            </>
          )}

          {tab === 'uiml' && (
            <UimlPanel
              data={uiml}
              busy={uimlBusy}
              onExport={runUimlExport}
              onRefresh={loadUiml}
            />
          )}

          {tab === 'logs' && (
            <div className="rounded-lg border border-border bg-card">
              <div className="flex items-center gap-2 border-b border-border px-3 py-2">
                <span className="text-[12px] font-medium">Журнал доставки</span>
                <select
                  value={logKind}
                  onChange={(e) => setLogKind(e.target.value as '' | 'email' | 'sync')}
                  className="ml-auto h-7 rounded-md border border-input bg-transparent px-2 text-[11.5px]"
                >
                  <option value="">все</option>
                  <option value="email">почта</option>
                  <option value="sync">синхронизация</option>
                </select>
              </div>
              {logs.length === 0 ? (
                <div className="p-4 text-[12px] text-muted-foreground">Записей нет.</div>
              ) : (
                <LogRows rows={logs} showKind />
              )}
            </div>
          )}
        </>
      )}
    </>
  )
}

function LogRows({ rows, showKind = false }: { rows: DeliveryLog[]; showKind?: boolean }) {
  return (
    <div className="divide-y divide-border/60">
      {rows.map((row) => (
        <div key={row.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
          {showKind && <Badge variant="outline">{kindLabel(row.kind)}</Badge>}
          {statusBadge(row.status)}
          <span className="text-muted-foreground">{row.created_at}</span>
          {row.target_date && <span className="text-muted-foreground">{row.target_date}</span>}
          <span className="min-w-0 flex-1 truncate" title={row.detail || row.message}>
            {row.message || '—'}
          </span>
          {row.recipient && <span className="text-[11px] text-muted-foreground">{row.recipient}</span>}
        </div>
      ))}
    </div>
  )
}

function formatBytes(value: number) {
  if (!value) return '—'
  if (value < 1024) return `${value} Б`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} КБ`
  return `${(value / (1024 * 1024)).toFixed(1)} МБ`
}

function UimlPanel({
  data,
  busy,
  onExport,
  onRefresh,
}: {
  data: UimlOverview | null
  busy: boolean
  onExport: () => void
  onRefresh: () => void
}) {
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Загрузка состояния UIML…
      </div>
    )
  }

  const last = data.last_batch
  const latestItems = last?.items ?? []

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={data.share_available ? 'secondary' : 'destructive'}>
          Spider: {data.share_available ? 'доступен' : 'недоступен'}
        </Badge>
        <Badge variant={data.enabled ? 'secondary' : 'outline'}>
          авто: {data.enabled ? 'вкл' : 'выкл'}
        </Badge>
        <Badge variant={data.pending > 0 ? 'default' : 'outline'}>
          ожидает: {data.pending}
        </Badge>
        <span className="text-[11px] text-muted-foreground">{data.schedule_hint}</span>
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={onRefresh}>
            <RefreshCw className="h-3.5 w-3.5" /> Обновить
          </Button>
          {data.is_admin && (
            <Button size="sm" onClick={onExport} disabled={busy || data.running}>
              {busy || data.running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UploadCloud className="h-3.5 w-3.5" />
              )}
              Выгрузить сейчас
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <section className="rounded-lg border border-border bg-card p-3">
          <div className="mb-2 text-[12px] font-medium">Последняя выгрузка</div>
          {last ? (
            <div className="space-y-1 text-[12px] text-muted-foreground">
              <div className="flex items-center gap-2">
                {statusBadge(last.status)}
                <span className="font-medium text-foreground">{last.batch_key}</span>
              </div>
              <div>Новостей: <span className="text-foreground">{last.news_count}</span></div>
              <div>Zip: <span className="text-foreground">{last.zip_name || '—'}</span></div>
              <div>Размер: <span className="text-foreground">{formatBytes(last.zip_size)}</span></div>
              <div>Завершено: <span className="text-foreground">{last.finished_at || '—'}</span></div>
              {last.encoding_fixed > 0 && (
                <div>Исправлено кодировок: <span className="text-foreground">{last.encoding_fixed}</span></div>
              )}
              {last.error && <div className="text-destructive">{last.error}</div>}
            </div>
          ) : (
            <div className="text-[12px] text-muted-foreground">Выгрузок ещё не было.</div>
          )}
        </section>

        <section className="rounded-lg border border-border bg-card p-3">
          <div className="mb-2 text-[12px] font-medium">Очередь</div>
          <div className="space-y-1 text-[12px] text-muted-foreground">
            <div>Ожидает: <span className="text-foreground">{data.pending}</span></div>
            <div>Окно: <span className="text-foreground">{data.window_hours} ч</span></div>
            <div>Парсеры: <span className="text-foreground">{data.parser_active ? 'работают' : 'свободны'}</span></div>
            <div>Последняя активность: <span className="text-foreground">{data.last_parser_activity || '—'}</span></div>
            <div>Пауза после цикла: <span className="text-foreground">{data.quiet_minutes} мин</span></div>
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card p-3">
          <div className="mb-2 text-[12px] font-medium">Хранилище</div>
          <div className="space-y-1 text-[12px] text-muted-foreground">
            <div>Всего выгружено: <span className="text-foreground">{data.total_exported}</span></div>
            <div className="break-all">Spider: <code className="text-[11px]">{data.share}</code></div>
            <div className="break-all">Сборка: <code className="text-[11px]">{data.staging_dir}</code></div>
            {last?.remote_path && (
              <div className="break-all">Файл: <code className="text-[11px]">{last.remote_path}</code></div>
            )}
          </div>
        </section>
      </div>

      <div className="rounded-lg border border-border bg-card">
        <div className="border-b border-border px-3 py-2 text-[12px] font-medium">История партий</div>
        {data.batches.length === 0 ? (
          <div className="p-4 text-[12px] text-muted-foreground">Пока нет партий.</div>
        ) : (
          <div className="divide-y divide-border/60">
            {data.batches.map((batch: UimlBatch) => (
              <div key={batch.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
                {statusBadge(batch.status)}
                <span className="font-medium">{batch.batch_key}</span>
                <Badge variant="outline">{batch.trigger === 'manual' ? 'вручную' : 'авто'}</Badge>
                <span className="text-muted-foreground">{batch.news_count} нов.</span>
                <span className="text-muted-foreground">{batch.zip_name || '—'}</span>
                <span className="text-muted-foreground">{formatBytes(batch.zip_size)}</span>
                <span className="ml-auto text-[10.5px] text-muted-foreground">
                  {batch.finished_at || batch.started_at}
                </span>
                {batch.error && (
                  <span className="w-full truncate text-[10.5px] text-destructive" title={batch.error}>
                    {batch.error}
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {last && latestItems.length > 0 && (
        <div className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-3 py-2 text-[12px] font-medium">
            Файлы последней партии
          </div>
          <div className="max-h-72 divide-y divide-border/60 overflow-auto">
            {latestItems.slice(0, 50).map((item) => (
              <div key={item.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
                {statusBadge(item.status)}
                <span className="min-w-0 flex-1 truncate" title={item.title}>{item.title || '—'}</span>
                <span className="text-[11px] text-muted-foreground">{item.source_name || '—'}</span>
                <code className="text-[10.5px] text-muted-foreground">{item.file_name}</code>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
