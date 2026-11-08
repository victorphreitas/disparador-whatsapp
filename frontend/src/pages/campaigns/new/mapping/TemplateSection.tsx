import { cn } from 'cn'
import { CircleAlert, Lightbulb } from 'lucide-react'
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

const MODES: readonly { value: TemplateChoice['mode']; label: string; help: string }[] = [
  {
    value: 'fixed',
    label: 'Mesmo template para todos',
    help: 'Todos os contatos recebem a mesma mensagem, personalizada pelas variáveis.',
  },
  {
    value: 'column',
    label: 'Template definido por coluna do CSV',
    help: 'Cada linha do arquivo indica qual template recebe. Útil para mensagens diferentes por público.',
  },
]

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
  const suggested = suggestTemplateColumns(headers)
  const toColumnMode = () =>
    onChange({ mode: 'column', ...suggested, defaultTemplateId: null })
  const choose = (mode: TemplateChoice['mode']) => {
    if (mode === template.mode) return
    if (mode === 'fixed') onChange({ mode: 'fixed', templateId: null })
    else toColumnMode()
  }
  const name = useId()

  return (
    <section aria-label="Mensagem" className="space-y-4 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Mensagem</h2>
        <p className="text-sm text-muted-foreground">
          Escolha o template aprovado que será enviado. O texto vem do template e não é editado aqui.
        </p>
      </div>
      <fieldset>
        <legend className="text-sm font-medium">Como escolher o template</legend>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {MODES.map((option) => (
            <label
              key={option.value}
              className={cn(
                'flex cursor-pointer items-start gap-3 rounded-md border p-3 text-sm transition-colors',
                'hover:bg-accent/50 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring',
                template.mode === option.value && 'border-primary bg-primary/5',
              )}
            >
              <input
                type="radio"
                name={name}
                className="mt-0.5 size-4 accent-primary"
                checked={template.mode === option.value}
                onChange={() => choose(option.value)}
              />
              <span>
                <span className="block font-medium">{option.label}</span>
                <span className="block text-xs text-muted-foreground">{option.help}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      {template.mode === 'column' && suggested.column && template.column === suggested.column && (
        <p className="text-xs text-muted-foreground">
          Seu arquivo tem a coluna “{suggested.column}”: cada linha usa o template indicado nela. Se
          preferir uma só mensagem para todos, escolha “Mesmo template para todos”.
        </p>
      )}

      {template.mode === 'fixed' && suggested.column && (
        <Alert>
          <Lightbulb aria-hidden />
          <AlertDescription>
            <p>
              Seu arquivo tem a coluna “{suggested.column}”. Se cada linha indica o próprio template,
              use a opção por coluna do CSV.
            </p>
            <Button type="button" variant="outline" size="sm" className="mt-2" onClick={toColumnMode}>
              Usar a coluna “{suggested.column}”
            </Button>
          </AlertDescription>
        </Alert>
      )}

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
