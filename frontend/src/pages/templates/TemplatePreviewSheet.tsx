import { CircleAlert, CircleCheck } from 'lucide-react'
import { useForm, useWatch } from 'react-hook-form'

import { type PreviewIn, type Template, useTemplatePreview } from '@/api/templates'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { WhatsAppBubble } from '@/components/WhatsAppBubble'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'

interface VariableValues {
  params: string[]
  header: string
}

const MEDIA_HEADERS: readonly string[] = ['IMAGE', 'VIDEO', 'DOCUMENT']

function variableLabels(template: Template): string[] {
  if (template.parameter_format === 'NAMED') {
    return template.body_param_names.map((name) => `{{${name}}}`)
  }
  return Array.from({ length: template.body_param_count }, (_, index) => `{{${index + 1}}}`)
}

function headerField(template: Template): { label: string; placeholder?: string } | null {
  if (MEDIA_HEADERS.includes(template.header_type)) {
    return { label: 'URL da mídia do cabeçalho', placeholder: 'https://' }
  }
  if (template.header_type === 'TEXT' && template.header_param_count > 0) {
    return { label: 'Variável do cabeçalho' }
  }
  return null
}

function toPreviewBody(template: Template, values: Partial<VariableValues>): PreviewIn {
  const params = (values.params ?? []).map((value) => value ?? '')
  return {
    params:
      template.parameter_format === 'NAMED'
        ? Object.fromEntries(template.body_param_names.map((name, i) => [name, params[i] ?? '']))
        : params,
    header_value: values.header?.trim() ? values.header : null,
  }
}

function PreviewPanel({ template }: { template: Template }) {
  const labels = variableLabels(template)
  const header = headerField(template)
  const form = useForm<VariableValues>({
    defaultValues: { params: labels.map(() => ''), header: '' },
  })
  const values = useDebouncedValue(useWatch({ control: form.control }))
  const preview = useTemplatePreview(template.id, toPreviewBody(template, values))
  const hasInput = [...(values.params ?? []), values.header].some((value) => value?.trim())

  // Antes de digitar, "falta preencher" é o estado normal, não um erro a apontar.
  const errors = hasInput ? (preview.data?.errors ?? []) : []
  const issues = preview.data?.issues ?? []

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <div className="wa-wallpaper flex justify-end px-6 py-7">
        {preview.data ? (
          <WhatsAppBubble {...preview.data.preview} />
        ) : preview.isPending ? (
          <Skeleton className="h-40 w-full max-w-[20rem] bg-black/10" />
        ) : null}
      </div>

      <div className="space-y-5 p-6">
        {preview.isError && (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertDescription>{preview.error.message}</AlertDescription>
          </Alert>
        )}

        {labels.length === 0 && !header ? (
          <p className="text-sm text-muted-foreground">Este template não tem variáveis.</p>
        ) : (
          <form className="space-y-4" onSubmit={(event) => event.preventDefault()}>
            {header && (
              <div className="space-y-2">
                <Label htmlFor="template-header">{header.label}</Label>
                <Input
                  id="template-header"
                  placeholder={header.placeholder}
                  {...form.register('header')}
                />
              </div>
            )}
            {labels.map((label, index) => (
              <div key={label} className="space-y-2">
                <Label htmlFor={`template-param-${index}`} className="font-mono text-xs">
                  {label}
                </Label>
                <Input id={`template-param-${index}`} {...form.register(`params.${index}`)} />
              </div>
            ))}
          </form>
        )}

        {[...errors, ...issues].length > 0 && (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertDescription>
              <ul className="list-disc space-y-1 pl-4">
                {[...errors, ...issues].map((message) => (
                  <li key={message}>{message}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}

        {preview.data?.valid && (
          <p className="flex items-center gap-1.5 text-sm text-primary">
            <CircleCheck className="size-4" aria-hidden />
            Variáveis válidas para este template.
          </p>
        )}

        {template.rejected_reason && (
          <p className="text-sm text-muted-foreground">
            Motivo da rejeição: {template.rejected_reason}
          </p>
        )}
      </div>
    </div>
  )
}

export function TemplatePreviewSheet({
  template,
  onClose,
}: {
  template: Template | null
  onClose: () => void
}) {
  return (
    <Sheet open={template !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 sm:max-w-md">
        {template && (
          <>
            <SheetHeader>
              <SheetTitle className="font-display">{template.name}</SheetTitle>
              <SheetDescription>
                {template.language} · {template.category}
              </SheetDescription>
            </SheetHeader>
            <PreviewPanel key={template.id} template={template} />
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}
