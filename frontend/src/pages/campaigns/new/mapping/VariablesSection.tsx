import { useId } from 'react'

import { ColumnSelect } from '@/components/csv/ColumnSelect'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import type { VariableSource } from '../recipientMapping'
import { SourceToggle } from './SourceToggle'

function VariableRow({
  name,
  source,
  headers,
  onChange,
}: {
  name: string
  source: VariableSource
  headers: string[]
  onChange: (source: VariableSource) => void
}) {
  const inputId = useId()
  const label = `{{${name}}}`
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-sm">{label}</span>
        <SourceToggle
          label={`Origem de ${label}`}
          value={source.source}
          onChange={(next) => {
            if (next === source.source) return
            onChange(next === 'column' ? { source: next, column: null } : { source: next, value: '' })
          }}
        />
      </div>
      {source.source === 'column' ? (
        <ColumnSelect
          label={`Coluna de ${label}`}
          value={source.column}
          headers={headers}
          onChange={(column) => onChange({ source: 'column', column })}
        />
      ) : (
        <div className="space-y-2">
          <Label htmlFor={inputId}>Valor fixo de {label}</Label>
          <Input
            id={inputId}
            value={source.value}
            onChange={(event) => onChange({ source: 'fixed', value: event.target.value })}
          />
        </div>
      )}
    </div>
  )
}

export function VariablesSection({
  variables,
  headers,
  onChange,
}: {
  variables: Record<string, VariableSource>
  headers: string[]
  onChange: (variables: Record<string, VariableSource>) => void
}) {
  const keys = Object.keys(variables)
  return (
    <section aria-label="Variáveis" className="space-y-4 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Variáveis</h2>
      {keys.length === 0 ? (
        <p className="text-sm text-muted-foreground">Este template não tem variáveis.</p>
      ) : (
        keys.map((key) => (
          <VariableRow
            key={key}
            name={key}
            source={variables[key]}
            headers={headers}
            onChange={(source) => onChange({ ...variables, [key]: source })}
          />
        ))
      )}
    </section>
  )
}
