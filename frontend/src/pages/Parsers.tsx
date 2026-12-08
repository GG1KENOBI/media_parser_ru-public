import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  CalendarClock,
  Database,
  History,
  Loader2,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Rss,
  Trash2,
  X,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  cleanupParserDuplicates,
  createParser,
  deleteParser,
  getParserDbStatus,
  getParserRun,
  getParsers,
  runParsers,
  setParserEnabled,
  setParserSchedule,
  updateParser,
  type ParserRun,
  type ParserSource,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

const STANDARD_TIMES = ['01:00', '04:00', '08:00', '12:00', '15:00', '18:00', '21:00']

function fmtDate(value: string | null) {
  if (!value) return '—'
  const d = new Date(value)
  return isNaN(d.getTime())
    ? value
    : d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[10vh]">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative w-full max-w-[560px] rounded-xl border border-border bg-card shadow-2xl">
        <header className="flex items-center gap-2 border-b border-border px-4 py-3">
          <h3 className="text-[13px] font-medium">{title}</h3>
          <button onClick={onClose} className="ml-auto text-muted-foreground hover:text-foreground">
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="p-4">{children}</div>
      </div>
    </div>
  )
}

export default function Parsers() {
  const [sources, setSources] = useState<ParserSource[]>([])
  const [runs, setRuns] = useState<ParserRun[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState<'sources' | 'schedule' | 'runs'>('sources')
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [db, setDb] = useState<{ ok: boolean; host: string; database: string; user: string; error: string } | null>(null)
  const [edit, setEdit] = useState<ParserSource | 'new' | null>(null)
  const [form, setForm] = useState({ name: '', path: '', kind: 'rss', interval_min: 60 })
  const [logRun, setLogRun] = useState<ParserRun | null>(null)
  const [logText, setLogText] = useState('')
  const [customTime, setCustomTime] = useState<Record<number, string>>({})

  const load = useCallback(async () => {
    try {
      const [data, status] = await Promise.all([getParsers(), getParserDbStatus().catch(() => null)])
      setSources(data.sources)
      setRuns(data.runs)
      if (status) setDb(status)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    const timer = window.setInterval(load, 20000)
    return () => window.clearInterval(timer)
  }, [load])

  const sourceById = useMemo(
    () => Object.fromEntries(sources.map((s) => [s.id, s])),
    [sources],
  )

  async function runAll(ids?: number[]) {
    setBusy(true)
    try {
      await runParsers(ids)
      toast.info(ids?.length ? `Запущено источников: ${ids.length}` : 'Парсеры запущены в фоне')
      setTimeout(load, 1500)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function runOne(id: number) {
    await runAll([id])
  }

  async function toggle(source: ParserSource) {
    try {
      await setParserEnabled(source.id, !source.enabled)
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  function openNew() {
    setForm({ name: '', path: '', kind: 'rss', interval_min: 60 })
    setEdit('new')
  }

  function openEdit(source: ParserSource) {
    setForm({
      name: source.name,
      path: source.path,
      kind: source.kind,
      interval_min: source.interval_min,
    })
    setEdit(source)
  }

  async function saveSource() {
    try {
      if (edit === 'new') {
        await createParser(form)
        toast.success('Источник добавлен')
      } else if (edit) {
        await updateParser(edit.id, {
          name: form.name,
          path: form.path,
          kind: form.kind,
          interval_min: form.interval_min,
        })
        toast.success('Источник сохранён')
      }
      setEdit(null)
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(source: ParserSource) {
    if (!window.confirm(`Удалить источник «${source.name}» и его историю?`)) return
    try {
      await deleteParser(source.id)
      toast.success('Удалено')
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function toggleTime(source: ParserSource, time: string, checked: boolean) {
    const next = new Set(source.schedules)
    if (checked) next.add(time)
    else next.delete(time)
    try {
      await setParserSchedule(source.id, [...next].sort())
      setSources((prev) => prev.map((s) => (s.id === source.id ? { ...s, schedules: [...next].sort() } : s)))
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function addCustomTime(source: ParserSource) {
    const value = (customTime[source.id] || '').trim()
    if (!/^\d{2}:\d{2}$/.test(value)) {
      toast.error('Время в формате ЧЧ:ММ')
      return
    }
    await toggleTime(source, value, true)
    setCustomTime((prev) => ({ ...prev, [source.id]: '' }))
  }

  async function openLog(run: ParserRun) {
    setLogRun(run)
    setLogText(run.log || '')
    try {
      const detail = await getParserRun(run.id)
      setLogText(detail.log || '(пусто)')
    } catch {
      /* оставляем краткий лог */
    }
  }

  async function cleanup() {
    if (!window.confirm('Удалить дубликаты по caption во всей таблице texts? Это может занять время.')) return
    try {
      const res = await cleanupParserDuplicates()
      toast.success(`Удалено дубликатов: ${res.deleted}`)
      load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  const enabledCount = sources.filter((s) => s.enabled).length

  return (
    <>
      <PageHeader title="Парсеры" description="Источники ParserbI: запуск, расписание, логи">
        <Badge variant="secondary">источников: {sources.length}</Badge>
        <Badge variant="secondary">включено: {enabledCount}</Badge>
        {db && (
          <Badge variant={db.ok ? 'secondary' : 'destructive'} title={db.error || `${db.user}@${db.host}/${db.database}`}>
            <Database className="mr-1 h-3 w-3" />
            {db.ok ? 'БД ок' : 'БД ошибка'}
          </Badge>
        )}
        <Button size="sm" variant="outline" onClick={load}>
          <RefreshCw className="h-3.5 w-3.5" /> Обновить
        </Button>
        <Button size="sm" onClick={() => runAll(selected.size ? [...selected] : undefined)} disabled={busy}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
          {selected.size ? `Запустить выбранные (${selected.size})` : 'Запустить все'}
        </Button>
      </PageHeader>

      <div className="mb-3 flex items-center gap-1 rounded-md border border-border p-0.5 text-[11.5px]">
        {[
          ['sources', 'Источники', Rss],
          ['schedule', 'Расписание', CalendarClock],
          ['runs', 'Запуски и логи', History],
        ].map(([key, label, Icon]) => (
          <button
            key={key as string}
            onClick={() => setTab(key as 'sources' | 'schedule' | 'runs')}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 transition-colors ${
              tab === key ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label as string}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-1">
          <Button size="sm" variant="outline" onClick={openNew}>
            <Plus className="h-3.5 w-3.5" /> Добавить
          </Button>
          <Button size="sm" variant="outline" onClick={cleanup}>
            <Trash2 className="h-3.5 w-3.5" /> Дубликаты
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Загрузка…
        </div>
      ) : sources.length === 0 ? (
        <EmptyState icon={Rss} title="Источники не настроены" hint="Добавьте скрипт ParserbI или проверьте PARSERS_DIR." />
      ) : tab === 'sources' ? (
        <div className="overflow-hidden rounded-lg border border-border">
          <div className="grid grid-cols-[28px_1fr_70px_90px_80px_150px_110px_90px] gap-2 border-b border-border bg-muted/40 px-3 py-2 text-[11px] font-medium text-muted-foreground">
            <input
              type="checkbox"
              checked={selected.size === sources.length && sources.length > 0}
              onChange={(e) => setSelected(e.target.checked ? new Set(sources.map((s) => s.id)) : new Set())}
            />
            <span>Источник</span><span>Тип</span><span>Статус</span><span>+Новых</span><span>Расписание</span><span>Запуск</span><span></span>
          </div>
          {sources.map((s) => (
            <div key={s.id} className="grid grid-cols-[28px_1fr_70px_90px_80px_150px_110px_90px] items-center gap-2 border-b border-border/60 px-3 py-2 text-[12px] last:border-0">
              <input
                type="checkbox"
                checked={selected.has(s.id)}
                onChange={(e) => {
                  const next = new Set(selected)
                  if (e.target.checked) next.add(s.id)
                  else next.delete(s.id)
                  setSelected(next)
                }}
              />
              <div className="min-w-0">
                <div className="truncate font-medium">{s.name}</div>
                <div className="truncate text-[10.5px] text-muted-foreground" title={s.last_error || s.path}>
                  {s.last_error || s.path}
                </div>
              </div>
              <Badge variant="outline">{s.kind}</Badge>
              <Badge variant={s.last_status === 'error' ? 'destructive' : s.last_status === 'success' ? 'secondary' : 'outline'}>
                {s.last_status || '—'}
              </Badge>
              <span className="tabular-nums">{s.last_added}</span>
              <div className="flex flex-wrap gap-0.5">
                {(s.schedules || []).slice(0, 4).map((t) => (
                  <span key={t} className="rounded bg-secondary px-1 text-[10px] tabular-nums">{t}</span>
                ))}
                {(s.schedules || []).length > 4 && <span className="text-[10px] text-muted-foreground">+{(s.schedules || []).length - 4}</span>}
                {!(s.schedules || []).length && <span className="text-[10px] text-muted-foreground">каждые {s.interval_min} мин</span>}
              </div>
              <span className="text-muted-foreground">{fmtDate(s.last_run_at)}</span>
              <div className="flex items-center justify-end gap-1.5">
                <button
                  onClick={() => toggle(s)}
                  title={s.enabled ? 'Выключить' : 'Включить'}
                  className={`h-4 w-7 rounded-full transition-colors ${s.enabled ? 'bg-primary' : 'bg-muted'}`}
                >
                  <span className={`block h-3 w-3 rounded-full bg-white transition-transform ${s.enabled ? 'translate-x-3.5' : 'translate-x-0.5'}`} />
                </button>
                <button onClick={() => runOne(s.id)} title="Запустить" className="text-muted-foreground hover:text-foreground">
                  <Play className="h-3.5 w-3.5" />
                </button>
                <button onClick={() => openEdit(s)} title="Изменить" className="text-muted-foreground hover:text-foreground">
                  <Pencil className="h-3.5 w-3.5" />
                </button>
                <button onClick={() => remove(s)} title="Удалить" className="text-muted-foreground hover:text-destructive">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : tab === 'schedule' ? (
        <div className="overflow-x-auto rounded-lg border border-border">
          <div className="min-w-[820px]">
            <div className="grid grid-cols-[1fr_repeat(7,62px)_150px] gap-1 border-b border-border bg-muted/40 px-3 py-2 text-[11px] font-medium text-muted-foreground">
              <span>Источник</span>
              {STANDARD_TIMES.map((t) => <span key={t} className="text-center">{t}</span>)}
              <span>Свои слоты</span>
            </div>
            {sources.map((s) => (
              <div key={s.id} className="grid grid-cols-[1fr_repeat(7,62px)_150px] items-center gap-1 border-b border-border/60 px-3 py-1.5 text-[12px] last:border-0">
                <span className="truncate">{s.name}</span>
                {STANDARD_TIMES.map((t) => (
                  <input
                    key={t}
                    type="checkbox"
                    className="mx-auto"
                    checked={(s.schedules || []).includes(t)}
                    onChange={(e) => toggleTime(s, t, e.target.checked)}
                  />
                ))}
                <div className="flex flex-wrap items-center gap-0.5">
                  {(s.schedules || []).filter((t) => !STANDARD_TIMES.includes(t)).map((t) => (
                    <button
                      key={t}
                      onClick={() => toggleTime(s, t, false)}
                      title="Удалить слот"
                      className="rounded bg-secondary px-1 text-[10px] hover:text-destructive"
                    >
                      {t} ×
                    </button>
                  ))}
                  <input
                    value={customTime[s.id] || ''}
                    onChange={(e) => setCustomTime((prev) => ({ ...prev, [s.id]: e.target.value }))}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') addCustomTime(s)
                    }}
                    placeholder="14:30"
                    className="h-6 w-[52px] rounded border border-input bg-transparent px-1 text-[10px]"
                  />
                  <button onClick={() => addCustomTime(s)} className="text-muted-foreground hover:text-foreground" title="Добавить слот">
                    <Plus className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-1">
          {runs.length === 0 ? (
            <EmptyState icon={History} title="Запусков ещё не было" hint="Запустите парсеры, чтобы увидеть историю." />
          ) : runs.map((r) => (
            <div key={r.id} className="flex items-center gap-2 rounded-md border border-border/70 px-3 py-2 text-[12px]">
              <Badge variant={r.status === 'error' ? 'destructive' : r.status === 'running' ? 'outline' : 'secondary'}>
                {r.status}
              </Badge>
              <span className="font-medium">{sourceById[r.source_id]?.name || `#${r.source_id}`}</span>
              <span className="text-muted-foreground">+{r.added} / дублей {r.duplicates}</span>
              {r.error && <span className="truncate text-destructive">{r.error}</span>}
              <span className="ml-auto text-muted-foreground">{fmtDate(r.started_at)}</span>
              <Button size="sm" variant="outline" onClick={() => openLog(r)}>Лог</Button>
            </div>
          ))}
        </div>
      )}

      {edit && (
        <Modal title={edit === 'new' ? 'Новый источник' : 'Источник'} onClose={() => setEdit(null)}>
          <div className="space-y-3">
            <label className="block text-[11px] text-muted-foreground">
              Название
              <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="mt-1 h-8 text-[12px]" />
            </label>
            <label className="block text-[11px] text-muted-foreground">
              Путь относительно PARSERS_DIR
              <Input value={form.path} onChange={(e) => setForm({ ...form, path: e.target.value })} placeholder="parserbl_1/RIA/RIA.py" className="mt-1 h-8 text-[12px]" />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-[11px] text-muted-foreground">
                Тип
                <select
                  value={form.kind}
                  onChange={(e) => setForm({ ...form, kind: e.target.value })}
                  className="mt-1 h-8 w-full rounded-md border border-input bg-transparent px-2 text-[12px]"
                >
                  <option value="rss">rss</option>
                  <option value="html">html</option>
                  <option value="selenium">selenium</option>
                </select>
              </label>
              <label className="block text-[11px] text-muted-foreground">
                Интервал без слотов, мин
                <Input
                  type="number"
                  value={form.interval_min}
                  onChange={(e) => setForm({ ...form, interval_min: Number(e.target.value) })}
                  className="mt-1 h-8 text-[12px]"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="outline" onClick={() => setEdit(null)}>Отмена</Button>
              <Button size="sm" onClick={saveSource}>Сохранить</Button>
            </div>
          </div>
        </Modal>
      )}

      {logRun && (
        <Modal title={`Лог: ${sourceById[logRun.source_id]?.name || logRun.source_id}`} onClose={() => setLogRun(null)}>
          <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap rounded-md bg-muted/40 p-3 text-[11px] leading-relaxed">
            {logText || '(пусто)'}
          </pre>
        </Modal>
      )}
    </>
  )
}
