import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Ban,
  Check,
  ExternalLink,
  Loader2,
  MessageSquare,
  Play,
  RefreshCw,
  Search,
  Settings2,
  ShieldAlert,
  Users,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  getTgMonitor,
  getTgPostSettings,
  getTgPostStats,
  getTgPosts,
  moderateTgPost,
  syncTgChannel,
  syncTgPosts,
  updateTgChannel,
  type TgMonitorChannel,
  type TgPost,
  type TgPostSettings,
  type TgPostStats,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import PostLabels from '@/components/telegram/PostLabels'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

function fmtDate(value: string | null) {
  if (!value) return '—'
  const d = new Date(value)
  return isNaN(d.getTime())
    ? value
    : d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function fmtNumber(n: number) {
  if (!n) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}K`
  return String(n)
}

export default function TgPosts() {
  const [tab, setTab] = useState<'feed' | 'channels' | 'settings'>('feed')
  const [posts, setPosts] = useState<TgPost[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [channel, setChannel] = useState('')
  const [q, setQ] = useState('')
  const [spamFilter, setSpamFilter] = useState<'all' | 'clean' | 'review' | 'spam' | 'ai'>('all')
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [stats, setStats] = useState<TgPostStats | null>(null)
  const [settings, setSettings] = useState<TgPostSettings | null>(null)
  const [monitor, setMonitor] = useState<TgMonitorChannel[]>([])
  const [monitorTotal, setMonitorTotal] = useState(0)
  const [monitorPage, setMonitorPage] = useState(1)
  const [monitorQ, setMonitorQ] = useState('')
  const [busyChannel, setBusyChannel] = useState<number | null>(null)
  const [busyPost, setBusyPost] = useState<number | null>(null)
  const feedRequestId = useRef(0)
  const perPage = 30

  const loadFeed = useCallback(async (p: number, append = false) => {
    const requestId = ++feedRequestId.current
    setLoading(true)
    try {
      const data = await getTgPosts({
        channel: channel.trim(),
        q: q.trim(),
        spam: spamFilter === 'all' || spamFilter === 'ai' ? undefined : spamFilter,
        ai: spamFilter === 'ai' ? 'ai' : undefined,
        page: p,
        per_page: perPage,
      })
      if (requestId !== feedRequestId.current) return
      setPosts((prev) => (append ? [...prev, ...data.posts] : data.posts))
      setTotal(data.total)
      setPage(p)
    } catch (e) {
      if (requestId === feedRequestId.current) toast.error((e as Error).message)
    } finally {
      if (requestId === feedRequestId.current) setLoading(false)
    }
  }, [channel, q, spamFilter])

  const loadAux = useCallback(async () => {
    try {
      const [s, st] = await Promise.all([getTgPostStats(), getTgPostSettings()])
      setStats(s)
      setSettings(st)
    } catch {
      /* не критично для ленты */
    }
  }, [])

  const loadMonitor = useCallback(async (p = monitorPage) => {
    try {
      const data = await getTgMonitor({ q: monitorQ.trim(), page: p, per_page: 50 })
      setMonitor(data.channels)
      setMonitorTotal(data.total)
      setMonitorPage(p)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }, [monitorPage, monitorQ])

  useEffect(() => {
    const t = setTimeout(() => loadFeed(1), 300)
    return () => clearTimeout(t)
  }, [loadFeed])

  useEffect(() => {
    loadAux()
  }, [loadAux])

  useEffect(() => {
    if (tab === 'channels') loadMonitor(1)
  }, [tab, monitorQ])

  async function sync() {
    setSyncing(true)
    try {
      await syncTgPosts()
      toast.info('Сбор постов запущен в фоне')
      setTimeout(() => {
        loadFeed(1)
        loadAux()
        if (tab === 'channels') loadMonitor()
      }, 2500)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setSyncing(false)
    }
  }

  async function toggleMonitor(c: TgMonitorChannel) {
    try {
      const updated = await updateTgChannel(c.id, { tg_monitor: !c.tg_monitor })
      setMonitor((prev) => prev.map((x) => (x.id === c.id ? { ...x, ...updated } : x)))
      loadAux()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function saveInterval(c: TgMonitorChannel, value: number) {
    try {
      const updated = await updateTgChannel(c.id, { tg_interval_min: value })
      setMonitor((prev) => prev.map((x) => (x.id === c.id ? { ...x, ...updated } : x)))
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function syncOne(c: TgMonitorChannel) {
    setBusyChannel(c.id)
    try {
      const res = await syncTgChannel(c.id)
      toast.success(`@${c.username}: +${res.added} / обновлено ${res.updated}`)
      loadMonitor()
      loadAux()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusyChannel(null)
    }
  }

  async function moderatePost(post: TgPost, label: 'spam' | 'review' | 'clean') {
    setBusyPost(post.id)
    try {
      const updated = await moderateTgPost(post.id, label)
      const stillMatches = spamFilter === 'all'
        || (spamFilter === 'ai' ? updated.ai_label === 'ai' : updated.spam_label === spamFilter)
      setPosts((prev) => (
        stillMatches
          ? prev.map((item) => (item.id === post.id ? updated : item))
          : prev.filter((item) => item.id !== post.id)
      ))
      if (!stillMatches) setTotal((value) => Math.max(0, value - 1))
      toast.success(
        label === 'spam'
          ? 'Пост помечен как спам'
          : label === 'clean'
            ? 'Пост помечен как чистый'
            : 'Пост отправлен на проверку',
      )
      loadAux()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusyPost(null)
    }
  }

  const pages = useMemo(() => Math.max(1, Math.ceil(total / perPage)), [total])

  return (
    <>
      <PageHeader title="Посты Telegram" description="Мониторинг каналов, лента публикаций, расписание сбора">
        <Badge variant="secondary">всего: {stats?.total ?? total}</Badge>
        <Badge variant="secondary">сегодня: {stats?.today ?? 0}</Badge>
        <Badge variant="secondary">на мониторинге: {stats?.monitored ?? 0}</Badge>
        {!!stats?.spam && <Badge variant="destructive">спам: {stats.spam}</Badge>}
        {!!stats?.review && (
          <Badge
            variant="outline"
            className="border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-300"
          >
            на проверке: {stats.review}
          </Badge>
        )}
        {!!stats?.errors && <Badge variant="destructive">ошибок: {stats.errors}</Badge>}
        {!!stats?.review && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setTab('feed')
              setSpamFilter('review')
            }}
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            Модерация · {stats.review}
          </Button>
        )}
        <Button size="sm" onClick={sync} disabled={syncing}>
          {syncing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          Собрать посты
        </Button>
      </PageHeader>

      <div className="mb-3 flex items-center gap-1 rounded-md border border-border p-0.5 text-[11.5px]">
        {[
          ['feed', 'Лента', MessageSquare],
          ['channels', 'Каналы', Users],
          ['settings', 'Настройки', Settings2],
        ].map(([key, label, Icon]) => (
          <button
            key={key as string}
            onClick={() => setTab(key as 'feed' | 'channels' | 'settings')}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 transition-colors ${
              tab === key ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            {label as string}
          </button>
        ))}
        {stats?.last_sync && (
          <span className="ml-auto text-[11px] text-muted-foreground">
            последняя синхронизация: {fmtDate(stats.last_sync)}
          </span>
        )}
      </div>

      {tab === 'feed' && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
              <Input placeholder="Поиск по тексту…" value={q} onChange={(e) => setQ(e.target.value)} className="h-8 pl-8 pr-8 text-[12px]" />
              {loading && (
                <Loader2 className="absolute right-2 top-2 h-3.5 w-3.5 animate-spin text-muted-foreground" />
              )}
            </div>
            <Input placeholder="@канал" value={channel} onChange={(e) => setChannel(e.target.value)} className="h-8 w-[160px] text-[12px]" />
          </div>

          <div className="mb-3 flex flex-wrap items-center gap-1 text-[11.5px]">
            {([
              ['all', 'Все', stats?.total],
              ['clean', 'Чистые', stats?.clean],
              ['review', 'На проверке', stats?.review],
              ['spam', 'Спам', stats?.spam],
              ['ai', 'AI', stats?.ai],
            ] as const).map(([key, label, count]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSpamFilter(key)}
                className={`rounded-md border px-2.5 py-1 transition-colors ${
                  spamFilter === key
                    ? 'border-primary/40 bg-primary/10 text-foreground'
                    : 'border-border text-muted-foreground hover:bg-accent hover:text-foreground'
                }`}
              >
                {label}
                {typeof count === 'number' ? ` · ${count}` : ''}
              </button>
            ))}
          </div>

          {spamFilter === 'review' && (
            <div className="mb-3 rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-[11.5px] text-amber-700 dark:text-amber-300">
              Проверьте посты: подтвердите спам или отметьте «Не спам».
            </div>
          )}

          {loading && posts.length === 0 ? (
            <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Загрузка…</div>
          ) : posts.length === 0 ? (
            <EmptyState icon={MessageSquare} title="Постов нет" hint="Нажмите «Собрать посты» или измените фильтры." />
          ) : (
            <div className="space-y-2">
              {posts.map((p) => (
                <div
                  key={p.id}
                  className={`rounded-lg border bg-card transition-colors hover:border-primary/40 ${
                    p.spam_label === 'spam'
                      ? 'border-destructive/40'
                      : p.spam_label === 'review'
                        ? 'border-amber-500/40'
                        : 'border-border'
                  }`}
                >
                  <a href={p.url} target="_blank" rel="noreferrer" className="block p-3">
                    <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                      <span className="font-medium text-foreground">@{p.channel_username}</span>
                      <span>{fmtDate(p.posted_at)}</span>
                      <PostLabels post={p} />
                      <span className="ml-auto flex items-center gap-1"><ExternalLink className="h-3 w-3" />{fmtNumber(p.views || 0)}</span>
                    </div>
                    <div className="line-clamp-3 whitespace-pre-wrap text-[12.5px] leading-relaxed text-foreground/90">
                      {p.text || p.title || '—'}
                    </div>
                  </a>
                  {(p.spam_label === 'review' || p.spam_label === 'spam') && (
                    <div className="flex flex-wrap items-center gap-1.5 border-t border-border/60 px-3 py-2">
                      {p.spam_label !== 'spam' && (
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-7 gap-1 border-destructive/30 text-[11px] text-destructive hover:bg-destructive/10"
                          disabled={busyPost === p.id}
                          onClick={() => void moderatePost(p, 'spam')}
                        >
                          {busyPost === p.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Ban className="h-3 w-3" />}
                          Спам
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 gap-1 text-[11px]"
                        disabled={busyPost === p.id}
                        onClick={() => void moderatePost(p, 'clean')}
                      >
                        {busyPost === p.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}
                        Не спам
                      </Button>
                      {p.spam_label === 'spam' && (
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-7 gap-1 text-[11px]"
                          disabled={busyPost === p.id}
                          onClick={() => void moderatePost(p, 'review')}
                        >
                          На проверку
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {posts.length < total && (
            <div className="mt-3 flex justify-center">
              <Button variant="outline" size="sm" disabled={loading} onClick={() => loadFeed(page + 1, true)}>
                {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null} Ещё
              </Button>
            </div>
          )}
          <div className="mt-2 text-[11px] text-muted-foreground">найдено: {total} · стр. {page} из {pages}</div>
        </>
      )}

      {tab === 'channels' && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="relative min-w-[220px] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
              <Input placeholder="Канал или название…" value={monitorQ} onChange={(e) => setMonitorQ(e.target.value)} className="h-8 pl-8 text-[12px]" />
            </div>
            <Badge variant="secondary">каналов: {monitorTotal}</Badge>
            <Button size="sm" variant="outline" onClick={() => loadMonitor()}>
              <RefreshCw className="h-3.5 w-3.5" /> Обновить
            </Button>
          </div>

          <div className="overflow-hidden rounded-lg border border-border">
            <div className="grid grid-cols-[1fr_110px_80px_90px_80px_100px_110px_40px] gap-2 border-b border-border bg-muted/40 px-3 py-2 text-[11px] font-medium text-muted-foreground">
              <span>Канал</span><span>Тема</span><span>Аудитория</span><span>Постов</span><span>Монитор</span><span>Интервал</span><span>Синхр.</span><span></span>
            </div>
            {monitor.map((c) => (
              <div key={c.id} className="grid grid-cols-[1fr_110px_80px_90px_80px_100px_110px_40px] items-center gap-2 border-b border-border/60 px-3 py-2 text-[12px] last:border-0">
                <div className="min-w-0">
                  <div className="truncate font-medium">@{c.username}</div>
                  <div className="truncate text-[10.5px] text-muted-foreground" title={c.tg_last_error || c.name}>
                    {c.tg_last_error ? <span className="text-destructive">{c.tg_last_error}</span> : c.name}
                  </div>
                </div>
                <span className="truncate text-muted-foreground" title={c.topic_label}>{c.topic_label || '—'}</span>
                <span className="tabular-nums text-muted-foreground">{fmtNumber(c.subscribers)}</span>
                <span className="tabular-nums">{c.post_count}</span>
                <button
                  onClick={() => toggleMonitor(c)}
                  title={c.tg_monitor ? 'Снять с мониторинга' : 'Поставить на мониторинг'}
                  className={`h-4 w-7 rounded-full transition-colors ${c.tg_monitor ? 'bg-primary' : 'bg-muted'}`}
                >
                  <span className={`block h-3 w-3 rounded-full bg-white transition-transform ${c.tg_monitor ? 'translate-x-3.5' : 'translate-x-0.5'}`} />
                </button>
                <input
                  type="number"
                  defaultValue={c.tg_interval_min}
                  min={5}
                  onBlur={(e) => {
                    const value = Math.max(5, Number(e.target.value) || 30)
                    if (value !== c.tg_interval_min) saveInterval(c, value)
                  }}
                  className="h-7 w-[72px] rounded-md border border-input bg-transparent px-1.5 text-[11px]"
                  title="Интервал, минут"
                />
                <span className="text-muted-foreground">{fmtDate(c.tg_last_sync_at)}</span>
                <button
                  onClick={() => syncOne(c)}
                  disabled={busyChannel === c.id}
                  title="Собрать сейчас"
                  className="text-muted-foreground hover:text-foreground disabled:opacity-40"
                >
                  {busyChannel === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                </button>
              </div>
            ))}
          </div>

          <div className="mt-3 flex items-center justify-end gap-2 text-[12px] text-muted-foreground">
            <Button variant="outline" size="sm" disabled={monitorPage <= 1} onClick={() => loadMonitor(monitorPage - 1)}>Назад</Button>
            <span>стр. {monitorPage} из {Math.max(1, Math.ceil(monitorTotal / 50))}</span>
            <Button variant="outline" size="sm" disabled={monitorPage >= Math.ceil(monitorTotal / 50)} onClick={() => loadMonitor(monitorPage + 1)}>Вперёд</Button>
          </div>
        </>
      )}

      {tab === 'settings' && (
        <div className="grid gap-3 md:grid-cols-2">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 text-[12px] font-medium">Транспорт</div>
            <div className="text-[12px] text-muted-foreground">
              Сейчас: <span className="text-foreground">{settings?.transport || '—'}</span>
            </div>
            <div className="mt-3 text-[11.5px] text-muted-foreground">
              RSSHub-зеркала забирают t.me на своей стороне, поэтому работают при блокировке Telegram.
            </div>
            <ul className="mt-2 space-y-1 text-[11.5px] text-muted-foreground">
              {(settings?.mirrors || []).map((m) => <li key={m} className="truncate">• {m}</li>)}
              {settings?.relay_url && <li>• relay: {settings.relay_url}</li>}
            </ul>
          </div>
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="mb-2 text-[12px] font-medium">Сбор</div>
            <div className="space-y-1 text-[12px] text-muted-foreground">
              <div>Каналов за запуск: <span className="text-foreground">{settings?.batch ?? '—'}</span></div>
              <div>Интервал планировщика: <span className="text-foreground">{settings?.interval_min ?? '—'} мин</span></div>
              <div>Синхронизировано каналов: <span className="text-foreground">{stats?.synced ?? 0}</span></div>
              <div>Ошибок: <span className={stats?.errors ? 'text-destructive' : 'text-foreground'}>{stats?.errors ?? 0}</span></div>
            </div>
            <div className="mt-3 text-[11.5px] text-muted-foreground">
              Транспорт и лимиты задаются в <code>.env</code> (TG_TRANSPORT, TG_RSSHUB_URLS, TG_POSTS_BATCH, TG_POSTS_INTERVAL_MIN).
            </div>
          </div>
        </div>
      )}
    </>
  )
}
