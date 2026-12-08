import { useEffect, useMemo, useState } from 'react'
import {
  CalendarClock,
  Check,
  Clock3,
  Eye,
  Focus as FocusIcon,
  Loader2,
  Pause,
  Pencil,
  Play,
  Plus,
  Search,
  Send,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  createFocusReport,
  deleteFocusReport,
  getFocusReport,
  getFocusReports,
  getTgChannels,
  previewFocusDraft,
  previewFocusReport,
  runFocusReport,
  updateFocusReport,
  type FocusChannelDetail,
  type FocusListResponse,
  type FocusPost,
  type FocusPreview,
  type FocusReport,
  type TgChannel,
} from '@/lib/api'
import { useTaskStream } from '@/lib/task'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import TaskProgress from '@/components/common/TaskProgress'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function HighlightedText({
  text,
  keywords,
  className,
}: {
  text: string
  keywords: string[]
  className?: string
}) {
  const parts = useMemo(() => {
    const unique = Array.from(new Set(keywords.filter(Boolean)))
      .sort((a, b) => b.length - a.length)
    if (!unique.length) return [{ text, match: false }]
    const pattern = new RegExp(`(${unique.map(escapeRegExp).join('|')})`, 'gi')
    const keys = new Set(unique.map((keyword) => keyword.toLowerCase()))
    return text
      .split(pattern)
      .filter((part) => part !== '')
      .map((part) => ({ text: part, match: keys.has(part.toLowerCase()) }))
  }, [text, keywords])

  return (
    <span className={className}>
      {parts.map((part, index) =>
        part.match ? (
          <mark
            key={`${index}-${part.text}`}
            className="rounded-[3px] bg-primary/15 px-0.5 font-medium text-primary"
          >
            {part.text}
          </mark>
        ) : (
          <span key={`${index}-${part.text}`}>{part.text}</span>
        ),
      )}
    </span>
  )
}

function statusLabel(status: string) {
  if (status === 'running') return 'Собирается'
  if (status === 'success') return 'Готова'
  if (status === 'empty') return 'Нет совпадений'
  if (status === 'error') return 'Ошибка'
  return 'Ещё не запускалась'
}

function statusTone(status: string) {
  if (status === 'running') return 'border-amber-500/30 bg-amber-500/10 text-amber-300'
  if (status === 'success') return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
  if (status === 'empty') return 'border-border bg-muted/50 text-muted-foreground'
  if (status === 'error') return 'border-destructive/30 bg-destructive/10 text-destructive'
  return 'border-border bg-muted/30 text-muted-foreground'
}

function KeywordChip({ keyword, onRemove }: { keyword: string; onRemove?: () => void }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-primary/20 bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">
      {keyword}
      {onRemove && (
        <button type="button" onClick={onRemove} className="text-primary/60 hover:text-primary">
          <X className="h-3 w-3" />
        </button>
      )}
    </span>
  )
}

function PostCard({ post }: { post: FocusPost }) {
  const showTitle = post.title && !post.text.startsWith(post.title.slice(0, 80))
  return (
    <article className="rounded-lg border border-border/70 bg-background/40 p-3">
      <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        <span className="rounded-full bg-primary/10 px-2 py-0.5 font-medium text-primary">
          {post.channel_name}
        </span>
        <span>@{post.channel_username}</span>
        <span>·</span>
        <span>{post.posted_at_display || post.posted_at}</span>
        <a
          href={post.url}
          target="_blank"
          rel="noreferrer"
          className="ml-auto text-primary hover:underline"
        >
          открыть
        </a>
      </div>
      {showTitle && (
        <div className="mb-1 text-[13px] font-semibold leading-snug">
          <HighlightedText text={post.title} keywords={post.matched_keywords} />
        </div>
      )}
      <div className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-foreground/90">
        <HighlightedText text={post.text} keywords={post.matched_keywords} />
      </div>
      {post.matched_keywords.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {post.matched_keywords.map((keyword) => (
            <KeywordChip key={keyword} keyword={keyword} />
          ))}
        </div>
      )}
    </article>
  )
}

