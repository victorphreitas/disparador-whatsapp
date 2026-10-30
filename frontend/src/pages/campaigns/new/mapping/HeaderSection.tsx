import { useId } from 'react'

import { ColumnSelect } from '@/components/csv/ColumnSelect'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import type { HeaderSource } from '../recipientMapping'
import { SourceToggle } from './SourceToggle'

export function HeaderSection({
  header,
  media,
  headers,
  onChange,
}: {
  header: Exclude<HeaderSource, { source: 'none' }>
  /** Mídia precisa de URL https; cabeçalho de texto aceita qualquer valor. */
  media: boolean
  headers: string[]
  onChange: (header: HeaderSource) => void
}) {
  const inputId = useId()
  const fixedLabel = media ? 'URL https da mídia' : 'Valor do cabeçalho'
  return (
    <section aria-label="Cabeçalho" className="space-y-3 rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">Cabeçalho</h2>
        <SourceToggle
          label="Origem do cabeçalho"
          value={header.source}
          onChange={(next) => {
            if (next === header.source) return
            onChange(next === 'column' ? { source: next, column: null } : { source: next, value: '' })
          }}
        />
      </div>
      {header.source === 'column' ? (
        <ColumnSelect
          label={media ? 'Coluna com a URL da mídia' : 'Coluna do cabeçalho'}
          value={header.column}
          headers={headers}
          onChange={(column) => onChange({ source: 'column', column })}
        />
      ) : (
        <div className="space-y-2">
          <Label htmlFor={inputId}>{fixedLabel}</Label>
          <Input
            id={inputId}
            value={header.value}
            placeholder={media ? 'https://' : undefined}
            onChange={(event) => onChange({ source: 'fixed', value: event.target.value })}
          />
        </div>
      )}
    </section>
  )
}
