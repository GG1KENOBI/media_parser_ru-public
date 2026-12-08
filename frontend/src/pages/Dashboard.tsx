import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, FileText, Newspaper, Plus, RefreshCw, Workflow } from 'lucide-react'
import { toast } from 'sonner'
import { getArchive, getNewsStats, getTasks, getTgPostStats, type ArchiveEntry, type TaskState } from '@/lib/api'
import { useSummary } from '@/lib/summary'
import { useTheme } from '@/lib/theme'
import PageHeader from '@/components/common/PageHeader'
import Stat from '@/components/common/Stat'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

const ReportsChart = lazy(() => import('@/components/dashboard/ReportsChart'))

function parseDate(value: string): Date | null {
  const m = value.match(/^(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}):(\d{2})/)
  if (!m) return null
  return new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]), Number(m[4]), Number(m[5]))
}

function dayKey(d: Date) {
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`
}

const TYPES = ['Экономика', 'Обзор СМИ', 'ЧП']
const TYPE_COLORS: Record<string, string> = {
  'Экономика': '#5E6AD2',
  'Обзор СМИ': '#22c55e',
  'ЧП': '#f59e0b',
  'Прочее': '#71717a',
}

export default function Dashboard() {
  const summary = useSummary()
  const { theme } = useTheme()
  const [rows, setRows] = useState<ArchiveEntry[]>([])
  const [total, setTotal] = useState(0)
  const [tasks, setTasks] = useState<TaskState[]>([])
  const [newsToday, setNewsToday] = useState(0)
  const [tgToday, setTgToday] = useState(0)
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(async (silent = false) => {
    if (!silent) setRefreshing(true)
    try {
      const [archiveRes, tasksRes, newsRes, tgRes] = await Promise.allSettled([
        getArchive(1, 500),
        getTasks(true),
        getNewsStats(),
        getTgPostStats(),
      ])

      if (archiveRes.status === 'fulfilled') {
        const nextRows = archiveRes.value.archive
        setRows((prev) =>
          JSON.stringify(prev) === JSON.stringify(nextRows) ? prev : nextRows,
        )
        setTotal(archiveRes.value.total)
      } else if (!silent) {
        toast.error((archiveRes.reason as Error).message)
      }

      if (tasksRes.status === 'fulfilled') {
        const nextTasks = tasksRes.value.tasks
        setTasks((prev) =>
          JSON.stringify(prev) === JSON.stringify(nextTasks) ? prev : nextTasks,
        )
      }

      if (newsRes.status === 'fulfilled') {
        setNewsToday(newsRes.value.today)
      }
      if (tgRes.status === 'fulfilled') {
        setTgToday(tgRes.value.today)
      }
    } finally {
      if (!silent) setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    load()

    const tick = () => {
      if (!document.hidden) load(true)
    }
    const timer = window.setInterval(tick, 10_000)
    const onFocus = () => load(true)
    const onVisibility = () => {
      if (document.visibilityState === 'visible') load(true)
    }

    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisibility)

    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [load])

  const daily = useMemo(() => {
    const days: Array<{ label: string; key: string; count: number }> = []
    const today = new Date()
    today.setHours(0, 0, 0, 0)
    for (let i = 13; i >= 0; i--) {
      const d = new Date(today)
      d.setDate(d.getDate() - i)
      days.push({
        key: dayKey(d),
        label: `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}`,
        count: 0,
      })
    }
    const index = new Map(days.map((d, i) => [d.key, i]))
    for (const r of rows) {
      const d = parseDate(r.created_at)
      if (!d) continue
      const i = index.get(dayKey(d))
      if (i !== undefined) days[i].count++
    }
    return days
  }, [rows])

  const byType = useMemo(() => {
    const map = new Map<string, number>()
    for (const r of rows) {
      const key = TYPES.includes(r.report_type) ? r.report_type : 'Прочее'
      map.set(key, (map.get(key) ?? 0) + 1)
    }
    return [...map.entries()]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count)
  }, [rows])

  const newsInReports = rows.reduce((n, r) => n + (r.news_count || 0), 0)
  const week = daily.slice(-7).reduce((n, d) => n + d.count, 0)
  const activeTasks = tasks.filter((t) => t.status === 'running' || t.status === 'pending')
  const maxType = Math.max(1, ...byType.map((t) => t.count))

  return (
    <>
      <PageHeader title="Обзор" description="Свежий срез по сводкам, архиву и задачам">
        <Button
          size="sm"
          variant="outline"
          onClick={() => load()}
          disabled={refreshing}
        >
          <RefreshCw className={refreshing ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
          Обновить
        </Button>
        <Button size="sm" variant="outline" render={<Link to="/feed" />}>
          <Newspaper className="h-3.5 w-3.5" />
          В ленту
        </Button>
        <Button size="sm" render={<Link to="/summary" />}>
          <Plus className="h-3.5 w-3.5" />
          В сводку ({summary.length})
        </Button>
      </PageHeader>

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <Stat label="Отчётов в архиве" value={total} hint={`загружено для графика: ${rows.length}`} />
        <Stat label="Новостей в отчётах" value={newsInReports} hint="по последним записям" />
        <Stat label="Отчётов за 7 дней" value={week} hint="по дате создания" />
        <Stat label="Новостей за сегодня" value={newsToday} hint="сайты и RSS, по дате публикации" />
        <Stat label="Постов TG за сегодня" value={tgToday} hint="Telegram-каналы" />
        <Stat label="В рабочей сводке" value={summary.length} hint="лента → сводка" />
      </div>

      <div className="mb-4 grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
            <span className="text-[12px] font-medium">Сводки за 14 дней</span>
            <Badge variant="secondary">
              {daily.reduce((n, d) => n + d.count, 0)} шт.
            </Badge>
          </div>
          <div className="h-[230px] px-2 pb-3 pt-4">
            <Suspense fallback={<Skeleton className="h-full w-full" />}>
              <ReportsChart data={daily} theme={theme} />
            </Suspense>
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2.5 text-[12px] font-medium">
            По типам
          </div>
          <div className="space-y-3 p-4">
            {byType.length === 0 && (
              <div className="text-[12px] text-muted-foreground">Нет данных</div>
            )}
            {byType.map((t) => (
              <div key={t.name}>
                <div className="mb-1 flex items-center justify-between text-[12px]">
                  <span>{t.name}</span>
                  <span className="tabular-nums text-muted-foreground">{t.count}</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${Math.max(3, (t.count / maxType) * 100)}%`,
                      background: TYPE_COLORS[t.name] ?? '#71717a',
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
            <span className="text-[12px] font-medium">Последние отчёты</span>
            <Link to="/archive" className="text-[11px] text-muted-foreground hover:text-foreground">
              весь архив
            </Link>
          </div>
          {rows.slice(0, 6).map((r) => (
            <div
              key={r.id}
              className="flex items-center gap-2 border-b border-border/60 px-4 py-2 text-[12px] last:border-b-0"
            >
              <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate">{r.file_name}</span>
              <span className="whitespace-nowrap text-[11px] text-muted-foreground">
                {r.created_at}
              </span>
            </div>
          ))}
          {rows.length === 0 && (
            <div className="px-4 py-6 text-center text-[12px] text-muted-foreground">
              Архив пуст
            </div>
          )}
        </section>

        <section className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-4 py-2.5 text-[12px] font-medium">
            Активные задачи
          </div>
          {activeTasks.length === 0 ? (
            <div className="px-4 py-6 text-center text-[12px] text-muted-foreground">
              Сейчас ничего не выполняется
            </div>
          ) : (
            activeTasks.slice(0, 5).map((t) => (
              <div key={t.id} className="border-b border-border/60 px-4 py-2 last:border-b-0">
                <div className="flex items-center gap-2 text-[12px]">
                  <Workflow className="h-3.5 w-3.5 text-primary" />
                  <span className="min-w-0 flex-1 truncate">{t.name}</span>
                  <span className="tabular-nums text-muted-foreground">{t.progress}%</span>
                </div>
                <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-muted">
                  <div className="h-full bg-primary" style={{ width: `${t.progress}%` }} />
                </div>
              </div>
            ))
          )}
          <div className="border-t border-border px-4 py-2">
            <Link
              to="/pipeline"
              className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground"
            >
              открыть Pipeline <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
        </section>
      </div>
    </>
  )
}
