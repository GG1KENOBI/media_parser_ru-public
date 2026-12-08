import { useEffect, useMemo, useRef, useState } from 'react'
import { Minus, Plus, RotateCcw } from 'lucide-react'

export interface MapNode {
  username: string
  name: string
  subscribers: number
  subcategory?: string
  topic?: string
  topic_label?: string
  topic_group?: string
  topic_group_label?: string
  cluster?: number | string
  region: string
  channel_type: string
  x: number
  y: number
  radius?: number
  neighbourhood?: string
  color?: string
}

export interface MapGroup {
  name: string
  label?: string
  kind?: string
  count: number
  x: number
  y: number
}

export interface MapCluster {
  id: string
  label: string
  color: string
  count: number
  cx: number
  cy: number
  labelY: number
  x?: number
  y?: number
  width?: number
  height?: number
}

export interface MapCloud {
  id: string
  cluster: string
  label: string
  color: string
  count: number
  x: number
  y: number
  radius: number
  labelY: number
  outline: Array<{ x: number; y: number }>
}

// Палитра TG Atlas 11v2 — совпадает со снимком и scripts/build_tg_map.py.
const GROUP_COLORS: Record<string, string> = {
  v11_news_society: '#8aafa3',
  v11_politics_world: '#df9cba',
  v11_economy: '#b2b77c',
  v11_finance: '#d2b17d',
  v11_crypto: '#ae91d4',
  v11_business_work: '#d79d78',
  v11_technology: '#79aeca',
  v11_industry_transport: '#b5a58a',
  v11_science_education: '#8dbab3',
  v11_culture: '#b399c8',
  v11_games_entertainment: '#d5a5be',
  v11_sport: '#98b974',
  v11_health: '#bc9da9',
  v11_travel: '#80b5ba',
  v11_home_hobbies: '#9fb27e',
  v11_beauty_style: '#c29eb5',
  v11_family_life: '#c9ab91',
  v11_law_support: '#96a9c8',
  other_group: '#83968c',
  // Старые id оставлены для совместимости с сохранёнными раскладками.
  society: '#8aafa3',
  politics_group: '#df9cba',
  military_group: '#b89c7d',
  enterprise: '#d79d78',
  technology: '#79aeca',
  knowledge_group: '#8dbab3',
  health_group: '#bc9da9',
  culture_group: '#b399c8',
  leisure: '#d5a5be',
  sport_group: '#98b974',
  living: '#c9ab91',
  travel_group: '#80b5ba',
  property: '#b2b77c',
  transport: '#b5a58a',
  industry_group: '#b5a58a',
  law_group: '#96a9c8',
}

const CLUSTER_COLORS = [
  '#5E6AD2', '#22c55e', '#f59e0b', '#ef4444', '#06b6d4', '#a855f7',
  '#e879f9', '#84cc16', '#f97316', '#14b8a6', '#eab308', '#8b5cf6',
  '#ec4899', '#0ea5e9', '#64748b', '#fb923c', '#4ade80', '#c084fc',
]

function colorFor(group: string | undefined) {
  return GROUP_COLORS[group || ''] ?? '#8b8f98'
}

function clusterColor(index: number | string | undefined) {
  if (typeof index === 'number') return CLUSTER_COLORS[index % CLUSTER_COLORS.length]
  const parsed = Number(String(index ?? '').replace(/^cl:/, ''))
  if (Number.isFinite(parsed)) return CLUSTER_COLORS[parsed % CLUSTER_COLORS.length]
  return '#8b8f98'
}

function nodeRadius(subscribers: number) {
  return Math.max(2.2, Math.min(15, 2.2 + Math.sqrt(subscribers || 0) / 320))
}

