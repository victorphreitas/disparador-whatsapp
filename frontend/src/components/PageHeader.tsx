import { useEffect } from 'react'

import { env } from '@/lib/env'

export function PageHeader({ title, description }: { title: string; description?: string }) {
  useEffect(() => {
    document.title = `${title} · ${env.appName}`
  }, [title])

  return (
    <header className="rise">
      <h1 className="font-display text-3xl font-semibold tracking-tight">{title}</h1>
      {description && <p className="mt-1.5 text-sm text-muted-foreground">{description}</p>}
    </header>
  )
}
