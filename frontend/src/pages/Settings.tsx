import { useEffect, useState } from 'react'
import { RotateCcw, Save } from 'lucide-react'
import { toast } from 'sonner'
import {
  getRagStats,
  getSettings,
  ragAction,
  resetSettings,
  saveSettings,
  type RagStats,
  type SettingsPayload,
} from '@/lib/api'
import { useTaskStream } from '@/lib/task'
import PageHeader from '@/components/common/PageHeader'
import TaskProgress from '@/components/common/TaskProgress'
import Stat from '@/components/common/Stat'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

const REPORT_TYPES = ['Экономика', 'Обзор СМИ', 'ЧП']
const TIMEOUT_LABELS: Record<string, string> = {
  llm_classify: 'LLM-классификация',
  llm_dedup: 'LLM-дедупликация',
  llm_summary: 'LLM-резюме',
  llm_clean: 'LLM-очистка',
  embeddings: 'Эмбеддинги',
}

export default function Settings() {
  const [data, setData] = useState<SettingsPayload | null>(null)
  const [ml, setMl] = useState<Record<string, number>>({})
  const [timeouts, setTimeouts] = useState<Record<string, number>>({})
  const [prompts, setPrompts] = useState<Record<string, string>>({})
  const [rag, setRag] = useState<RagStats | null>(null)
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useTaskStream(taskId)

  async function load() {
    try {
      const res = await getSettings()
      setData(res)
      setMl(res.ml_thresholds)
      setTimeouts(res.timeouts)
      setPrompts(res.custom_prompts)
    } catch (e) {
      toast.error((e as Error).message)
    }
    try {
      setRag(await getRagStats())
    } catch {
      setRag(null)
    }
  }

  useEffect(() => {
    load()
  }, [])

  async function save() {
    try {
      await saveSettings({ ml_thresholds: ml, timeouts, custom_prompts: prompts })
      toast.success('Настройки сохранены')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function reset(key: string) {
    try {
      await resetSettings(key)
      await load()
      toast.success('Сброшено')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function runRag(action: 'scan' | 'reindex' | 'cleanup' | 'full-reindex') {
    try {
      const res = await ragAction(action)
      setTaskId(res.task_id)
      toast.info('Задача поставлена')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Настройки" description="Пороги, таймауты, промпты и RAG-индекс">
        <Button variant="outline" size="sm" onClick={() => reset('all')}>
          <RotateCcw className="h-3.5 w-3.5" />
          Сбросить всё
        </Button>
        <Button size="sm" onClick={save}>
          <Save className="h-3.5 w-3.5" />
          Сохранить
        </Button>
      </PageHeader>

      {taskId && <div className="mb-3"><TaskProgress task={task} /></div>}

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-[12px] font-medium">Пороги ML</span>
            <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => reset('ml_thresholds')}>
              сбросить
            </button>
          </div>
          <div className="space-y-3 p-3">
            {REPORT_TYPES.map((rt) => (
              <div key={rt}>
                <div className="mb-1 flex justify-between text-[12px]">
                  <span>{rt}</span>
                  <span className="tabular-nums text-muted-foreground">
                    {Math.round((ml[rt] ?? 0) * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={5}
                  max={99}
                  value={Math.round((ml[rt] ?? 0) * 100)}
                  onChange={(e) => setMl({ ...ml, [rt]: Number(e.target.value) / 100 })}
                  className="w-full accent-primary"
                />
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-[12px] font-medium">Таймауты, сек</span>
            <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => reset('timeouts')}>
              сбросить
            </button>
          </div>
          <div className="grid gap-2 p-3 sm:grid-cols-2">
            {Object.keys(TIMEOUT_LABELS).map((key) => (
              <label key={key} className="text-[12px]">
                <span className="mb-1 block text-muted-foreground">{TIMEOUT_LABELS[key]}</span>
                <Input
                  type="number"
                  min={30}
                  max={3600}
                  value={timeouts[key] ?? 0}
                  onChange={(e) => setTimeouts({ ...timeouts, [key]: Number(e.target.value) })}
                  className="h-8 text-[12px]"
                />
              </label>
            ))}
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card lg:col-span-2">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-[12px] font-medium">Кастомные промпты</span>
            <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => reset('custom_prompts')}>
              сбросить
            </button>
          </div>
          <div className="grid gap-3 p-3 md:grid-cols-3">
            {REPORT_TYPES.map((rt) => (
              <label key={rt} className="text-[12px]">
                <span className="mb-1 block text-muted-foreground">{rt}</span>
                <textarea
                  value={prompts[rt] ?? ''}
                  onChange={(e) => setPrompts({ ...prompts, [rt]: e.target.value })}
                  placeholder={data?.default_prompts?.[rt] ?? 'Встроенный промпт'}
                  className="min-h-[160px] w-full resize-y rounded-md border border-input bg-transparent p-2 text-[11.5px] outline-none focus:ring-1 focus:ring-ring"
                />
              </label>
            ))}
          </div>
        </section>

        <section className="rounded-lg border border-border bg-card lg:col-span-2">
          <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
            <span className="text-[12px] font-medium">RAG-индекс</span>
            {rag && <Badge variant="secondary">записей: {rag.total}</Badge>}
            <Badge variant="secondary">с эмбеддингами: {rag?.with_embeddings ?? 0}</Badge>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" onClick={() => runRag('scan')}>
                Сканировать DOCX
              </Button>
              <Button variant="outline" size="sm" onClick={() => runRag('reindex')}>
                Догенерировать эмбеддинги
              </Button>
              <Button variant="outline" size="sm" onClick={() => runRag('cleanup')}>
                Очистить
              </Button>
              <Button variant="outline" size="sm" onClick={() => runRag('full-reindex')}>
                Полная переиндексация
              </Button>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3 p-3">
            {REPORT_TYPES.map((rt) => (
              <Stat key={rt} label={rt} value={rag?.by_type?.[rt] ?? 0} />
            ))}
          </div>
        </section>
      </div>
    </>
  )
}
