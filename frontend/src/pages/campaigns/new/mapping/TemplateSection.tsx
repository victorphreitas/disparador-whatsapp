import { CircleAlert } from 'lucide-react'
import { useId } from 'react'

import type { Template } from '@/api/templates'
import { ColumnSelect } from '@/components/csv/ColumnSelect'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import type { RecipientMappingDraft, TemplateChoice } from '../recipientMapping'
import { suggestTemplateColumns } from '../suggestions'
import type { FileTemplates } from '../templateMapping'

const NONE = '__none__'

function TemplateSelect({
  label,
  value,
  templates,
  emptyLabel,
  onChange,
}: {
  label: string
  value: number | null
  templates: readonly Template[]
  emptyLabel: string
  onChange: (templateId: number | null) => void
}) {
  const id = useId()
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Select
        value={value === null ? NONE : String(value)}
        onValueChange={(next) => onChange(next === NONE ? null : Number(next))}
      >
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{emptyLabel}</SelectItem>
          {templates.map((template) => (
            <SelectItem key={template.id} value={String(template.id)}>
              {template.name} ({template.language})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

export function TemplateSection({
  headers,
  template,
  templates,
  fileTemplates,
  mixedFormats,
  onChange,
}: {
  headers: string[]
  template: RecipientMappingDraft['template']
  templates: readonly Template[]
  fileTemplates: FileTemplates
  mixedFormats: boolean
  onChange: (template: TemplateChoice) => void
}) {
  const toColumnMode = () =>
    onChange({ mode: 'column', ...suggestTemplateColumns(headers), defaultTemplateId: null })

  return (
    <section aria-label="Template" className="space-y-4 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Template</h2>
      <div role="group" aria-label="Como escolher o template" className="flex flex-wrap gap-1">
        <Button
          type="button"
          size="sm"
          variant={template.mode === 'fixed' ? 'default' : 'outline'}
          aria-pressed={template.mode === 'fixed'}
          onClick={() => template.mode !== 'fixed' && onChange({ mode: 'fixed', templateId: null })}
        >
          Um para todos
        </Button>
        <Button
          type="button"
          size="sm"
          variant={template.mode === 'column' ? 'default' : 'outline'}
          aria-pressed={template.mode === 'column'}
          onClick={() => template.mode !== 'column' && toColumnMode()}
        >
          Coluna do CSV
        </Button>
      </div>

      {template.mode === 'fixed' ? (
        <TemplateSelect
          label="Template da campanha"
          value={template.templateId}
          templates={templates}
          emptyLabel="Escolha o template"
          onChange={(templateId) => onChange({ mode: 'fixed', templateId })}
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-3">
          <ColumnSelect
            label="Coluna do template"
            value={template.column}
            headers={headers}
            onChange={(column) => onChange({ ...template, column })}
          />
          <ColumnSelect
            label="Coluna do idioma"
            optional
            value={template.languageColumn}
            headers={headers}
            onChange={(languageColumn) => onChange({ ...template, languageColumn })}
          />
          <TemplateSelect
            label="Template padrão"
            value={template.defaultTemplateId}
            templates={templates}
            emptyLabel="Nenhum"
            onChange={(defaultTemplateId) => onChange({ ...template, defaultTemplateId })}
          />
        </div>
      )}

      {template.mode === 'column' && (
        <p className="text-xs text-muted-foreground">
          O template padrão vale para as linhas com a célula vazia. Idioma vazio é tratado como
          pt_BR.
        </p>
      )}

      {templates.length === 0 && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>
            Nenhum template aprovado disponível. Sincronize os templates antes de continuar.
          </AlertDescription>
        </Alert>
      )}
      {fileTemplates.missing.length > 0 && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>
            Templates do arquivo que não estão disponíveis: {fileTemplates.missing.join(', ')}. Essas
            linhas serão ignoradas.
          </AlertDescription>
        </Alert>
      )}
      {fileTemplates.rowsWithoutTemplate > 0 && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertDescription>
            {fileTemplates.rowsWithoutTemplate.toLocaleString('pt-BR')} linha(s) sem template. Escolha
            um template padrão ou elas serão ignoradas.
          </AlertDescription>
        </Alert>
      )}
      {mixedFormats && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertDescription>
            O arquivo mistura templates com variáveis numeradas e nomeadas. Uma campanha só usa um
            formato: as linhas do outro formato serão ignoradas na validação.
          </AlertDescription>
        </Alert>
      )}
    </section>
  )
}
