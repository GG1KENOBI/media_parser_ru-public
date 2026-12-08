import { useState } from 'react'
import { FileDown, Loader2, Tags, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  classifyForReport,
  exportAsync,
  type NewsItem,
} from '@/lib/api'
import { clearSummary, removeFromSummary, summaryKey, useSummary } from '@/lib/summary'
import { useTaskStream } from '@/lib/task'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import NewsRow from '@/components/common/NewsRow'
import NewsDetail from '@/components/common/NewsDetail'
import TaskProgress from '@/components/common/TaskProgress'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const REPORT_TYPES = ['Экономика', 'Обзор СМИ', 'ЧП']

export default function Summary() {
  const items = useSummary()
  const [reportType, setReportType] = useState('Экономика')
  const [classified, setClassified] = useState<Record<string, Array<Record<string, string>>> | null>(null)
  const [detail, setDetail] = useState<NewsItem | null>(null)
  const [busy, setBusy] = useState(false)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useTaskStream(taskId)

  async function classify() {
    if (items.length === 0) return
    setBusy(true)
    try {
      const res = await classifyForReport({ news: items, report_type: reportType })
      setClassified(res.classified_news as Record<string, Array<Record<string, string>>>)
      const total = Object.values(res.classified_news).reduce((n, v) => n + v.length, 0)
      toast.success(`Распределено по рубрикам: ${total}`)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function exportDocx() {
    if (items.length === 0) return
    try {
      const res = await exportAsync({
        report_type: reportType,
        classified_news: classified ?? undefined,
        news: classified ? undefined : items,
      })
      setTaskId(res.task_id)
      toast.info('Генерация документа запущена')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Сводка" description="Рабочий набор новостей и выгрузка в Word">
        <Badge variant="secondary">новостей: {items.length}</Badge>
        {items.length > 0 && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              clearSummary()
              setClassified(null)
            }}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Очистить
          </Button>
        )}
      </PageHeader>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Select value={reportType} onValueChange={(value) => setReportType(value ?? '')}>
          <SelectTrigger className="h-8 w-[170px] text-[12px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {REPORT_TYPES.map((t) => (
              <SelectItem key={t} value={t}>
                {t}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Button variant="outline" size="sm" onClick={classify} disabled={busy || !items.length}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Tags className="h-3.5 w-3.5" />}
          Классифицировать
        </Button>

        <Button size="sm" onClick={exportDocx} disabled={!items.length}>
          <FileDown className="h-3.5 w-3.5" />
          Выгрузить в Word
        </Button>
      </div>

      {taskId && <div className="mb-3"><TaskProgress task={task} /></div>}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <div className="border-b border-border px-3 py-2 text-[12px] font-medium">Новости</div>
          {items.length === 0 ? (
            <EmptyState title="Сводка пуста" hint="Добавьте новости из ленты." />
          ) : (
            items.map((n: NewsItem) => (
              <NewsRow
                key={summaryKey(n)}
                item={n}
                onOpen={() => setDetail(n)}
                actions={
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => removeFromSummary([summaryKey(n)])}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                }
              />
            ))
          )}
        </div>

        <div className="rounded-lg border border-border bg-card">
          <div className="border-b border-border px-3 py-2 text-[12px] font-medium">
            Рубрики
          </div>
          {!classified ? (
            <EmptyState title="Ещё не классифицировано" hint="Нажмите «Классифицировать»." />
          ) : (
            <div className="divide-y divide-border/60">
              {Object.entries(classified)
                .filter(([, v]) => v.length > 0)
                .map(([rubric, list]) => (
                  <div key={rubric} className="px-3 py-2">
                    <div className="mb-1 flex items-center justify-between text-[12px]">
                      <span className="font-medium">{rubric}</span>
                      <Badge variant="secondary">{list.length}</Badge>
                    </div>
                    <ul className="space-y-0.5">
                      {list.map((it, i) => (
                        <li key={i} className="truncate text-[12px] text-muted-foreground">
                          • {it.title}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
            </div>
          )}
        </div>
      </div>

      <NewsDetail
        item={detail}
        onClose={() => setDetail(null)}
        actions={
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                if (detail) removeFromSummary([summaryKey(detail)])
                setDetail(null)
              }}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Удалить из сводки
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
