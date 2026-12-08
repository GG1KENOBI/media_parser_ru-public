import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface Props {
  children: ReactNode
}

interface State {
  error: Error | null
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('UI error:', error, info.componentStack)
  }

  render() {
    if (this.state.error) {
      return (
        <div className="grid min-h-[50vh] place-items-center">
          <div className="flex max-w-lg flex-col items-center gap-3 text-center">
            <div className="grid h-10 w-10 place-items-center rounded-full bg-destructive/15">
              <AlertTriangle className="h-5 w-5 text-destructive" />
            </div>
            <div className="text-[14px] font-medium">Не удалось отобразить раздел</div>
            <pre className="max-h-40 w-full overflow-auto rounded-md border border-border bg-muted p-3 text-left text-[11px] text-muted-foreground">
              {String(this.state.error?.message || this.state.error)}
            </pre>
            <Button size="sm" onClick={() => this.setState({ error: null })}>
              Попробовать снова
            </Button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
