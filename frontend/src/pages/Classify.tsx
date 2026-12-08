import { useState } from 'react'
import { Loader2, Play } from 'lucide-react'
import { toast } from 'sonner'
import { classifyNews, type ClassifyResult } from '@/lib/api'
import { useSummary } from '@/lib/summary'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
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

export default function Classify() {
  const summary = useSummary()
  const [reportType, setReportType] = useState('Экономика')
  const [threshold, setThreshold] = useState(75)
  const [useLlm, setUseLlm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ClassifyResult | null>(null)

  async function run() {
    if (!summary.length) return
    setBusy(true)
    try {
      const res = await classifyNews({
        news: summary,
        report_type: reportType,
        threshold,
        use_llm: useLlm,
      })
      setResult(res)
      if (res.llm_warning) toast.warning(res.llm_warning)
      else toast.success(`Прошли фильтр: ${res.final_count} из ${summary.length}`)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Классификация"
        description="ML-фильтр по порогу вероятности и опциональная проверка LLM"
      />

      <div className="mb-3 flex flex-wrap items-end gap-3 rounded-lg border border-border bg-card px-3 py-3">
        <div>
          <div className="mb-1 text-[11px] text-muted-foreground">Тип сводки</div>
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
        </div>

        <div className="min-w-[220px]">
          <div className="mb-1 flex items-center justify-between text-[11px] text-muted-foreground">
            <span>Порог ML</span>
            <span className="tabular-nums text-foreground">{threshold}%</span>
          </div>
          <input
            type="range"
            min={30}
            max={95}
            value={threshold}
            onChange={(e) => setThreshold(Number(e.target.value))}
            className="w-full accent-primary"
          />
        </div>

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
          className="ml-auto"
          onClick={run}
          disabled={busy || summary.length === 0}
        >
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
          Запустить
        </Button>
      </div>

      <div className="mb-2 text-[12px] text-muted-foreground">
        Новостей в сводке: {summary.length}
        {result && ` · прошли ML: ${result.stage1_count} · итог: ${result.final_count}`}
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        {!result ? (
          <EmptyState
            title="Нет результата"
            hint="Добавьте новости в сводку и запустите классификацию."
          />
        ) : result.results.length === 0 ? (
          <EmptyState title="Ничего не прошло фильтр" hint="Попробуйте снизить порог." />
        ) : (
          <table className="w-full text-[12.5px]">
            <thead className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Заголовок</th>
                <th className="w-24 px-3 py-2 font-medium">Вероятность</th>
                <th className="w-24 px-3 py-2 font-medium">Решение</th>
                <th className="px-3 py-2 font-medium">Обоснование</th>
              </tr>
            </thead>
            <tbody>
              {result.results.map((r) => (
                <tr key={r.id} className="border-b border-border/60 last:border-b-0">
                  <td className="px-3 py-2 align-top">
                    <div className="font-medium">{r.caption}</div>
                    <div className="text-[11px] text-muted-foreground">
                      {r.source_name} · {r.pub_date}
                    </div>
                  </td>
                  <td className="px-3 py-2 align-top tabular-nums">
                    {(r.probability * 100).toFixed(1)}%
                  </td>
                  <td className="px-3 py-2 align-top">
                    <Badge variant={r.decision === 'ДА' ? 'default' : 'secondary'}>
                      {r.decision}
                    </Badge>
                  </td>
                  <td className="px-3 py-2 align-top text-muted-foreground">{r.reasoning}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  )
}
