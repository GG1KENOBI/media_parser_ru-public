import { Inbox } from 'lucide-react'

export default function Placeholder({ title }: { title: string }) {
  return (
    <div className="grid min-h-[50vh] place-items-center">
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <div className="grid h-12 w-12 place-items-center rounded-full bg-muted">
          <Inbox className="h-6 w-6 text-muted-foreground" />
        </div>
        <div className="text-lg font-semibold">{title}</div>
        <p className="text-sm text-muted-foreground">
          Раздел ещё не перенесён в новый интерфейс. Пока он доступен в старом на{' '}
          <a className="text-primary hover:underline" href="/">
            главной странице
          </a>
          .
        </p>
      </div>
    </div>
  )
}
