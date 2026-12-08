import { useEffect, useState } from 'react'
import { FileDown, FolderPlus, Loader2, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  addNewsToReport,
  createReport,
  deleteReport,
  exportAsync,
  getReport,
  getReports,
  type NewsItem,
} from '@/lib/api'
import { useSummary, addToSummary } from '@/lib/summary'
import { useTaskStream } from '@/lib/task'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import NewsRow from '@/components/common/NewsRow'
import NewsDetail from '@/components/common/NewsDetail'
import TaskProgress from '@/components/common/TaskProgress'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

export default function Reports() {
  const summary = useSummary()
  const [names, setNames] = useState<string[]>([])
  const [active, setActive] = useState<string | null>(null)
  const [news, setNews] = useState<NewsItem[]>([])
  const [detail, setDetail] = useState<NewsItem | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useTaskStream(taskId)

  async function refresh() {
    try {
      const res = await getReports()
      setNames(res.reports)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  useEffect(() => {
    refresh()
  }, [])

  async function open(name: string) {
    setActive(name)
    try {
      const res = await getReport(name)
      setNews(res.news || [])
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function create() {
    if (!name.trim()) return
    try {
      await createReport(name.trim(), summary)
      setName('')
      await refresh()
      toast.success('Отчёт создан')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function addSummary() {
    if (!active) return
    try {
      await addNewsToReport(active, summary)
      await open(active)
      toast.success(`Добавлено: ${summary.length}`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(name: string) {
    try {
      await deleteReport(name)
      if (active === name) {
        setActive(null)
        setNews([])
      }
      await refresh()
      toast.success('Отчёт удалён')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function exportDocx() {
    if (!active) return
    setBusy(true)
    try {
      const res = await exportAsync({ report_type: active, news })
      setTaskId(res.task_id)
      toast.info('Генерация документа запущена')
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="Отчёты" description="Рабочие наборы новостей и выгрузка в Word" />

      <div className="mb-3 flex flex-wrap gap-2">
        <Input
          placeholder="Название нового отчёта"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="h-8 w-[260px] text-[12px]"
        />
        <Button size="sm" onClick={create} disabled={!name.trim()}>
          <FolderPlus className="h-3.5 w-3.5" />
          Создать из сводки ({summary.length})
        </Button>
      </div>

      {taskId && <div className="mb-3"><TaskProgress task={task} /></div>}

      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-3 py-2 text-[12px] font-medium">Список</div>
          {names.length === 0 ? (
            <div className="px-3 py-6 text-center text-[12px] text-muted-foreground">
              Отчётов пока нет
            </div>
          ) : (
            names.map((n) => (
              <button
                key={n}
                onClick={() => open(n)}
                className={`flex w-full items-center gap-2 border-b border-border/60 px-3 py-2 text-left text-[12.5px] last:border-b-0 hover:bg-accent/50 ${
                  active === n ? 'bg-accent/60' : ''
                }`}
              >
                <span className="min-w-0 flex-1 truncate">{n}</span>
                <Trash2
                  className="h-3.5 w-3.5 text-muted-foreground hover:text-destructive"
                  onClick={(e) => {
                    e.stopPropagation()
                    remove(n)
                  }}
                />
              </button>
            ))
          )}
        </div>

        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 border-b border-border px-3 py-2">
            <span className="text-[12px] font-medium">{active ?? 'Отчёт не выбран'}</span>
            {active && <Badge variant="secondary">{news.length}</Badge>}
            <div className="ml-auto flex gap-2">
              {active && (
                <Button variant="ghost" size="sm" onClick={addSummary} disabled={!summary.length}>
                  + из сводки
                </Button>
              )}
              {active && (
                <Button size="sm" onClick={exportDocx} disabled={busy || !news.length}>
                  {busy ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <FileDown className="h-3.5 w-3.5" />
                  )}
                  Word
                </Button>
              )}
            </div>
          </div>

          {!active ? (
            <EmptyState title="Выберите отчёт" hint="Или создайте новый из текущей сводки." />
          ) : news.length === 0 ? (
            <EmptyState title="В отчёте пусто" hint="Добавьте новости из сводки." />
          ) : (
            news.map((n, i) => (
              <NewsRow key={`${n.caption}-${i}`} item={n} onOpen={() => setDetail(n)} />
            ))
          )}
        </div>
      </div>

      <NewsDetail
        item={detail}
        onClose={() => setDetail(null)}
        actions={
          <>
            <Button
              size="sm"
              onClick={() => {
                if (detail) addToSummary([detail])
                toast.success('Добавлено в сводку')
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              В сводку
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setDetail(null)}>
              Закрыть
            </Button>
          </>
        }
      />
    </>
  )
}
