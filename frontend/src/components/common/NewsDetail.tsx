import { useEffect, type ReactNode } from 'react'
import { X } from 'lucide-react'
import type { NewsItem } from '@/lib/api'
import { Badge } from '@/components/ui/badge'

export default function NewsDetail({
  item,
  onClose,
  actions,
}: {
  item: NewsItem | null
  onClose: () => void
  actions?: ReactNode
}) {
  useEffect(() => {
    if (!item) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
    }
  }, [item, onClose])

  if (!item) return null

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="absolute inset-0 bg-black/55 backdrop-blur-[1px]"
        onClick={onClose}
      />

      <aside className="relative flex h-full w-full max-w-[600px] flex-col border-l border-border bg-card shadow-2xl">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
          <Badge variant="secondary">{item.source_name}</Badge>
          <span className="text-[11.5px] text-muted-foreground">{item.pub_date}</span>
          <button
            onClick={onClose}
            className="ml-auto rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            title="Закрыть (Esc)"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <h2 className="text-[17px] font-semibold leading-snug tracking-tight">
            {item.caption}
          </h2>
          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11.5px] text-muted-foreground">
            <span>Источник: {item.source_name}</span>
            <span>Опубликовано: {item.pub_date}</span>
            {item.load_date && <span>Загружено: {item.load_date}</span>}
          </div>

          <div className="my-4 h-px bg-border" />

          <div className="whitespace-pre-wrap text-[13px] leading-relaxed text-foreground/90">
            {item.text || item.text_preview || 'Текст новости отсутствует.'}
          </div>
        </div>

        {actions && (
          <footer className="flex shrink-0 items-center gap-2 border-t border-border bg-card px-4 py-3">
            {actions}
          </footer>
        )}
      </aside>
    </div>
  )
}
