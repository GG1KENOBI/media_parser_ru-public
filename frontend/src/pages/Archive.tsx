import { useEffect, useState } from 'react'
import { Archive as ArchiveIcon, ChevronLeft, ChevronRight } from 'lucide-react'
import { toast } from 'sonner'
import { getArchive, type ArchiveEntry } from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

export default function Archive() {
  const [rows, setRows] = useState<ArchiveEntry[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const perPage = 50

  useEffect(() => {
    getArchive(page, perPage)
      .then((res) => {
        setRows(res.archive)
        setTotal(res.total)
      })
      .catch((e: Error) => toast.error(e.message))
  }, [page])

  const pages = Math.max(1, Math.ceil(total / perPage))

  return (
    <>
      <PageHeader title="Архив" description="Сгенерированные отчёты и их статус">
        <Badge variant="secondary">записей: {total}</Badge>
      </PageHeader>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="overflow-x-auto">
        {rows.length === 0 ? (
          <EmptyState icon={ArchiveIcon} title="Архив пуст" hint="Здесь появятся сгенерированные сводки." />
        ) : (
          <table className="w-full min-w-[720px] text-[12.5px]">
            <thead className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Дата</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Тип</th>
                <th className="px-3 py-2 font-medium">Файл</th>
                <th className="px-3 py-2 font-medium">Автор</th>
                <th className="px-3 py-2 text-right font-medium">Новостей</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Статус</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-b border-border/60 transition-colors last:border-b-0 hover:bg-accent/40">
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums text-muted-foreground">
                    {r.created_at}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">{r.report_type}</td>
                  <td className="max-w-[280px] truncate px-3 py-2" title={r.save_path || r.file_name}>
                    {r.file_name}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{r.user}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{r.news_count}</td>
                  <td className="px-3 py-2">
                    <Badge variant={r.status === 'success' ? 'default' : 'secondary'}>
                      {r.status}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-end gap-2 text-[12px] text-muted-foreground">
        <span>
          стр. {page} из {pages}
        </span>
        <Button variant="outline" size="sm" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1}>
          <ChevronLeft className="h-3.5 w-3.5" />
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setPage((p) => Math.min(pages, p + 1))}
          disabled={page >= pages}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    </>
  )
}
