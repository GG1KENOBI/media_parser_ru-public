import { Loader2 } from 'lucide-react'
import type { TaskState } from '@/lib/api'

export default function TaskProgress({ task }: { task: TaskState | null }) {
  if (!task) return null

  const done = task.status === 'completed'
  const failed = task.status === 'failed'

  return (
    <div className="rounded-lg border border-border bg-card px-4 py-3">
      <div className="mb-2 flex items-center gap-2 text-[13px]">
        {!done && !failed && <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />}
        <span className="font-medium">{task.name}</span>
        <span className="ml-auto tabular-nums text-muted-foreground">{task.progress}%</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={`h-full rounded-full transition-all ${
            failed ? 'bg-destructive' : done ? 'bg-emerald-500' : 'bg-primary'
          }`}
          style={{ width: `${Math.max(2, task.progress)}%` }}
        />
      </div>
      <div className="mt-2 flex items-center gap-2 text-[12px] text-muted-foreground">
        <span className="truncate">{task.message || (done ? 'Готово' : 'Выполняется…')}</span>
        {failed && <span className="ml-auto text-destructive">{task.error}</span>}
      </div>
    </div>
  )
}