function formatCount(n: number) {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}K`
  return String(n)
}

function hexA(color: string, alpha: number) {
  const raw = String(color || '').replace('#', '')
  const hex = raw.length === 3 ? raw.split('').map((c) => c + c).join('') : raw
  const r = parseInt(hex.slice(0, 2), 16)
  const g = parseInt(hex.slice(2, 4), 16)
  const b = parseInt(hex.slice(4, 6), 16)
  if ([r, g, b].some((v) => Number.isNaN(v))) return `rgba(139,143,152,${alpha})`
  return `rgba(${r},${g},${b},${alpha})`
}

type LabelBox = { x: number; y: number; w: number; h: number }

export default function TelegramMap({
  nodes,
  groups = [],
  clusters = [],
  clouds = [],
  layoutWidth,
  layoutHeight,
  highlight,
  focusKey = '',
  activeCluster = '',
  onSelect,
  onSelectCluster,
  theme,
  colorBy = 'group',
}: {
  nodes: MapNode[]
  groups?: MapGroup[]
  clusters?: MapCluster[]
  clouds?: MapCloud[]
  layoutWidth?: number
  layoutHeight?: number
  highlight?: Set<string> | null
  focusKey?: string
  activeCluster?: string
  onSelect: (username: string) => void
  onSelectCluster?: (id: string) => void
  theme: 'dark' | 'light'
  colorBy?: 'group' | 'cluster'
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [view, setView] = useState({ k: 1, x: 0, y: 0 })
  const [fitNonce, setFitNonce] = useState(0)
  const viewRef = useRef(view)
  viewRef.current = view
  const [hover, setHover] = useState<{ node: MapNode; sx: number; sy: number } | null>(null)
  const dragRef = useRef<{ sx: number; sy: number; vx: number; vy: number; moved: number } | null>(null)
  const fittedRef = useRef(false)
  const focusRef = useRef('')

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    fittedRef.current = false
  }, [nodes, layoutWidth, layoutHeight])

  const fitAll = () => {
    if (!size.w || !size.h || nodes.length === 0) return
    const xs = nodes.map((n) => n.x)
    const ys = nodes.map((n) => n.y)
    const minX = layoutWidth ? 0 : Math.min(...xs)
    const maxX = layoutWidth ? layoutWidth : Math.max(...xs)
    const minY = layoutHeight ? 0 : Math.min(...ys)
    const maxY = layoutHeight ? layoutHeight : Math.max(...ys)
    const k = Math.min(
      Math.max(100, size.w - 80) / Math.max(1, maxX - minX),
      Math.max(100, size.h - 90) / Math.max(1, maxY - minY),
    )
    setView({
      k,
      x: size.w / 2 - ((minX + maxX) / 2) * k,
      y: size.h / 2 - ((minY + maxY) / 2) * k,
    })
  }

  useEffect(() => {
    if (!size.w || !size.h || nodes.length === 0 || fittedRef.current) return
    fitAll()
    fittedRef.current = true
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size, nodes, layoutWidth, layoutHeight, fitNonce])

  // При выборе группы/темы/региона приближаемся к подходящим каналам.
  useEffect(() => {
    if (!size.w || !size.h) return
    if (!focusKey) {
      if (focusRef.current) {
        focusRef.current = ''
        fittedRef.current = false
        setFitNonce((n) => n + 1)
      }
      return
    }
    if (focusRef.current === focusKey) return
    focusRef.current = focusKey
    if (!highlight || highlight.size === 0) return

    const selected = nodes.filter((n) => highlight.has(n.username))
    if (!selected.length) return
    const minX = Math.min(...selected.map((n) => n.x)) - 55
    const maxX = Math.max(...selected.map((n) => n.x)) + 55
    const minY = Math.min(...selected.map((n) => n.y)) - 60
    const maxY = Math.max(...selected.map((n) => n.y)) + 55
    const k = Math.min(
      Math.max(120, size.w - 110) / Math.max(1, maxX - minX),
      Math.max(120, size.h - 120) / Math.max(1, maxY - minY),
      3.2,
    )
    setView({
      k,
      x: size.w / 2 - ((minX + maxX) / 2) * k,
      y: size.h / 2 - ((minY + maxY) / 2) * k,
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusKey, size.w, size.h, nodes, highlight])

  const legendItems = useMemo(() => {
    if (clusters.length > 0) {
      return clusters.map((cluster) => ({
        key: cluster.id,
        label: cluster.label,
        color: cluster.color,
        count: cluster.count,
      }))
    }
    if (colorBy === 'cluster') {
      return groups.map((g) => ({
        key: g.name,
        label: g.label ?? g.name,
        color: clusterColor(g.name),
        count: g.count,
      }))
    }
    return groups.map((g) => ({
      key: g.name,
      label: g.label ?? g.name,
      color: g.kind === 'region' ? '#64748b' : colorFor(g.name.replace(/^grp:/, '')),
      count: g.count,
    }))
  }, [clusters, groups, colorBy])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !size.w || !size.h) return
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.round(size.w * dpr)
    canvas.height = Math.round(size.h * dpr)
    canvas.style.width = `${size.w}px`
    canvas.style.height = `${size.h}px`

    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)

    const { k, x, y } = view
    const sx = (wx: number) => x + wx * k
    const sy = (wy: number) => y + wy * k

    const activeClouds = new Set<string>()
    for (const n of nodes) {
      if (!(highlight instanceof Set) || highlight.has(n.username)) {
        if (n.neighbourhood) activeClouds.add(n.neighbourhood)
      }
    }

    // Ореолы и контуры «облаков» — как в оригинальной карте.
    for (const cloud of clouds) {
      if (!activeClouds.has(cloud.id)) continue
      const cx = sx(cloud.x)
      const cy = sy(cloud.y)
      const r = cloud.radius * k
      if (r < 2) continue
      if (cx + r < -20 || cx - r > size.w + 20 || cy + r < -20 || cy - r > size.h + 20) continue

      const halo = ctx.createRadialGradient(cx, cy, 0, cx, cy, r)
      halo.addColorStop(0, hexA(cloud.color, 0.1))
      halo.addColorStop(1, hexA(cloud.color, 0))
      ctx.fillStyle = halo
      ctx.fillRect(cx - r, cy - r, r * 2, r * 2)

      if (cloud.outline.length > 4) {
        for (const scale of [1.07, 1.2]) {
          const points = cloud.outline.map((p) => ({
            x: sx(cloud.x + (p.x - cloud.x) * scale),
            y: sy(cloud.y + (p.y - cloud.y) * scale),
          }))
          ctx.beginPath()
          const last = points[points.length - 1]
          const first = points[0]
          ctx.moveTo((last.x + first.x) / 2, (last.y + first.y) / 2)
          for (let i = 0; i < points.length; i++) {
            const p = points[i]
            const next = points[(i + 1) % points.length]
            ctx.quadraticCurveTo(p.x, p.y, (p.x + next.x) / 2, (p.y + next.y) / 2)
          }
          ctx.closePath()
          ctx.lineWidth = 0.7
          ctx.strokeStyle = hexA(cloud.color, scale < 1.1 ? 0.18 : 0.08)
          ctx.stroke()
        }
      }
    }

    const placedLabels: LabelBox[] = []
    const drawLabel = (
      text: string,
      wx: number,
      wy: number,
      color: string,
      fontSize: number,
      weight = 500,
      active = false,
    ) => {
      const px = sx(wx)
      const py = sy(wy)
      if (px < 35 || px > size.w - 35 || py < 55 || py > size.h - 45) return
      ctx.font = `${weight} ${fontSize}px Inter, system-ui, sans-serif`
      const w = ctx.measureText(text).width
      const h = fontSize * 1.5
      const box = { x: px - w / 2 - 7, y: py - h / 2, w: w + 14, h }
      const overlaps = placedLabels.some(
        (p) => !(box.x + box.w < p.x || box.x > p.x + p.w || box.y + box.h < p.y || box.y > p.y + p.h),
      )
      if (overlaps) return
      placedLabels.push(box)

      if (active) {
        ctx.fillStyle = theme === 'dark' ? 'rgba(255,255,255,0.09)' : 'rgba(15,23,42,0.07)'
        ctx.beginPath()
        if (typeof (ctx as unknown as { roundRect?: unknown }).roundRect === 'function') {
          ;(ctx as unknown as {
            roundRect: (x: number, y: number, w: number, h: number, r: number) => void
          }).roundRect(box.x - 2, box.y - 1, box.w + 4, box.h + 2, 7)
          ctx.fill()
        } else {
          ctx.fillRect(box.x - 2, box.y - 1, box.w + 4, box.h + 2)
        }
      }

      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.lineWidth = 4
      ctx.strokeStyle = theme === 'dark' ? 'rgba(8,10,14,0.88)' : 'rgba(255,255,255,0.92)'
      ctx.strokeText(text, px, py)
      ctx.fillStyle = color
      ctx.fillText(text, px, py)
    }

    if (clusters.length > 0) {
      for (const cluster of [...clusters].sort((a, b) => b.count - a.count)) {
        const count = highlight instanceof Set
          ? nodes.filter((n) => n.cluster === cluster.id && highlight.has(n.username)).length
          : cluster.count
        if (!count) continue
        const active = activeCluster === cluster.id
        drawLabel(
          `${cluster.label} · ${count}`,
          cluster.cx,
          cluster.labelY,
          active ? (theme === 'dark' ? '#ffffff' : '#0f172a') : cluster.color,
          active ? 14 : 13,
          active ? 700 : 500,
          active,
        )
      }
    } else if (groups.length > 0) {
      for (const group of [...groups].sort((a, b) => b.count - a.count)) {
        drawLabel(
          `${group.label ?? group.name} · ${group.count}`,
          group.x,
          group.y,
          colorBy === 'cluster'
            ? clusterColor(group.name)
            : group.kind === 'region'
              ? '#64748b'
              : colorFor(group.name),
          11,
        )
      }
    }

    if (k > 0.65) {
      for (const cloud of clouds) {
        if (!activeClouds.has(cloud.id)) continue
        drawLabel(cloud.label, cloud.x, cloud.labelY, '#94afa0', 10, 400)
      }
    }

    for (const n of nodes) {
      const cx = sx(n.x)
      const cy = sy(n.y)
      const r = n.radius
        ? Math.max(1.2, Math.min(20, n.radius * k * 1.15))
        : Math.max(1.6, nodeRadius(n.subscribers) * Math.min(1.6, Math.max(0.55, k)))
      if (cx < -r - 8 || cx > size.w + r + 8 || cy < -r - 8 || cy > size.h + r + 8) continue

      const dim = highlight instanceof Set && !highlight.has(n.username)
      const active = highlight instanceof Set && highlight.has(n.username)
      const nodeColor =
        n.color ||
        (colorBy === 'cluster' ? clusterColor(n.cluster) : colorFor(n.topic_group))

      if (active) {
        ctx.globalAlpha = 1
        ctx.beginPath()
        ctx.fillStyle = hexA(nodeColor, 0.25)
        ctx.arc(cx, cy, r + 5, 0, Math.PI * 2)
        ctx.fill()
      }

      ctx.globalAlpha = dim ? 0.08 : active ? 1 : 0.82
      ctx.beginPath()
      ctx.fillStyle = nodeColor
      ctx.arc(cx, cy, r, 0, Math.PI * 2)
      ctx.fill()

      if (active) {
        ctx.globalAlpha = 1
        ctx.beginPath()
        ctx.lineWidth = 1.4
        ctx.strokeStyle = hexA(nodeColor, 0.95)
        ctx.arc(cx, cy, r + 1.8, 0, Math.PI * 2)
        ctx.stroke()
      }

      if (hover?.node.username === n.username) {
        ctx.globalAlpha = 1
        ctx.beginPath()
        ctx.lineWidth = 1.5
        ctx.strokeStyle = theme === 'dark' ? '#ffffff' : '#0f172a'
        ctx.arc(cx, cy, r + 2.5, 0, Math.PI * 2)
        ctx.stroke()
      }
    }
    ctx.globalAlpha = 1

    // Названия каналов при сильном приближении.
    if (k > 2.2) {
      const boxes: LabelBox[] = []
      ctx.font = '11px Inter, system-ui, sans-serif'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      for (const n of nodes) {
        if (highlight instanceof Set && !highlight.has(n.username)) continue
        const px = sx(n.x)
        const py = sy(n.y) - (n.radius ? Math.max(1.2, n.radius * k * 1.15) : 4) - 9
        if (px < 40 || px > size.w - 40 || py < 40 || py > size.h - 40) continue
        const text = n.name.slice(0, 26)
        const w = ctx.measureText(text).width
        if (boxes.some((b) => Math.abs((b.x + b.w / 2) - px) < (b.w + w) / 2 + 10 && Math.abs(b.y - py) < 16)) continue
        boxes.push({ x: px - w / 2, y: py - 7, w, h: 14 })
        ctx.lineWidth = 3
        ctx.strokeStyle = theme === 'dark' ? 'rgba(8,10,14,0.85)' : 'rgba(255,255,255,0.9)'
        ctx.strokeText(text, px, py)
        ctx.fillStyle = theme === 'dark' ? '#d8e9dc' : '#0f172a'
        ctx.fillText(text, px, py)
      }
    }
  }, [nodes, groups, clusters, clouds, view, size, hover, highlight, activeCluster, theme, colorBy])

  function pick(clientX: number, clientY: number) {
    const canvas = canvasRef.current
    if (!canvas) return null
    const rect = canvas.getBoundingClientRect()
    const px = clientX - rect.left
    const py = clientY - rect.top
    const { k, x, y } = viewRef.current
    let best: MapNode | null = null
    let bestDist = Infinity
    for (const n of nodes) {
      const cx = x + n.x * k
      const cy = y + n.y * k
      const dx = px - cx
      const dy = py - cy
      const dist = Math.sqrt(dx * dx + dy * dy)
      const r = Math.max(
        6,
        (n.radius ? Math.min(20, n.radius * k * 1.15) : nodeRadius(n.subscribers) * Math.min(1.6, Math.max(0.55, k))) + 4,
      )
      if (dist <= r && dist < bestDist) {
        best = n
        bestDist = dist
      }
    }
    return best ? { node: best, sx: px, sy: py } : null
  }

  return (
    <div ref={wrapRef} className="relative h-[620px] w-full overflow-hidden rounded-lg border border-border bg-card">
      <canvas
        ref={canvasRef}
        className="block h-full w-full cursor-grab touch-none active:cursor-grabbing"
        onMouseDown={(e) => {
          dragRef.current = {
            sx: e.clientX,
            sy: e.clientY,
            vx: viewRef.current.x,
            vy: viewRef.current.y,
            moved: 0,
          }
        }}
        onMouseMove={(e) => {
          const drag = dragRef.current
          if (drag) {
            const dx = e.clientX - drag.sx
            const dy = e.clientY - drag.sy
            drag.moved = Math.max(drag.moved, Math.abs(dx) + Math.abs(dy))
            setView((v) => ({ ...v, x: drag.vx + dx, y: drag.vy + dy }))
            return
          }
          setHover(pick(e.clientX, e.clientY))
        }}
        onMouseUp={(e) => {
          const drag = dragRef.current
          dragRef.current = null
          if (drag && drag.moved < 4) {
            const hit = pick(e.clientX, e.clientY)
            if (hit) onSelect(hit.node.username)
          }
        }}
        onMouseLeave={() => {
          dragRef.current = null
          setHover(null)
        }}
        onWheel={(e) => {
          e.preventDefault()
          const canvas = canvasRef.current
          if (!canvas) return
          const rect = canvas.getBoundingClientRect()
          const px = e.clientX - rect.left
          const py = e.clientY - rect.top
          setView((v) => {
            const factor = Math.exp(-e.deltaY * 0.0012)
            const k = Math.min(9, Math.max(0.03, v.k * factor))
            const ratio = k / v.k
            return { k, x: px - (px - v.x) * ratio, y: py - (py - v.y) * ratio }
          })
        }}
      />

      <div className="absolute right-3 top-3 flex flex-col gap-1">
        <button
          className="grid h-7 w-7 place-items-center rounded-md border border-border bg-background/80 text-muted-foreground backdrop-blur hover:text-foreground"
          onClick={() => setView((v) => ({ ...v, k: Math.min(9, v.k * 1.3) }))}
          title="Приблизить"
        >
          <Plus className="h-3.5 w-3.5" />
        </button>
        <button
          className="grid h-7 w-7 place-items-center rounded-md border border-border bg-background/80 text-muted-foreground backdrop-blur hover:text-foreground"
          onClick={() => setView((v) => ({ ...v, k: Math.max(0.03, v.k / 1.3) }))}
          title="Отдалить"
        >
          <Minus className="h-3.5 w-3.5" />
        </button>
        <button
          className="grid h-7 w-7 place-items-center rounded-md border border-border bg-background/80 text-muted-foreground backdrop-blur hover:text-foreground"
          onClick={() => {
            fittedRef.current = false
            setFitNonce((n) => n + 1)
          }}
          title="Показать всю карту"
        >
          <RotateCcw className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="pointer-events-auto absolute bottom-3 left-3 max-h-[150px] max-w-[85%] overflow-y-auto rounded-md border border-border bg-background/80 px-1.5 py-1 backdrop-blur">
        <div className="flex flex-wrap gap-x-2 gap-y-0.5">
          {legendItems.map((item) => {
            const active = activeCluster === item.key
            return (
              <button
                key={item.key}
                onClick={() => onSelectCluster?.(item.key)}
                className={`flex items-center gap-1 rounded px-1 py-0.5 text-[10.5px] transition-colors ${
                  active
                    ? 'bg-primary/15 font-medium text-foreground ring-1 ring-primary/40'
                    : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground'
                }`}
                title={item.label}
              >
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: item.color }} />
                <span className="max-w-[170px] truncate">{item.label}</span>
                <span className="tabular-nums opacity-60">{item.count}</span>
              </button>
            )
          })}
        </div>
      </div>

      {hover && (
        <div
          className="pointer-events-none absolute z-10 max-w-[260px] rounded-md border border-border bg-popover px-2.5 py-1.5 text-[11.5px] shadow-xl"
          style={{
            left: Math.min(hover.sx + 12, size.w - 270),
            top: Math.min(hover.sy + 12, size.h - 70),
          }}
        >
          <div className="font-medium">{hover.node.name}</div>
          <div className="text-muted-foreground">
            @{hover.node.username} · {formatCount(hover.node.subscribers)}
          </div>
          <div className="text-muted-foreground">
            {[hover.node.region, hover.node.topic_label].filter(Boolean).join(' · ')}
          </div>
        </div>
      )}
    </div>
  )
}
