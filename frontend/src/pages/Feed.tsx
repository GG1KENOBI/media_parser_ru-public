import { useEffect, useMemo, useState } from 'react'
import { ChevronDown, Loader2, Plus, RefreshCw, Search, SlidersHorizontal } from 'lucide-react'
import { toast } from 'sonner'
import { getNews, getSources, getFilters, createFilter, deleteFilter, type NewsItem } from '@/lib/api'
import { addToSummary, useSummary } from '@/lib/summary'
import { cn } from '@/lib/utils'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import NewsRow from '@/components/common/NewsRow'
import NewsDetail from '@/components/common/NewsDetail'
import EmptyState from '@/components/common/EmptyState'
import PageHeader from '@/components/common/PageHeader'

function pad(n: number) {
  return String(n).padStart(2, '0')
}
function toLocalInput(d: Date) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
function toApiDate(value: string) {
  return `${value.replace('T', ' ')}:00`
}
function startOfToday() {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  return toLocalInput(d)
}

export default function Feed() {
  const summary = useSummary()
  const [sources, setSources] = useState<Record<string, string>>({})
  const [sourceFilter, setSourceFilter] = useState<Set<number>>(new Set())
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [start, setStart] = useState(startOfToday)
  const [end, setEnd] = useState(() => toLocalInput(new Date()))
  const [news, setNews] = useState<NewsItem[]>([])
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [detail, setDetail] = useState<NewsItem | null>(null)
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(false)
  const [filters, setFilters] = useState<Record<string, number[]>>({})
  const [filterName, setFilterName] = useState('')

  useEffect(() => {
    getSources()
      .then(setSources)
      .catch((e: Error) => toast.error(e.message))
    getFilters()
      .then((res) => setFilters(res.filters))
      .catch(() => {})
  }, [])

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return news
    return news.filter((n) =>
      (n.caption || '').toLowerCase().includes(q) ||
      (n.text || '').toLowerCase().includes(q),
    )
  }, [news, search])

  async function load() {
    setLoading(true)
    try {
      const items = await getNews({
        start: toApiDate(start),
        end: toApiDate(end),
        sources: [...sourceFilter],
      })
      setNews(items)
      setSelected(new Set())
      toast.success(`Загружено новостей: ${items.length}`)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  function toggle(idx: number) {
    setSelected((prev) => {
      const next = new Set(prev)
      next.has(idx) ? next.delete(idx) : next.add(idx)
      return next
    })
  }

  function addSelected() {
    const items = [...selected].map((i) => visible[i]).filter(Boolean)
    addToSummary(items)
    setSelected(new Set())
    toast.success(`Добавлено в сводку: ${items.length}`)
  }

  async function saveFilter() {
    const name = window.prompt('Название фильтра')
    if (!name) return
    try {
      await createFilter(name, [...sourceFilter])
      const res = await getFilters()
      setFilters(res.filters)
      setFilterName(name)
      toast.success('Фильтр сохранён')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function removeFilter() {
    if (!filterName) return
    try {
      await deleteFilter(filterName)
      const res = await getFilters()
      setFilters(res.filters)
      setFilterName('')
      toast.success('Фильтр удалён')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader
        title="Лента новостей"
        description="Сбор новостей из источников за период"
      >
        <Badge variant="secondary">в сводке: {summary.length}</Badge>
        <Button size="sm" onClick={addSelected} disabled={selected.size === 0}>
          <Plus className="h-3.5 w-3.5" />
          В сводку ({selected.size})
        </Button>
      </PageHeader>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          type="datetime-local"
          value={start}
          onChange={(e) => setStart(e.target.value)}
          className="h-8 w-[190px] text-[12px]"
        />
        <span className="text-[12px] text-muted-foreground">—</span>
        <Input
          type="datetime-local"
          value={end}
          onChange={(e) => setEnd(e.target.value)}
          className="h-8 w-[190px] text-[12px]"
        />

        <div className="relative">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setSourcesOpen((v) => !v)}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Источники
            {sourceFilter.size > 0 && (
              <Badge variant="secondary" className="ml-1 h-4 px-1.5 text-[10px]">
                {sourceFilter.size}
              </Badge>
            )}
            <ChevronDown className="h-3.5 w-3.5 opacity-60" />
          </Button>

          {sourcesOpen && (
            <div className="absolute left-0 top-9 z-20 w-72 rounded-lg border border-border bg-popover p-2 shadow-xl">
              <div className="mb-1 flex items-center justify-between px-1">
                <span className="text-[11px] text-muted-foreground">
                  {Object.keys(sources).length} источников
                </span>
                <button
                  className="text-[11px] text-muted-foreground hover:text-foreground"
                  onClick={() => setSourceFilter(new Set())}
                >
                  сбросить
                </button>
              </div>
              <div className="mb-2 flex items-center gap-1 px-1">
                <select
                  value={filterName}
                  onChange={(e) => {
                    const name = e.target.value
                    setFilterName(name)
                    setSourceFilter(new Set(name ? filters[name] ?? [] : []))
                  }}
                  className="h-7 min-w-0 flex-1 rounded border border-input bg-transparent px-1.5 text-[11px]"
                >
                  <option value="">Сохранённые фильтры</option>
                  {Object.keys(filters).map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
                <button
                  onClick={saveFilter}
                  title="Сохранить текущий набор"
                  className="rounded border border-border px-1.5 py-1 text-[11px] hover:bg-accent"
                >
                  +
                </button>
                <button
                  onClick={removeFilter}
                  disabled={!filterName}
                  title="Удалить фильтр"
                  className="rounded border border-border px-1.5 py-1 text-[11px] hover:bg-accent disabled:opacity-40"
                >
                  ×
                </button>
              </div>
              <div className="max-h-64 overflow-y-auto">
                {Object.entries(sources).map(([id, name]) => {
                  const num = Number(id)
                  return (
                    <label
                      key={id}
                      className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-[12px] hover:bg-accent"
                    >
                      <input
                        type="checkbox"
                        className="accent-primary"
                        checked={sourceFilter.has(num)}
                        onChange={() =>
                          setSourceFilter((prev) => {
                            const next = new Set(prev)
                            next.has(num) ? next.delete(num) : next.add(num)
                            return next
                          })
                        }
                      />
                      <span className="truncate">{name}</span>
                    </label>
                  )
                })}
              </div>
            </div>
          )}
        </div>

        <Button size="sm" onClick={load} disabled={loading}>
          {loading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          Загрузить
        </Button>

      </div>

      <div className="mb-2 flex flex-wrap items-center gap-3 text-[12px] text-muted-foreground">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            placeholder="Поиск…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 pl-8 text-[12px]"
          />
        </div>
        <span>найдено: {visible.length}</span>
        <span>выбрано: {selected.size}</span>
        <button
          className="hover:text-foreground"
          onClick={() =>
            setSelected(
              selected.size === visible.length
                ? new Set()
                : new Set(visible.map((_, i) => i)),
            )
          }
        >
          {selected.size === visible.length && visible.length > 0
            ? 'снять выделение'
            : 'выбрать все'}
        </button>
      </div>

      <div
        className={cn(
          'overflow-hidden rounded-lg border border-border bg-card',
          loading && 'opacity-60',
        )}
      >
        {visible.length === 0 && !loading ? (
          <EmptyState
            title="Новостей нет"
            hint="Выберите период и источники, затем нажмите «Загрузить»."
          />
        ) : (
          visible.map((item, idx) => (
            <NewsRow
              key={`${item.caption}-${item.pub_date}-${idx}`}
              item={item}
              checked={selected.has(idx)}
              onToggle={() => toggle(idx)}
              onOpen={() => setDetail(item)}
            />
          ))
        )}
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
                setDetail(null)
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
