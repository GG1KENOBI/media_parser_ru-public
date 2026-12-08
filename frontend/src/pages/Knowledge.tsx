import { useEffect, useState } from 'react'
import { BookOpen, Loader2, Pencil, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  addKnowledge,
  deleteKnowledge,
  getKnowledge,
  updateKnowledge,
  type KnowledgeExample,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import Stat from '@/components/common/Stat'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'

const REPORT_TYPES = ['Экономика', 'Обзор СМИ', 'ЧП']

export default function Knowledge() {
  const [items, setItems] = useState<KnowledgeExample[]>([])
  const [stats, setStats] = useState<Record<string, { yes: number; no: number; total: number }>>({})
  const [reportType, setReportType] = useState('')
  const [decision, setDecision] = useState('')
  const [loading, setLoading] = useState(false)

  const [caption, setCaption] = useState('')
  const [reasoning, setReasoning] = useState('')
  const [newType, setNewType] = useState('Экономика')
  const [newDecision, setNewDecision] = useState('ДА')

  const [editingId, setEditingId] = useState<number | null>(null)
  const [editType, setEditType] = useState('Экономика')
  const [editDecision, setEditDecision] = useState('ДА')
  const [editReasoning, setEditReasoning] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)

  async function load() {
    setLoading(true)
    try {
      const res = await getKnowledge({
        report_type: reportType || undefined,
        decision: decision || undefined,
        active_only: false,
      })
      setItems(res.examples)
      setStats(res.stats)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [reportType, decision])

  async function add() {
    if (!caption.trim()) return
    try {
      await addKnowledge({
        report_type: newType,
        decision: newDecision,
        caption: caption.trim(),
        reasoning,
      })
      setCaption('')
      setReasoning('')
      await load()
      toast.success('Пример добавлен')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function toggle(ex: KnowledgeExample) {
    try {
      await updateKnowledge(ex.id, { is_active: !ex.is_active })
      await load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(id: number) {
    try {
      await deleteKnowledge(id)
      await load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  function startEdit(ex: KnowledgeExample) {
    setEditingId(ex.id)
    setEditType(ex.report_type)
    setEditDecision(ex.decision)
    setEditReasoning(ex.reasoning || '')
  }

  function cancelEdit() {
    setEditingId(null)
    setSavingEdit(false)
  }

  async function saveEdit() {
    if (editingId == null) return
    setSavingEdit(true)
    try {
      await updateKnowledge(editingId, {
        report_type: editType,
        decision: editDecision,
        reasoning: editReasoning,
      })
      setEditingId(null)
      await load()
      toast.success('Решение обновлено')
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setSavingEdit(false)
    }
  }

  return (
    <>
      <PageHeader
        title="База знаний"
        description="Few-shot примеры решений аналитика для LLM"
      >
        <Badge variant="secondary">всего: {items.length}</Badge>
      </PageHeader>

      <div className="mb-4 grid grid-cols-3 gap-3">
        {REPORT_TYPES.map((rt) => (
          <Stat
            key={rt}
            label={rt}
            value={stats[rt]?.total ?? 0}
            hint={`ДА ${stats[rt]?.yes ?? 0} · НЕТ ${stats[rt]?.no ?? 0}`}
          />
        ))}
      </div>

      <div className="mb-3 grid gap-2 rounded-lg border border-border bg-card p-3 md:grid-cols-[170px_120px_1fr_auto]">
        <select
          value={newType}
          onChange={(e) => setNewType(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          {REPORT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        <select
          value={newDecision}
          onChange={(e) => setNewDecision(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="ДА">ДА</option>
          <option value="НЕТ">НЕТ</option>
        </select>
        <Input
          placeholder="Заголовок новости"
          value={caption}
          onChange={(e) => setCaption(e.target.value)}
          className="h-8 text-[12px]"
        />
        <Button size="sm" onClick={add} disabled={!caption.trim()}>
          <Plus className="h-3.5 w-3.5" />
          Добавить
        </Button>
        <Input
          placeholder="Обоснование (необязательно)"
          value={reasoning}
          onChange={(e) => setReasoning(e.target.value)}
          className="h-8 text-[12px] md:col-span-3"
        />
      </div>

      <div className="mb-2 flex flex-wrap items-center gap-2">
        <select
          value={reportType}
          onChange={(e) => setReportType(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="">Все типы</option>
          {REPORT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        <select
          value={decision}
          onChange={(e) => setDecision(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="">Все решения</option>
          <option value="ДА">ДА</option>
          <option value="НЕТ">НЕТ</option>
        </select>
        {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        {items.length === 0 ? (
          <EmptyState icon={BookOpen} title="Примеров нет" hint="Добавьте первые решения аналитика." />
        ) : (
          items.map((ex) => (
            <div key={ex.id} className="border-b border-border/60 last:border-b-0">
              <div className="flex items-start gap-3 px-3 py-2">
                <Badge variant={ex.decision === 'ДА' ? 'default' : 'secondary'}>
                  {ex.decision}
                </Badge>
                <div className="min-w-0 flex-1">
                  <div className={`text-[12.5px] font-medium ${ex.is_active ? '' : 'opacity-50'}`}>
                    {ex.caption}
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    {ex.report_type} · {ex.user} · {ex.created_at}
                  </div>
                  {ex.reasoning && (
                    <div className="mt-0.5 text-[11.5px] text-muted-foreground">{ex.reasoning}</div>
                  )}
                </div>
                <Button variant="ghost" size="sm" onClick={() => startEdit(ex)}>
                  <Pencil className="h-3.5 w-3.5" />
                  Изменить
                </Button>
                <Button variant="ghost" size="sm" onClick={() => toggle(ex)}>
                  {ex.is_active ? 'Выкл' : 'Вкл'}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => remove(ex.id)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>

              {editingId === ex.id && (
                <div className="border-t border-border/60 bg-muted/20 px-3 py-3">
                  <div className="flex flex-wrap gap-2">
                    <select
                      value={editType}
                      onChange={(e) => setEditType(e.target.value)}
                      className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
                    >
                      {REPORT_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                    <select
                      value={editDecision}
                      onChange={(e) => setEditDecision(e.target.value)}
                      className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
                    >
                      <option value="ДА">ДА</option>
                      <option value="НЕТ">НЕТ</option>
                    </select>
                  </div>
                  <Textarea
                    value={editReasoning}
                    onChange={(e) => setEditReasoning(e.target.value)}
                    placeholder="Обоснование решения"
                    className="mt-2 min-h-[60px] text-[12px]"
                  />
                  <div className="mt-2 flex items-center gap-2">
                    <Button size="sm" onClick={saveEdit} disabled={savingEdit}>
                      {savingEdit && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                      Сохранить
                    </Button>
                    <Button size="sm" variant="ghost" onClick={cancelEdit} disabled={savingEdit}>
                      Отмена
                    </Button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </>
  )
}
