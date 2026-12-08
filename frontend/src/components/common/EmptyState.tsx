import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export default function EmptyState({
  icon: Icon,
  title,
  hint,
  children,
}: {
  icon?: LucideIcon
  title: string
  hint?: string
  children?: ReactNode
}) {
  return (
    <div className="grid place-items-center rounded-lg border border-dashed border-border/70 px-6 py-14">
      <div className="flex max-w-sm flex-col items-center gap-2 text-center">
        {Icon && (
          <div className="mb-1 grid h-9 w-9 place-items-center rounded-md bg-muted">
            <Icon className="h-4 w-4 text-muted-foreground" />
          </div>
        )}
        <div className="text-[13px] font-medium">{title}</div>
        {hint && <p className="text-[12.5px] leading-relaxed text-muted-foreground">{hint}</p>}
        {children}
      </div>
    </div>
  )
}
