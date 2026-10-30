import { CircleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

export function ListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div role="status" className="space-y-2 rounded-lg border bg-card p-4">
      <span className="sr-only">Carregando…</span>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className="h-8 w-full" />
      ))}
    </div>
  )
}

interface ListEmptyProps {
  icon: LucideIcon
  title: string
  description?: string
  action?: ReactNode
}

export function ListEmpty({ icon: Icon, title, description, action }: ListEmptyProps) {
  return (
    <div className="grid place-items-center rounded-lg border border-dashed border-input px-6 py-14 text-center">
      <div className="max-w-sm">
        <Icon className="mx-auto size-6 text-muted-foreground" aria-hidden />
        <p className="mt-3 font-medium">{title}</p>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
        {action && <div className="mt-4">{action}</div>}
      </div>
    </div>
  )
}

export function ListError({ error, onRetry }: { error: Error; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="grid place-items-center rounded-lg border border-destructive/30 bg-destructive/5 px-6 py-14 text-center"
    >
      <div className="max-w-sm">
        <CircleAlert className="mx-auto size-6 text-destructive" aria-hidden />
        <p className="mt-3 font-medium">Não foi possível carregar a lista</p>
        <p className="mt-1 text-sm text-muted-foreground">{error.message}</p>
        <Button variant="outline" size="sm" className="mt-4" onClick={onRetry}>
          Tentar de novo
        </Button>
      </div>
    </div>
  )
}
