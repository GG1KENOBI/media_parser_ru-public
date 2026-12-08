import { useEffect, useMemo, useState } from 'react'
import { ExternalLink, LayoutGrid, Loader2, Map as MapIcon, Search, Send, Users, X } from 'lucide-react'
import { toast } from 'sonner'
import {
  getTgChannel,
  getTgChannels,
  getTgFilters,
  getTgMap,
  getTgStats,
  type TgChannel,
  type TgFilters,
  type TgMapResponse,
  type TgPost,
  type TgStats,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import Stat from '@/components/common/Stat'
import TelegramMap from '@/components/telegram/TelegramMap'
import PostLabels from '@/components/telegram/PostLabels'
import { useTheme } from '@/lib/theme'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

function formatNumber(n: number) {
  if (!n) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}K`
  return String(n)
}

function formatDate(value: string) {
  const m = value.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/)
  return m ? `${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}` : value
}

const TYPE_LABELS: Record<string, string> = {
  federal: 'федеральный',
  regional: 'региональный',
  unknown: 'не определён',
}

function ActiveFilter({ label, onClear }: { label: string; onClear: () => void }) {
  return (
    <button
      onClick={onClear}
      className="flex items-center gap-1 rounded-md border border-primary/35 bg-primary/10 px-2 py-0.5 text-[11px] text-foreground transition-colors hover:bg-primary/15"
      title="Сбросить фильтр"
    >
      {label}
      <X className="h-3 w-3 text-muted-foreground" />
    </button>
  )
}

export default function Telegram() {
  const { theme } = useTheme()
  const [stats, setStats] = useState<TgStats | null>(null)
  const [filters, setFilters] = useState<TgFilters>({
    regions: [],
    subcategories: [],
    types: [],
    groups: [],
    topics: [],
  })
  const [items, setItems] = useState<TgChannel[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const perPage = 30

  const [q, setQ] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  const [region, setRegion] = useState('')
  const [category, setCategory] = useState('')
  const group = category.startsWith('g:') ? category.slice(2) : ''
  const topic = category.startsWith('t:') ? category.slice(2) : ''
  const [channelType, setChannelType] = useState('')
  const [minSubs, setMinSubs] = useState(0)
  const [sort, setSort] = useState('subscribers')
  const [loading, setLoading] = useState(false)

  const [detail, setDetail] = useState<(TgChannel & { posts: TgPost[]; posts_total: number }) | null>(null)
  const [view, setView] = useState<'list' | 'map'>('list')
  const [mapMode, setMapMode] = useState<'topics' | 'regions' | 'semantic'>('topics')
  const [mapData, setMapData] = useState<TgMapResponse | null>(null)
  const [mapLoading, setMapLoading] = useState(false)

  useEffect(() => {
    getTgStats().then(setStats).catch(() => {})
    getTgFilters().then(setFilters).catch(() => {})
  }, [])

  useEffect(() => {
    if (view !== 'map') return
    setMapLoading(true)
    getTgMap(mapMode)
      .then((res) => setMapData(res))
      .catch((e: Error) => toast.error(e.message))
      .finally(() => setMapLoading(false))
  }, [view, mapMode])

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQ(q.trim()), 300)
    return () => window.clearTimeout(t)
  }, [q])

  useEffect(() => {
    setLoading(true)
    getTgChannels({
      q: debouncedQ,
      region,
      group,
      topic,
      channel_type: channelType,
      min_subs: minSubs,
      sort,
      page,
      per_page: perPage,
    })
      .then((res) => {
        setItems(res.channels)
        setTotal(res.total)
      })
      .catch((e: Error) => toast.error(e.message))
      .finally(() => setLoading(false))
  }, [debouncedQ, region, group, topic, channelType, minSubs, sort, page])

  useEffect(() => {
    setPage(1)
  }, [debouncedQ, region, group, topic, channelType, minSubs, sort])

  async function openByUsername(username: string) {
    try {
      setDetail(await getTgChannel(username))
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  const highlight = useMemo(() => {
    const query = debouncedQ.toLowerCase()
    if (!query && !region && !group && !topic && !channelType && !minSubs) return null
    const set = new Set<string>()
    for (const n of mapData?.nodes ?? []) {
      if (query && !`${n.name} ${n.username}`.toLowerCase().includes(query)) continue
      if (region && n.region !== region) continue
      if (group && n.topic_group !== group) continue
      if (topic && n.topic !== topic) continue
      if (channelType && n.channel_type !== channelType) continue
      if (minSubs && n.subscribers < minSubs) continue
      set.add(n.username)
    }
    return set
  }, [mapData, debouncedQ, region, group, topic, channelType, minSubs])

  const pages = Math.max(1, Math.ceil(total / perPage))

  const regions = useMemo(() => filters.regions, [filters.regions])

  const categoryLabel = category.startsWith('g:')
    ? filters.groups.find((g) => g.id === group)?.label
    : filters.topics.find((t) => t.id === topic)?.label
  const topicGroup = topic ? filters.topics.find((t) => t.id === topic)?.group ?? '' : ''
  const focusKey = [region, group, topic].filter(Boolean).join('|')
  const activeCluster =
    mapMode === 'topics'
      ? group
        ? `group:${group}`
        : topicGroup
          ? `group:${topicGroup}`
          : ''
      : mapMode === 'regions'
        ? region
        : ''

  return (
    <>
      <PageHeader title="Telegram" description="Каталог публичных каналов: тематика, регион, аудитория">
        <Badge variant="secondary">каналов: {stats?.total ?? 0}</Badge>
        <Badge variant="secondary">постов: {stats?.posts ?? 0}</Badge>
        <Button size="sm" variant="outline" render={<a href="/telegram/" target="_blank" rel="noreferrer" />}>
          <ExternalLink className="h-3.5 w-3.5" />
          Публичный атлас 3463
        </Button>
      </PageHeader>

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Каналов" value={stats?.total ?? 0} />
        <Stat label="Суммарная аудитория" value={formatNumber(stats?.subscribers ?? 0)} />
        <Stat label="Постов" value={stats?.posts ?? 0} />
        <Stat
          label="Федеральные / региональные"
          value={`${stats?.by_type?.federal ?? 0} / ${stats?.by_type?.regional ?? 0}`}
        />
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            placeholder="Название, @username или описание…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="h-8 pl-8 text-[12px]"
          />
        </div>

        <select
          value={region}
          onChange={(e) => setRegion(e.target.value)}
          className="h-8 max-w-[200px] rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="">Все регионы</option>
          {regions.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>

        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className={`h-8 max-w-[230px] rounded-md border bg-transparent px-2 text-[12px] ${
            category ? 'border-primary/60 bg-primary/5' : 'border-input'
          }`}
        >
          <option value="">Все темы</option>
          <optgroup label="Группы">
            {filters.groups.map((g) => (
              <option key={`g:${g.id}`} value={`g:${g.id}`}>
                {g.label} ({g.count})
              </option>
            ))}
          </optgroup>
          <optgroup label="Темы">
            {filters.topics.map((t) => (
              <option key={`t:${t.id}`} value={`t:${t.id}`}>
                {t.label} ({t.count})
              </option>
            ))}
          </optgroup>
        </select>

        <select
          value={channelType}
          onChange={(e) => setChannelType(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="">Любой охват</option>
          <option value="federal">Федеральный</option>
          <option value="regional">Региональный</option>
          <option value="unknown">Не определён</option>
        </select>

        <select
          value={String(minSubs)}
          onChange={(e) => setMinSubs(Number(e.target.value))}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="0">Любая аудитория</option>
          <option value="1000">от 1 000</option>
          <option value="10000">от 10 000</option>
          <option value="100000">от 100 000</option>
          <option value="1000000">от 1 млн</option>
        </select>

        <select
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="subscribers">По аудитории</option>
          <option value="name">По названию</option>
          <option value="fresh">По обновлению</option>
        </select>

        {loading && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
      </div>

      {(category || region || channelType || minSubs > 0) && (
        <div className="mb-3 flex flex-wrap items-center gap-1.5">
          {category && (
            <ActiveFilter
              label={`${category.startsWith('g:') ? 'Группа' : 'Тема'}: ${categoryLabel ?? category}`}
              onClear={() => setCategory('')}
            />
          )}
          {region && <ActiveFilter label={`Регион: ${region}`} onClear={() => setRegion('')} />}
          {channelType && (
            <ActiveFilter
              label={`Охват: ${TYPE_LABELS[channelType] ?? channelType}`}
              onClear={() => setChannelType('')}
            />
          )}
          {minSubs > 0 && (
            <ActiveFilter
              label={`Аудитория: от ${formatNumber(minSubs)}`}
              onClear={() => setMinSubs(0)}
            />
          )}
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-md border border-border p-0.5">
          <button
            onClick={() => setView('list')}
            className={`flex items-center gap-1.5 rounded px-2 py-1 text-[11.5px] transition-colors ${
              view === 'list' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            Список
          </button>
          <button
            onClick={() => setView('map')}
            className={`flex items-center gap-1.5 rounded px-2 py-1 text-[11.5px] transition-colors ${
              view === 'map' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <MapIcon className="h-3.5 w-3.5" />
            Карта
          </button>
        </div>

        {view === 'map' && (
          <div className="inline-flex rounded-md border border-border p-0.5">
            <button
              onClick={() => setMapMode('topics')}
              className={`rounded px-2 py-1 text-[11.5px] transition-colors ${
                mapMode === 'topics' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              Темы
            </button>
            <button
              onClick={() => setMapMode('regions')}
              className={`rounded px-2 py-1 text-[11.5px] transition-colors ${
                mapMode === 'regions' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              Регионы
            </button>
            <button
              onClick={() => setMapMode('semantic')}
              className={`rounded px-2 py-1 text-[11.5px] transition-colors ${
                mapMode === 'semantic' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              ML-раскладка
            </button>
          </div>
        )}

        {view === 'map' && mapLoading && (
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
        )}
        {view === 'map' && !mapLoading && mapData && (
          <span className="text-[11.5px] text-muted-foreground">
            {mapData.nodes.length} каналов · колесо — зум, перетаскивание — панорама
          </span>
        )}
      </div>

      {view === 'list' ? (
        <>
          <div className="mb-2 text-[12px] text-muted-foreground">
            найдено: {total} · стр. {page} из {pages}
          </div>

      {items.length === 0 && !loading ? (
        <EmptyState icon={Send} title="Каналы не найдены" hint="Измените фильтры или запрос." />
      ) : (
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {items.map((ch) => (
            <button
              key={ch.id}
              onClick={() => openByUsername(ch.username)}
              className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3 text-left transition-colors hover:border-primary/40"
            >
              <div className="flex items-start gap-2">
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-secondary text-[12px] font-semibold">
                  {(ch.name || ch.username).slice(0, 1).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] font-medium">{ch.name || ch.username}</div>
                  <div className="truncate text-[11px] text-muted-foreground">@{ch.username}</div>
                </div>
                <div className="flex items-center gap-1 text-[11px] text-muted-foreground">
                  <Users className="h-3 w-3" />
                  {formatNumber(ch.subscribers)}
                </div>
              </div>

              <div className="flex flex-wrap gap-1">
                {ch.region && <Badge variant="secondary">{ch.region}</Badge>}
                {ch.topic_label && ch.topic_label !== 'Тема не уточнена' ? (
                  <Badge variant="secondary">{ch.topic_label}</Badge>
                ) : (
                  ch.topic_group_label && <Badge variant="secondary">{ch.topic_group_label}</Badge>
                )}
                {ch.channel_type && (
                  <Badge variant="outline">{TYPE_LABELS[ch.channel_type] ?? ch.channel_type}</Badge>
                )}
              </div>

              {ch.description && (
                <p className="line-clamp-2 text-[11.5px] leading-relaxed text-muted-foreground">
                  {ch.description}
                </p>
              )}
            </button>
          ))}
        </div>
      )}

      <div className="mt-3 flex items-center justify-end gap-2 text-[12px] text-muted-foreground">
        <Button
          variant="outline"
          size="sm"
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          disabled={page <= 1}
        >
          Назад
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setPage((p) => Math.min(pages, p + 1))}
          disabled={page >= pages}
        >
          Вперёд
        </Button>
      </div>
        </>
      ) : (
        <TelegramMap
          nodes={mapData?.nodes ?? []}
          groups={mapData?.groups ?? []}
          clusters={mapData?.clusters ?? []}
          clouds={mapData?.clouds ?? []}
          layoutWidth={mapData?.width}
          layoutHeight={mapData?.height}
          highlight={highlight}
          focusKey={focusKey}
          activeCluster={activeCluster}
          onSelect={openByUsername}
          onSelectCluster={(id) => {
            if (mapMode === 'topics' && id.startsWith('group:')) {
              setCategory(`g:${id.slice(6)}`)
              return
            }
            if (mapMode === 'regions' && filters.regions.includes(id)) {
              setRegion(id)
            }
          }}
          theme={theme}
          colorBy={mapMode === 'semantic' ? 'cluster' : 'group'}
        />
      )}

      {detail && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/55" onClick={() => setDetail(null)} />
          <aside className="relative flex h-full w-full max-w-[620px] flex-col border-l border-border bg-card shadow-2xl">
            <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
              <Send className="h-4 w-4 text-primary" />
              <span className="truncate text-[13px] font-medium">{detail.name || detail.username}</span>
              <span className="text-[11px] text-muted-foreground">@{detail.username}</span>
              <button
                onClick={() => setDetail(null)}
                className="ml-auto rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </header>

            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              <div className="flex flex-wrap gap-1.5">
                {detail.region && <Badge variant="secondary">{detail.region}</Badge>}
                {detail.topic_group_label && (
                  <Badge variant="secondary">{detail.topic_group_label}</Badge>
                )}
                {detail.topic_label && detail.topic_label !== detail.topic_group_label && (
                  <Badge variant="secondary">{detail.topic_label}</Badge>
                )}
                {detail.channel_type && (
                  <Badge variant="outline">{TYPE_LABELS[detail.channel_type] ?? detail.channel_type}</Badge>
                )}
                {detail.classification_version && (
                  <Badge variant="outline">{detail.classification_version}</Badge>
                )}
                <Badge>
                  <Users className="mr-1 h-3 w-3" />
                  {formatNumber(detail.subscribers)}
                </Badge>
              </div>
              {(detail.geography_country ||
                (detail.geography_regions && detail.geography_regions.length > 0)) && (
                <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] text-muted-foreground">
                  <span>География:</span>
                  {detail.geography_country && <span>{detail.geography_country}</span>}
                  {detail.geography_regions?.map((region) => (
                    <span key={region}>· {region}</span>
                  ))}
                  {detail.geography_scope && <span>· {detail.geography_scope}</span>}
                </div>
              )}

              <div className="mt-3 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" render={<a href={detail.url} target="_blank" rel="noreferrer" />}>
                  <ExternalLink className="h-3.5 w-3.5" />
                  Открыть в Telegram
                </Button>
                <span className="text-[11px] text-muted-foreground">
                  обновлён: {formatDate(detail.last_meta_at)}
                </span>
              </div>

              <div className="mt-4 whitespace-pre-wrap text-[12.5px] leading-relaxed text-foreground/90">
                {detail.description || 'Описание отсутствует.'}
              </div>

              <div className="mb-2 mt-5 flex items-center gap-2 text-[12px] font-medium">
                Публикации
                <Badge variant="secondary">{detail.posts_total}</Badge>
              </div>

              {detail.posts.length === 0 ? (
                <div className="text-[12px] text-muted-foreground">Постов в выгрузке нет.</div>
              ) : (
                <div className="space-y-2">
                  {detail.posts.map((p) => (
                    <a
                      key={p.id}
                      href={p.url}
                      target="_blank"
                      rel="noreferrer"
                      className={`block rounded-md border p-2.5 transition-colors hover:border-primary/40 ${
                        p.spam_label === 'spam'
                          ? 'border-destructive/40'
                          : p.spam_label === 'review'
                            ? 'border-amber-500/40'
                            : 'border-border/70'
                      }`}
                    >
                      <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                        <span>{formatDate(p.posted_at)}</span>
                        <span>· {formatNumber(p.views)} просмотров</span>
                        <PostLabels post={p} />
                      </div>
                      <p className="line-clamp-4 text-[12px] leading-relaxed text-foreground/90">
                        {p.text || p.title || '—'}
                      </p>
                    </a>
                  ))}
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
    </>
  )
}
