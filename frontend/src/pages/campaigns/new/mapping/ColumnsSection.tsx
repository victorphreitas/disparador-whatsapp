import { ColumnSelect } from '@/components/csv/ColumnSelect'
import { assignColumn, toggleAttribute } from '@/lib/csv'

import type { RecipientMappingDraft } from '../recipientMapping'

export function ColumnsSection({
  headers,
  mapping,
  onChange,
}: {
  headers: string[]
  mapping: RecipientMappingDraft
  onChange: (mapping: Partial<RecipientMappingDraft>) => void
}) {
  const single = [mapping.phone, mapping.name, mapping.optIn]
  const attributeOptions = headers.filter((header) => !single.includes(header))

  return (
    <section aria-label="Contatos" className="space-y-4 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Contatos</h2>
        <p className="text-sm text-muted-foreground">
          Indique as colunas do arquivo com o telefone, o nome e o consentimento (opt-in).
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <ColumnSelect
          label="Telefone"
          value={mapping.phone}
          headers={headers}
          onChange={(column) => onChange(assignColumn(mapping, 'phone', column))}
        />
        <ColumnSelect
          label="Nome"
          optional
          value={mapping.name}
          headers={headers}
          onChange={(column) => onChange(assignColumn(mapping, 'name', column))}
        />
        <ColumnSelect
          label="Opt-in"
          optional
          value={mapping.optIn}
          headers={headers}
          onChange={(column) => onChange(assignColumn(mapping, 'optIn', column))}
        />
      </div>
      {attributeOptions.length > 0 && (
        <fieldset>
          <legend className="text-sm font-medium">Atributos (opcional)</legend>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
            {attributeOptions.map((header) => (
              <label key={header} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={mapping.attributes.includes(header)}
                  onChange={() => onChange(toggleAttribute(mapping, header))}
                />
                {header}
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </section>
  )
}
