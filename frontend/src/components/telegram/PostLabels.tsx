import type { ReactNode } from 'react'
import { Sparkles } from 'lucide-react'

import type { TgPost } from '@/lib/api'

type StatusPost = Pick<
  TgPost,
  'spam_label' | 'spam_score' | 'spam_reasons' | 'ai_label' | 'ai_score' | 'ai_reasons'
>

function pct(value: number | null | undefined) {
  if (typeof value !== 'number' || Number.isNaN(value)) return ''
  return `${Math.round(value * 100)}%`
}

function Label({
  tone,
  dot,
  label,
  title,
  icon,
}: {
  tone: string
  dot: string
  label: string
  title?: string
  icon?: ReactNode
}) {
  return (
    <span
      title={title || undefined}
      className={`inline-flex h-[18px] items-center gap-1 rounded-full border px-1.5 text-[10px] font-medium leading-none ${tone}`}
    >
      {icon || <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />}
      {label}
    </span>
  )
}

export default function PostLabels({
  post,
  showClean = false,
}: {
  post: StatusPost
  showClean?: boolean
}) {
  const spam = (post.spam_label || '').trim()
  const ai = (post.ai_label || '').trim()
  const spamScore = pct(post.spam_score)
  const aiScore = pct(post.ai_score)
  const labels: ReactNode[] = []

  if (spam === 'spam') {
    labels.push(
      <Label
        key="spam"
        tone="border-destructive/25 bg-destructive/5 text-destructive"
        dot="bg-destructive"
        label="Спам"
        title={[post.spam_reasons, spamScore ? `оценка ${spamScore}` : ''].filter(Boolean).join(' · ')}
      />,
    )
  } else if (spam === 'review') {
    labels.push(
      <Label
        key="review"
        tone="border-amber-500/25 bg-amber-500/5 text-amber-600 dark:text-amber-300"
        dot="bg-amber-500"
        label="Проверить"
        title={[post.spam_reasons, spamScore ? `оценка ${spamScore}` : ''].filter(Boolean).join(' · ')}
      />,
    )
  } else if (showClean && spam === 'clean') {
    labels.push(
      <Label
        key="clean"
        tone="border-emerald-500/25 bg-emerald-500/5 text-emerald-600 dark:text-emerald-300"
        dot="bg-emerald-500"
        label="Чисто"
        title={post.spam_reasons || undefined}
      />,
    )
  }

  if (ai === 'ai') {
    labels.push(
      <Label
        key="ai"
        tone="border-violet-500/25 bg-violet-500/5 text-violet-600 dark:text-violet-300"
        dot="bg-violet-500"
        label="AI?"
        title={[
          'возможно, текст сгенерирован ИИ; требует проверки',
          aiScore ? `вероятность ${aiScore}` : '',
          post.ai_reasons,
        ].filter(Boolean).join(' · ')}
        icon={<Sparkles className="h-2.5 w-2.5" />}
      />,
    )
  } else if (ai === 'review') {
    labels.push(
      <Label
        key="ai-review"
        tone="border-violet-500/20 bg-violet-500/5 text-violet-600/80 dark:text-violet-300/80"
        dot="bg-violet-400/70"
        label="AI?"
        title={[
          'возможно, текст сгенерирован ИИ; требует проверки',
          aiScore ? `вероятность ${aiScore}` : '',
          post.ai_reasons,
        ].filter(Boolean).join(' · ')}
      />,
    )
  }

  if (labels.length === 0) return null
  return <>{labels}</>
}
