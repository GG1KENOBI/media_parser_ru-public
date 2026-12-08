import { useEffect, useState } from 'react'
import { FileDown, Filter, Loader2, Play, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  addKnowledgeBatch,
  classifyNews,
  createSchedule,
  deleteSchedule,
  exportAsync,
  getSchedules,
  runPipeline,
  runScheduleNow,
  updateSchedule,
  type ClassifyResult,
  type NewsItem,
  type Schedule,
} from '@/lib/api'
import { useSummary } from '@/lib/summary'
import { useTaskStream } from '@/lib/task'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import TaskProgress from '@/components/common/TaskProgress'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

const REPORT_TYPES = ['Экономика', 'Обзор СМИ', 'ЧП']

interface PipelineResult {
  stage1_count?: number
  stage2_grouped?: number
  stage2_duplicates?: number
  stage3_count?: number
  classified_news?: Record<string, Array<{ title: string; text: string; source: string; pdate: string }>>
  llm_decisions?: Array<{
    decision: string
    caption: string
    reasoning: string
    source_name?: string
    text_preview?: string
  }>
  executive_summary?: string | null
  save_path?: string | null
}

export default function Pipeline() {
  const summary = useSummary()
  const [reportType, setReportType] = useState('Экономика')
  const [ml, setMl] = useState(70)
  const [group, setGroup] = useState(55)
  const [rag, setRag] = useState(50)
  const [skipGrouping, setSkipGrouping] = useState(false)
  const [cleanText, setCleanText] = useState(false)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useTaskStream(taskId)

  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [time, setTime] = useState('09:00')
  const [hoursBack, setHoursBack] = useState(6)
  const [savedDecisions, setSavedDecisions] = useState(false)

  // ── Классификация перед рубрикацией ──
  const [classifyBusy, setClassifyBusy] = useState(false)
  const [useLlm, setUseLlm] = useState(false)
  const [classifyResult, setClassifyResult] = useState<ClassifyResult | null>(null)
  const [classifiedAtCount, setClassifiedAtCount] = useState(0)
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set())
  const [filteredNews, setFilteredNews] = useState<NewsItem[] | null>(null)
  const newsForRun = filteredNews ?? summary
  const classifyStale =
    classifyResult !== null && classifiedAtCount !== summary.length

  const result = (task?.status === 'completed' ? (task.result as PipelineResult) : null) ?? null
  const decisions = result?.llm_decisions ?? []
  const rejectedDecisions = decisions.filter((d) => d.decision === 'НЕТ')

  async function refreshSchedules() {
    try {
      const res = await getSchedules()
      setSchedules(res.schedules)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  useEffect(() => {
    refreshSchedules()
  }, [])

  async function run() {
    if (!newsForRun.length) return
    try {
      const res = await runPipeline({
        news: newsForRun,
        report_type: reportType,
        ml_threshold: ml / 100,
        group_threshold: group / 100,
        rag_threshold: rag / 100,
        skip_grouping: skipGrouping,
        clean_text: cleanText,
      })
      setTaskId(res.task_id)
      setSavedDecisions(false)
      toast.info('Pipeline запущен')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function runClassify() {
    if (!summary.length) return
    setClassifyBusy(true)
    try {
      const res = await classifyNews({
        news: summary,
        report_type: reportType,
        threshold: ml,
        use_llm: useLlm,
        include_rejected: true,
      })
      setClassifyResult(res)
      setClassifiedAtCount(summary.length)
      setFilteredNews(null)
      setSelectedIds(new Set(res.results.filter((r) => r.decision === 'ДА').map((r) => r.id)))
      if (res.llm_warning) toast.warning(res.llm_warning)
      else toast.success(`Прошли фильтр: ${res.final_count} из ${summary.length}`)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setClassifyBusy(false)
    }
  }

  function toggleSelected(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function selectOnlyApproved() {
    if (!classifyResult) return
    setSelectedIds(
      new Set(classifyResult.results.filter((r) => r.decision === 'ДА').map((r) => r.id)),
    )
  }

  function selectAll() {
    if (!classifyResult) return
    setSelectedIds(new Set(classifyResult.results.map((r) => r.id)))
  }

  function takeSelected() {
    if (!classifyResult || selectedIds.size === 0) return
    const chosen = summary.filter((_, idx) => selectedIds.has(idx))
    if (!chosen.length) {
      toast.error('Не выбрано ни одной новости')
      return
    }
    setFilteredNews(chosen)
    toast.info(`В рубрикацию уйдёт ${chosen.length} новостей`)
  }

  async function exportReport() {
    if (!result?.classified_news) return
    try {
      const res = await exportAsync({
        report_type: reportType,
        classified_news: result.classified_news,
      })
      toast.success(`Отчёт поставлен в очередь: ${res.task_id}`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function saveDecisions() {
    if (!result?.llm_decisions?.length) return
    try {
      const decisions = result.llm_decisions.map((d) => ({
        caption: d.caption || '',
        text_preview: d.text_preview || '',
        reasoning: d.reasoning || '',
        source_name: d.source_name || '',
        decision: d.decision,
      }))
      const res = await addKnowledgeBatch(decisions, reportType)
      setSavedDecisions(true)
      toast.success(`Добавлено в базу знаний: ${res.added}`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function addSchedule() {
    try {
      await createSchedule({
        report_type: reportType,
        time,
        hours_back: hoursBack,
        skip_grouping: skipGrouping,
        clean_text: cleanText,
      })
      await refreshSchedules()
      toast.success('Расписание добавлено')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function toggle(s: Schedule) {
    try {
      await updateSchedule(s.id, { active: !s.active })
      await refreshSchedules()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(id: string) {
    try {
      await deleteSchedule(id)
      await refreshSchedules()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function runNow() {
    try {
      const res = await runScheduleNow({ report_type: reportType, hours_back: hoursBack })
      setTaskId(res.task_id)
      toast.info('Авто-сводка запущена')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader
        title="Pipeline"
        description="ML → группировка → LLM+RAG → рубрикация, с сохранением в Word"
      >
        <Button size="sm" onClick={run} disabled={!newsForRun.length}>
          <Play className="h-3.5 w-3.5" />
          Запустить
        </Button>
      </PageHeader>

      <div className="mb-3 grid gap-3 rounded-lg border border-border bg-card p-3 md:grid-cols-[170px_1fr_1fr_1fr]">
        <select
          value={reportType}
          onChange={(e) => setReportType(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          {REPORT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        {[
          ['ML', ml, setMl],
          ['Группировка', group, setGroup],
          ['RAG', rag, setRag],
        ].map(([label, value, setter]) => (
          <div key={label as string}>
            <div className="mb-1 flex justify-between text-[11px] text-muted-foreground">
              <span>{label as string}</span>
              <span className="tabular-nums text-foreground">{value as number}%</span>
            </div>
            <input
              type="range"
              min={20}
              max={95}
              value={value as number}
              onChange={(e) => (setter as (n: number) => void)(Number(e.target.value))}
              className="w-full accent-primary"
            />
          </div>
        ))}
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-4 text-[12px]">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={skipGrouping}
            onChange={(e) => setSkipGrouping(e.target.checked)}
            className="accent-primary"
          />
          Без группировки
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={cleanText}
            onChange={(e) => setCleanText(e.target.checked)}
            className="accent-primary"
          />
          Очищать тексты через LLM
        </label>
        <span className="text-muted-foreground">
          в работу: {newsForRun.length}
          {filteredNews ? ' (после классификации)' : ''}
        </span>
      </div>

      {/* ── Классификация перед рубрикацией ── */}
      <div className="mb-3 rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-3 border-b border-border px-3 py-2">
          <span className="text-[12px] font-medium">Классификация</span>
          <label className="flex items-center gap-2 text-[12px]">
            <input
              type="checkbox"
              checked={useLlm}
              onChange={(e) => setUseLlm(e.target.checked)}
              className="accent-primary"
            />
            Проверять через LLM
          </label>
          <Button
            size="sm"
            variant="outline"
            onClick={runClassify}
            disabled={classifyBusy || !summary.length}
          >
            {classifyBusy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Filter className="h-3.5 w-3.5" />
            )}
            Классифицировать
          </Button>
          {classifyResult && (
            <span className="text-[11.5px] text-muted-foreground">
              ML: {classifyResult.stage1_count} из {classifiedAtCount} · итог:{' '}
              {classifyResult.final_count}
            </span>
          )}
          {classifyStale && (
            <span className="text-[11.5px] text-amber-500">
              сводка изменилась — переклассифицируйте
            </span>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {classifyResult && (
              <>
                <Button size="sm" variant="ghost" onClick={selectOnlyApproved}>
                  Только ДА
                </Button>
                <Button size="sm" variant="ghost" onClick={selectAll}>
                  Все
                </Button>
                <Button
                  size="sm"
                  onClick={takeSelected}
                  disabled={selectedIds.size === 0}
                >
                  Взять выбранное ({selectedIds.size})
                </Button>
              </>
            )}
            {filteredNews && (
              <>
                <span className="text-[11.5px] text-emerald-400">
                  фильтр активен: {filteredNews.length}
                </span>
                <Button size="sm" variant="ghost" onClick={() => setFilteredNews(null)}>
                  Сбросить
                </Button>
              </>
            )}
          </div>
        </div>

        {!classifyResult ? (
          <div className="px-3 py-2 text-[12px] text-muted-foreground">
            Прогоните классификацию с текущим порогом ML ({ml}%) — отмечайте нужные
            новости галочками и отправляйте их в рубрикацию, не переключая вкладки.
          </div>
        ) : classifyResult.results.length === 0 ? (
          <div className="px-3 py-2 text-[12px] text-muted-foreground">
            Ничего не прошло фильтр — снизьте порог ML.
          </div>
        ) : (
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-card text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th className="w-10 px-3 py-2 font-medium">Вкл</th>
                  <th className="px-3 py-2 font-medium">Заголовок</th>
                  <th className="w-24 px-3 py-2 font-medium">Вероятность</th>
                  <th className="w-20 px-3 py-2 font-medium">Решение</th>
                </tr>
              </thead>
              <tbody>
                {classifyResult.results.map((r) => (
                  <tr
                    key={r.id}
                    className={`border-b border-border/60 last:border-b-0 ${
                      selectedIds.has(r.id) ? '' : 'opacity-60'
                    }`}
                  >
                    <td className="px-3 py-1.5 align-top">
                      <input
                        type="checkbox"
                        checked={selectedIds.has(r.id)}
                        onChange={() => toggleSelected(r.id)}
                        className="accent-primary"
                      />
                    </td>
                    <td className="px-3 py-1.5 align-top">
                      <div className="font-medium">{r.caption}</div>
                      <div className="text-[11px] text-muted-foreground">
                        {r.source_name} · {r.pub_date}
                        {r.decision === 'НЕТ' && r.reasoning
                          ? ` · ${r.reasoning.slice(0, 80)}`
                          : ''}
                      </div>
                    </td>
                    <td className="px-3 py-1.5 align-top tabular-nums">
                      {(r.probability * 100).toFixed(1)}%
                    </td>
                    <td className="px-3 py-1.5 align-top">
                      <Badge variant={r.decision === 'ДА' ? 'default' : 'secondary'}>
                        {r.decision}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {taskId && <div className="mb-3"><TaskProgress task={task} /></div>}

      {result && (
        <div className="mb-4 rounded-lg border border-border bg-card">
          <div className="flex flex-wrap items-center gap-3 border-b border-border px-3 py-2 text-[12px]">
            <span>ML: {result.stage1_count ?? 0}</span>
            <span>групп: {result.stage2_grouped ?? 0}</span>
            <span>дублей: {result.stage2_duplicates ?? 0}</span>
            <span>итог: {result.stage3_count ?? 0}</span>
            {result.save_path && (
              <span className="ml-auto text-emerald-400">сохранено: {result.save_path}</span>
            )}
            <Button
              size="sm"
              variant="outline"
              className={result.save_path ? '' : 'ml-auto'}
              onClick={exportReport}
              disabled={!result.classified_news}
            >
              <FileDown className="h-3.5 w-3.5" />
              В Word
            </Button>
          </div>

          <div className="grid gap-4 p-3 md:grid-cols-2">
            <div>
              <div className="mb-1 text-[11px] uppercase tracking-wide text-muted-foreground">
                Рубрики
              </div>
              {Object.entries(result.classified_news ?? {}).filter(([, v]) => v.length).length ===
              0 ? (
                <div className="text-[12px] text-muted-foreground">Нет результатов</div>
              ) : (
                Object.entries(result.classified_news ?? {})
                  .filter(([, v]) => v.length)
                  .map(([rubric, list]) => (
                    <div key={rubric} className="mb-2">
                      <div className="flex items-center gap-2 text-[12px]">
                        <span className="font-medium">{rubric}</span>
                        <Badge variant="secondary">{list.length}</Badge>
                      </div>
                      <ul className="mt-0.5 space-y-0.5">
                        {list.slice(0, 4).map((it, i) => (
                          <li key={i} className="truncate text-[11.5px] text-muted-foreground">
                            • {it.title}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))
              )}
            </div>
            <div>
              <div className="mb-1 text-[11px] uppercase tracking-wide text-muted-foreground">
                Резюме
              </div>
              <div className="max-h-56 overflow-y-auto whitespace-pre-wrap text-[12px] leading-relaxed text-muted-foreground">
                {result.executive_summary || '—'}
              </div>
            </div>
          </div>

          {decisions.length > 0 && (
            <div className="border-t border-border px-3 py-2.5">
              <div className="flex flex-wrap items-center gap-2 text-[12px]">
                <span>
                  Решения LLM: <span className="text-emerald-400">ДА {decisions.length - rejectedDecisions.length}</span>
                  {' · '}
                  <span className="text-muted-foreground">НЕТ {rejectedDecisions.length}</span>
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  className="ml-auto"
                  onClick={saveDecisions}
                  disabled={savedDecisions}
                >
                  {savedDecisions ? 'Сохранено' : 'Сохранить в базу знаний'}
                </Button>
              </div>
              {rejectedDecisions.length > 0 && (
                <ul className="mt-1.5 space-y-0.5">
                  {rejectedDecisions.slice(0, 5).map((d, i) => (
                    <li key={i} className="truncate text-[11.5px] text-muted-foreground">
                      ✗ {d.caption} — {d.reasoning}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      <div className="rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
          <span className="text-[12px] font-medium">Авто-сводки</span>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <Input
              type="time"
              value={time}
              onChange={(e) => setTime(e.target.value)}
              className="h-8 w-[110px] text-[12px]"
            />
            <Input
              type="number"
              min={1}
              max={72}
              value={hoursBack}
              onChange={(e) => setHoursBack(Number(e.target.value))}
              className="h-8 w-[80px] text-[12px]"
            />
            <Button size="sm" variant="outline" onClick={addSchedule}>
              <Plus className="h-3.5 w-3.5" />
              Добавить
            </Button>
            <Button size="sm" onClick={runNow}>
              <Play className="h-3.5 w-3.5" />
              Сейчас
            </Button>
          </div>
        </div>

        {schedules.length === 0 ? (
          <EmptyState
            icon={Loader2}
            title="Расписаний нет"
            hint="Добавьте время — сводка будет запускаться автоматически и переживёт рестарт."
          />
        ) : (
          schedules.map((s) => (
            <div
              key={s.id}
              className="flex flex-wrap items-center gap-2 border-b border-border/60 px-3 py-2 text-[12px] last:border-b-0"
            >
              <Badge variant={s.active ? 'default' : 'secondary'}>
                {s.active ? 'вкл' : 'выкл'}
              </Badge>
              <span className="font-medium">{s.report_type}</span>
              <span className="tabular-nums text-primary">{s.time}</span>
              <span className="text-muted-foreground">({s.hours_back}ч назад)</span>
              {s.last_status && (
                <Badge variant={s.last_status === 'success' ? 'default' : 'secondary'}>
                  {s.last_status}
                </Badge>
              )}
              <div className="ml-auto flex gap-1">
                <Button variant="ghost" size="sm" onClick={() => toggle(s)}>
                  {s.active ? 'Пауза' : 'Включить'}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => remove(s.id)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          ))
        )}
      </div>
    </>
  )
}
