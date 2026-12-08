import type { NewsItem } from '@/lib/api'
import { cn } from '@/lib/utils'

export default function NewsRow({
  item,
  checked,
  onToggle,
  onOpen,
  actions,
  meta,
}: {
  item: NewsItem
  checked?: boolean
  onToggle?: () => void
  onOpen?: () => void
  actions?: React.ReactNode
  meta?: React.ReactNode
}) {
  return (
    <div
      className={cn(
        'group flex gap-3 border-b border-border/60 px-3 py-2.5 transition-colors last:border-b-0',
        onOpen && 'cursor-pointer hover:bg-accent/50',
        checked && 'bg-primary/[0.06]',
      )}
    >
      {onToggle && (
        <div className="pt-0.5">
          <input
            type="checkbox"
            checked={!!checked}
            onChange={() => onToggle()}
            className="h-4 w-4 cursor-pointer accent-primary"
          />
        </div>
      )}

      <div className="min-w-0 flex-1" onClick={onOpen}>
        <div className="mb-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
          <span className="font-medium text-foreground/80">{item.source_name}</span>
          <span>{item.pub_date}</span>
          {meta}
        </div>
        <div className="text-[13px] font-medium leading-snug">{item.caption}</div>
        {item.text_preview && (
          <p className="mt-0.5 line-clamp-2 text-[12px] leading-relaxed text-muted-foreground">
            {item.text_preview}
          </p>
        )}
      </div>

      {actions && (
        <div className="flex shrink-0 items-start gap-1 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
          {actions}
        </div>
      )}
    </div>
  )
}
