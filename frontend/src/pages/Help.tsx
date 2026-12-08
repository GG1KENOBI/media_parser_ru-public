import { ExternalLink } from 'lucide-react'
import PageHeader from '@/components/common/PageHeader'
import { Button } from '@/components/ui/button'

export default function Help() {
  return (
    <>
      <PageHeader
        title="Документация"
        description="Руководство пользователя, архитектура и API"
      >
        <Button
          variant="outline"
          size="sm"
          render={<a href="/static/docs/index.html" target="_blank" rel="noreferrer" />}
        >
          <ExternalLink className="h-3.5 w-3.5" />
          Открыть в новой вкладке
        </Button>
      </PageHeader>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <iframe
          src="/static/docs/index.html"
          title="Документация GeNA"
          className="h-[calc(100vh-9.5rem)] w-full"
        />
      </div>
    </>
  )
}