export default function FocusPage() {
  const [data, setData] = useState<FocusListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<FocusReport | null>(null)
  const [name, setName] = useState('')
  const [channels, setChannels] = useState<FocusChannelDetail[]>([])
  const [keywords, setKeywords] = useState<string[]>([])
  const [keywordInput, setKeywordInput] = useState('')
  const [channelQuery, setChannelQuery] = useState('')
  const [channelResults, setChannelResults] = useState<TgChannel[]>([])
  const [channelLoading, setChannelLoading] = useState(false)
  const [preview, setPreview] = useState<FocusPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [taskId, setTaskId] = useState<string | null>(null)
  const [detail, setDetail] = useState<FocusReport | null>(null)
  const [detailPreview, setDetailPreview] = useState<FocusPreview | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const task = useTaskStream(taskId)

  async function refresh() {
    try {
      const response = await getFocusReports()
      setData(response)
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void refresh()
  }, [])

  useEffect(() => {
    if (!task) return
    if (task.status === 'completed') {
      toast.success('Фокус-сводка собрана')
      setTaskId(null)
      void refresh()
    } else if (task.status === 'failed') {
      toast.error(task.error || 'Не удалось собрать фокус-сводку')
      setTaskId(null)
      void refresh()
    }
  }, [task?.status])

  useEffect(() => {
    if (!dialogOpen) return
    let cancelled = false
    setChannelLoading(true)
    const timer = window.setTimeout(async () => {
      try {
        const query = channelQuery
          .trim()
          .replace(/^@/, '')
          .replace(/^https?:\/\/t\.me\//i, '')
        const response = await getTgChannels({
          q: query || undefined,
          sort: query ? 'name' : 'subscribers',
          per_page: 30,
        })
        if (!cancelled) setChannelResults(response.channels)
      } catch (error) {
        if (!cancelled) toast.error((error as Error).message)
      } finally {
        if (!cancelled) setChannelLoading(false)
      }
    }, 250)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [channelQuery, dialogOpen])

  function openCreate() {
    if (data && !data.can_create) {
      toast.info('Достигнут лимит в 3 фокус-сводки. Удалите одну, чтобы создать новую.')
      return
    }
    setEditing(null)
    setName('')
    setChannels([])
    setKeywords([])
    setKeywordInput('')
    setChannelQuery('')
    setPreview(null)
    setDialogOpen(true)
  }

  function openEdit(report: FocusReport) {
    setEditing(report)
    setName(report.name)
    setChannels(
      (report.channel_details || report.channels.map((username) => ({
        username,
        name: username,
        subscribers: 0,
      }))).map((channel) => ({ ...channel })),
    )
    setKeywords([...report.keywords])
    setKeywordInput('')
    setChannelQuery('')
    setPreview(null)
    setDialogOpen(true)
  }

  function toggleChannel(channel: TgChannel) {
    setChannels((current) => {
      const exists = current.some((item) => item.username === channel.username)
      if (exists) return current.filter((item) => item.username !== channel.username)
      return [
        ...current,
        {
          username: channel.username,
          name: channel.name,
          subscribers: channel.subscribers || 0,
          topic_group_label: channel.topic_group_label,
        },
      ]
    })
  }

  function addKeywords(raw: string) {
    const next = raw
      .split(/[,\n;]+/)
      .map((item) => item.trim())
      .filter(Boolean)
    if (!next.length) return
    setKeywords((current) => {
      const seen = new Set(current.map((keyword) => keyword.toLowerCase()))
      const result = [...current]
      for (const keyword of next) {
        const key = keyword.toLowerCase()
        if (seen.has(key) || result.length >= 50) continue
        seen.add(key)
        result.push(keyword.slice(0, 80))
      }
      return result
    })
    setKeywordInput('')
  }

  async function checkPreview() {
    if (!channels.length || !keywords.length) {
      toast.info('Сначала выберите каналы и добавьте ключевые слова')
      return
    }
    setPreviewLoading(true)
    try {
      const response = await previewFocusDraft({
        channels: channels.map((channel) => channel.username),
        keywords,
        hours: 24,
      })
      setPreview(response)
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setPreviewLoading(false)
    }
  }

  async function save() {
    if (!name.trim()) {
      toast.info('Введите название сводки')
      return
    }
    if (!channels.length) {
      toast.info('Выберите хотя бы один канал')
      return
    }
    if (!keywords.length) {
      toast.info('Добавьте хотя бы одно ключевое слово')
      return
    }
    setSaving(true)
    try {
      if (editing) {
        await updateFocusReport(editing.id, {
          name: name.trim(),
          channels: channels.map((channel) => channel.username),
          keywords,
        })
        toast.success('Фокус-сводка обновлена')
      } else {
        await createFocusReport({
          name: name.trim(),
          channels: channels.map((channel) => channel.username),
          keywords,
        })
        toast.success('Фокус-сводка создана')
      }
      setDialogOpen(false)
      await refresh()
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function run(report: FocusReport) {
    try {
      const response = await runFocusReport(report.id)
      setTaskId(response.task_id)
      toast.info('Сборка запущена')
      await refresh()
    } catch (error) {
      toast.error((error as Error).message)
    }
  }

  async function toggleActive(report: FocusReport) {
    try {
      await updateFocusReport(report.id, { is_active: !report.is_active })
      await refresh()
    } catch (error) {
      toast.error((error as Error).message)
    }
  }

  async function remove(report: FocusReport) {
    if (!window.confirm(`Удалить фокус-сводку «${report.name}»?`)) return
    try {
      await deleteFocusReport(report.id)
      toast.success('Фокус-сводка удалена')
      if (detail?.id === report.id) setDetail(null)
      await refresh()
    } catch (error) {
      toast.error((error as Error).message)
    }
  }

  async function openDetail(report: FocusReport) {
    setDetail(report)
    setDetailPreview(null)
    setDetailLoading(true)
    try {
      const [fresh, previewResponse] = await Promise.all([
        getFocusReport(report.id),
        previewFocusReport(report.id, 24),
      ])
      setDetail(fresh.report)
      setDetailPreview(previewResponse)
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setDetailLoading(false)
    }
  }

  const reports = data?.reports ?? []
  const usedCount = data?.is_admin ? reports.length : (data?.used ?? 0)
  const totalKeywords = reports.reduce((sum, report) => sum + report.keyword_count, 0)
  const totalChannels = reports.reduce((sum, report) => sum + report.channel_count, 0)

  return (
    <>
      <PageHeader
        title="Фокус"
        description="Сводки по ключевым словам в выбранных Telegram-каналах"
      >
        <Badge variant="secondary" className="gap-1.5">
          <Clock3 className="h-3 w-3" />
          09:00 · 14:00 · 18:00
        </Badge>
        <Button size="sm" onClick={openCreate} disabled={data ? !data.can_create : false}>
          <Plus className="h-3.5 w-3.5" />
          Новая сводка
        </Button>
      </PageHeader>

      <section className="mb-5 grid gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-primary/15 bg-gradient-to-br from-primary/15 via-primary/5 to-transparent p-4">
          <div className="flex items-center gap-2 text-[11px] font-medium uppercase tracking-wide text-primary">
            <FocusIcon className="h-3.5 w-3.5" />
            Фокус-мониторинг
          </div>
          <div className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
            Выберите каналы и ключевые слова. Каждый пост с совпадением попадёт в сводку,
            а слова будут подсвечены в тексте.
          </div>
        </div>
        <div className="rounded-xl border border-border bg-card p-4">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Сводок</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold tabular-nums">{usedCount}</span>
            <span className="text-[12px] text-muted-foreground">
              {data?.is_admin ? 'без лимита' : `из ${data?.limit ?? 3}`}
            </span>
          </div>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-all"
              style={{
                width: data?.is_admin
                  ? '100%'
                  : `${Math.min(100, (usedCount / (data?.limit ?? 3)) * 100)}%`,
              }}
            />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="rounded-xl border border-border bg-card p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Каналов</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{totalChannels}</div>
          </div>
          <div className="rounded-xl border border-border bg-card p-4">
            <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Слов</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{totalKeywords}</div>
          </div>
        </div>
      </section>

      {taskId && (
        <div className="mb-4">
          <TaskProgress task={task} />
        </div>
      )}

      {loading ? (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((index) => (
            <div key={index} className="h-52 animate-pulse rounded-xl border border-border bg-card" />
          ))}
        </div>
      ) : reports.length === 0 ? (
        <EmptyState
          icon={FocusIcon}
          title="Фокус-сводок пока нет"
          hint="Выберите каналы и ключевые слова — GeNA будет собирать сводку в 09:00, 14:00 и 18:00 и сохранять её в общее хранилище."
        >
          <Button size="sm" className="mt-2" onClick={openCreate}>
            <Sparkles className="h-3.5 w-3.5" />
            Создать первую сводку
          </Button>
        </EmptyState>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {reports.map((report) => (
            <article
              key={report.id}
              onClick={() => void openDetail(report)}
              className="group flex cursor-pointer flex-col rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/30 hover:bg-accent/20"
            >
              <div className="flex items-start gap-2">
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
                  <FocusIcon className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13.5px] font-semibold">{report.name}</div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                    {data?.is_admin && <span className="truncate">{report.owner}</span>}
                    <span
                      className={`inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px] ${statusTone(
                        report.last_status,
                      )}`}
                    >
                      {statusLabel(report.last_status)}
                    </span>
                    {!report.is_active && <Badge variant="outline">Пауза</Badge>}
                  </div>
                </div>
                <div className="flex shrink-0 gap-0.5 opacity-0 transition-opacity group-hover:opacity-100">
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    title="Изменить"
                    onClick={(event) => {
                      event.stopPropagation()
                      openEdit(report)
                    }}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    title="Удалить"
                    onClick={(event) => {
                      event.stopPropagation()
                      void remove(report)
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap gap-1">
                {report.keywords.slice(0, 4).map((keyword) => (
                  <KeywordChip key={keyword} keyword={keyword} />
                ))}
                {report.keywords.length > 4 && (
                  <span className="self-center text-[11px] text-muted-foreground">
                    +{report.keywords.length - 4}
                  </span>
                )}
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] text-muted-foreground">
                <div className="flex items-center gap-1.5">
                  <Send className="h-3 w-3" />
                  {report.channel_count} каналов
                </div>
                <div className="flex items-center gap-1.5">
                  <CalendarClock className="h-3 w-3" />
                  {report.last_run_at || 'ещё не собиралась'}
                </div>
              </div>

              <div className="mt-4 flex items-center gap-1.5 border-t border-border/60 pt-3">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={report.last_status === 'running'}
                  onClick={(event) => {
                    event.stopPropagation()
                    void run(report)
                  }}
                >
                  {report.last_status === 'running' ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  Собрать
                </Button>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  title="Открыть"
                  onClick={(event) => {
                    event.stopPropagation()
                    void openDetail(report)
                  }}
                >
                  <Eye className="h-3.5 w-3.5" />
                </Button>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  title={report.is_active ? 'Поставить на паузу' : 'Включить'}
                  onClick={(event) => {
                    event.stopPropagation()
                    void toggleActive(report)
                  }}
                >
                  {report.is_active ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                </Button>
                <div className="ml-auto text-[10.5px] text-muted-foreground">
                  {report.last_error ? 'ошибка запуска' : ''}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{editing ? 'Настроить фокус-сводку' : 'Новая фокус-сводка'}</DialogTitle>
            <DialogDescription>
              Сводка будет собираться в 09:00, 14:00 и 18:00. В неё попадут посты выбранных
              каналов, где встречается хотя бы одно ключевое слово.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <div>
              <label className="mb-1.5 block text-[12px] font-medium">Название сводки</label>
              <Input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Например: Энергетика и транспорт"
                maxLength={120}
              />
              <div className="mt-1 text-[11px] text-muted-foreground">
                Это название увидят в архиве и в имени DOCX-файла.
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-[12px] font-medium">Каналы</label>
                <span className="text-[11px] text-muted-foreground">
                  выбрано: {channels.length}
                </span>
              </div>
              {channels.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {channels.map((channel) => (
                    <span
                      key={channel.username}
                      className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary/70 px-2 py-0.5 text-[11px]"
                    >
                      <span className="max-w-[180px] truncate">{channel.name}</span>
                      <button
                        type="button"
                        onClick={() =>
                          setChannels((current) =>
                            current.filter((item) => item.username !== channel.username),
                          )
                        }
                        className="text-muted-foreground hover:text-foreground"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              )}
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
                <Input
                  value={channelQuery}
                  onChange={(event) => setChannelQuery(event.target.value)}
                  placeholder="Найти канал по названию или @username"
                  className="pl-8"
                />
              </div>
              <div className="mt-2 max-h-48 overflow-y-auto rounded-lg border border-border">
                {channelLoading ? (
                  <div className="flex items-center justify-center gap-2 px-3 py-6 text-[12px] text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Ищем каналы…
                  </div>
                ) : channelResults.length === 0 ? (
                  <div className="px-3 py-6 text-center text-[12px] text-muted-foreground">
                    Ничего не найдено
                  </div>
                ) : (
                  channelResults.map((channel) => {
                    const checked = channels.some((item) => item.username === channel.username)
                    return (
                      <div
                        key={channel.username}
                        role="button"
                        tabIndex={0}
                        onClick={() => toggleChannel(channel)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault()
                            toggleChannel(channel)
                          }
                        }}
                        className="flex cursor-pointer items-center gap-2 border-b border-border/50 px-2.5 py-2 text-[12px] last:border-b-0 hover:bg-accent/40"
                      >
                        <span onClick={(event) => event.stopPropagation()}>
                          <Checkbox
                            checked={checked}
                            onCheckedChange={() => toggleChannel(channel)}
                          />
                        </span>
                        <span className="min-w-0 flex-1 truncate">{channel.name}</span>
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          @{channel.username}
                        </span>
                        <span className="w-16 shrink-0 text-right text-[10.5px] tabular-nums text-muted-foreground">
                          {channel.subscribers ? `${Math.round(channel.subscribers / 1000)}k` : ''}
                        </span>
                        {checked && <Check className="h-3.5 w-3.5 shrink-0 text-primary" />}
                      </div>
                    )
                  })
                )}
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-[12px] font-medium">Ключевые слова</label>
                <span className="text-[11px] text-muted-foreground">{keywords.length} / 50</span>
              </div>
              <div className="mb-2 flex flex-wrap gap-1.5">
                {keywords.map((keyword) => (
                  <KeywordChip
                    key={keyword}
                    keyword={keyword}
                    onRemove={() =>
                      setKeywords((current) => current.filter((item) => item !== keyword))
                    }
                  />
                ))}
              </div>
              <div className="flex gap-2">
                <Input
                  value={keywordInput}
                  onChange={(event) => setKeywordInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      addKeywords(keywordInput)
                    }
                  }}
                  placeholder="Например: санкции, поставки, авария"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => addKeywords(keywordInput)}
                  disabled={!keywordInput.trim()}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Добавить
                </Button>
              </div>
              <div className="mt-1 text-[11px] text-muted-foreground">
                Можно ввести несколько слов через запятую. Регистр не важен. Слова
                ищутся по границам, чтобы «управление п» не находило «управление
                права». Для окончаний используйте основу от 4 букв (санкц) или
                добавьте <code>*</code> в конце.
              </div>
            </div>

            <div className="rounded-lg border border-border bg-muted/20 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => void checkPreview()}
                  disabled={previewLoading || !channels.length || !keywords.length}
                >
                  {previewLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Eye className="h-3.5 w-3.5" />
                  )}
                  Проверить за 24 часа
                </Button>
                {preview && (
                  <span className="text-[12px] text-muted-foreground">
                    Найдено <strong className="text-foreground">{preview.total}</strong> публикаций
                  </span>
                )}
              </div>
              {preview && preview.posts.length > 0 && (
                <div className="mt-2 space-y-1.5">
                  {preview.posts.slice(0, 3).map((post) => (
                    <div key={post.id} className="text-[11.5px] text-muted-foreground">
                      <span className="rounded bg-primary/10 px-1 text-primary">
                        {post.channel_name}
                      </span>{' '}
                      <HighlightedText
                        text={post.title || post.text.slice(0, 120)}
                        keywords={post.matched_keywords}
                      />
                    </div>
                  ))}
                  {preview.truncated && (
                    <div className="text-[11px] text-muted-foreground">
                      Показаны первые {preview.posts.length} из {preview.total}.
                    </div>
                  )}
                </div>
              )}
              {preview && preview.posts.length === 0 && (
                <div className="mt-2 text-[11.5px] text-muted-foreground">
                  За последние 24 часа совпадений нет. Сводка всё равно будет создана по расписанию.
                </div>
              )}
            </div>
          </div>

          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setDialogOpen(false)}>
              Отмена
            </Button>
            <Button size="sm" onClick={() => void save()} disabled={saving}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
              {editing ? 'Сохранить' : 'Создать'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!detail} onOpenChange={(open) => !open && setDetail(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
          {detail && (
            <>
              <DialogHeader>
                <div className="flex items-start gap-2">
                  <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
                    <FocusIcon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <DialogTitle className="truncate text-[15px]">{detail.name}</DialogTitle>
                    <DialogDescription>
                      {detail.channel_count} каналов · {detail.keyword_count} ключевых слов ·
                      сборка в 09:00, 14:00 и 18:00
                    </DialogDescription>
                  </div>
                </div>
              </DialogHeader>

              <div className="flex flex-wrap gap-1.5">
                {detail.keywords.map((keyword) => (
                  <KeywordChip key={keyword} keyword={keyword} />
                ))}
              </div>

              <div className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg border border-border bg-card p-3 text-[12px]">
                  <div className="text-[10.5px] uppercase tracking-wide text-muted-foreground">
                    Последний запуск
                  </div>
                  <div className="mt-1 font-medium">{detail.last_run_at || 'ещё не было'}</div>
                  <div className={`mt-1 inline-flex rounded-full border px-1.5 py-0.5 text-[10px] ${statusTone(detail.last_status)}`}>
                    {statusLabel(detail.last_status)}
                  </div>
                </div>
                <div className="rounded-lg border border-border bg-card p-3 text-[12px]">
                  <div className="text-[10.5px] uppercase tracking-wide text-muted-foreground">
                    Каналы
                  </div>
                  <div className="mt-1 line-clamp-2 text-muted-foreground">
                    {(detail.channel_details || []).map((channel) => channel.name).join(', ') ||
                      detail.channels.join(', ')}
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-2 flex items-center gap-2 text-[12px] font-medium">
                  <Eye className="h-3.5 w-3.5 text-primary" />
                  Совпадения за 24 часа
                  {detailPreview && (
                    <Badge variant="secondary">{detailPreview.total}</Badge>
                  )}
                </div>
                {detailLoading ? (
                  <div className="flex items-center gap-2 px-1 py-4 text-[12px] text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Загружаем публикации…
                  </div>
                ) : !detailPreview || detailPreview.posts.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-border px-3 py-6 text-center text-[12px] text-muted-foreground">
                    За последние 24 часа совпадений нет.
                  </div>
                ) : (
                  <div className="max-h-[360px] space-y-2 overflow-y-auto pr-1">
                    {detailPreview.posts.map((post) => (
                      <PostCard key={post.id} post={post} />
                    ))}
                  </div>
                )}
              </div>

              <div>
                <div className="mb-2 flex items-center gap-2 text-[12px] font-medium">
                  <Clock3 className="h-3.5 w-3.5 text-primary" />
                  История выпусков
                </div>
                {!detail.runs || detail.runs.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-border px-3 py-5 text-center text-[12px] text-muted-foreground">
                    Выпусков пока нет. Первый появится после 09:00, 14:00 или 18:00.
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    {detail.runs.map((run) => (
                      <div
                        key={run.id}
                        className="flex flex-wrap items-center gap-2 rounded-lg border border-border/70 bg-background/40 px-3 py-2 text-[11.5px]"
                      >
                        <span className="tabular-nums text-muted-foreground">{run.created_at}</span>
                        <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                          {run.slot.startsWith('manual') ? 'вручную' : run.slot}
                        </span>
                        <span className={`rounded-full border px-1.5 py-0.5 text-[10px] ${statusTone(run.status)}`}>
                          {statusLabel(run.status)}
                        </span>
                        <span className="ml-auto tabular-nums text-muted-foreground">
                          {run.post_count} публ.
                        </span>
                        <span className="max-w-[260px] truncate text-muted-foreground" title={run.file_name}>
                          {run.file_name || run.error}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <DialogFooter>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={detail.last_status === 'running'}
                  onClick={() => void run(detail)}
                >
                  <Play className="h-3.5 w-3.5" />
                  Собрать сейчас
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setDetail(null)
                    openEdit(detail)
                  }}
                >
                  <Pencil className="h-3.5 w-3.5" />
                  Изменить
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
