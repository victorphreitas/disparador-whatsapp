import { TriangleAlert } from 'lucide-react'
import { Component, type ErrorInfo, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false }

  static getDerivedStateFromError(): State {
    return { hasError: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Erro não tratado na interface', error, info.componentStack)
  }

  render() {
    if (!this.state.hasError) return this.props.children
    return (
      <div role="alert" className="grid min-h-svh place-items-center bg-background p-6">
        <div className="max-w-sm text-center">
          <TriangleAlert className="mx-auto size-7 text-destructive" aria-hidden />
          <h1 className="mt-4 font-display text-xl font-semibold">Algo deu errado nesta tela</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Recarregue a página. Se o erro continuar, avise o administrador.
          </p>
          <Button className="mt-5" onClick={() => window.location.reload()}>
            Recarregar
          </Button>
        </div>
      </div>
    )
  }
}
