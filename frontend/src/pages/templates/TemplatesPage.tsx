import { FileText, LoaderCircle, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import {
  type HeaderType,
  type Template,
  type TemplateStatus,
  useSyncTemplates,
  useTemplates,
} from '@/api/templates'
import { ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { PageHeader } from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { formatDateTime } from '@/lib/format'

import { TemplatePreviewSheet } from './TemplatePreviewSheet'

const STATUS_BADGES: Record<TemplateStatus, { label: string; className: string }> = {
  APPROVED: { label: 'Aprovado', className: 'bg-emerald-100 text-emerald-900' },
  PENDING: { label: 'Pendente', className: 'bg-amber-100 text-amber-900' },
  IN_APPEAL: { label: 'Em recurso', className: 'bg-sky-100 text-sky-900' },
  PAUSED: { label: 'Pausado', className: 'bg-orange-100 text-orange-900' },
  REJECTED: { label: 'Rejeitado', className: 'bg-red-100 text-red-900' },
  DISABLED: { label: 'Desativado', className: 'bg-stone-200 text-stone-800' },
  UNKNOWN: { label: 'Desconhecido', className: 'bg-stone-200 text-stone-800' },
}

const HEADER_LABELS: Record<HeaderType, string> = {
  NONE: '—',
  TEXT: 'Texto',
  IMAGE: 'Imagem',
  VIDEO: 'Vídeo',
  DOCUMENT: 'Documento',
}

function plural(count: number, singular: string, pluralForm: string): string {
  return `${count} ${count === 1 ? singular : pluralForm}`
}

function TemplatesTable({
  templates,
  onSelect,
}: {
  templates: Template[]
  onSelect: (template: Template) => void
}) {
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Nome</TableHead>
            <TableHead>Idioma</TableHead>
            <TableHead>Categoria</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Variáveis</TableHead>
            <TableHead>Header</TableHead>
            <TableHead className="text-right">Botões</TableHead>
            <TableHead>Sincronizado em</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {templates.map((template) => {
            const status = STATUS_BADGES[template.status]
            return (
              <TableRow
                key={template.id}
                className="cursor-pointer"
                onClick={() => onSelect(template)}
              >
                <TableCell className="font-medium">
                  <button type="button" className="rounded-sm text-left hover:underline">
                    {template.name}
                  </button>
                </TableCell>
                <TableCell className="font-mono text-xs">{template.language}</TableCell>
                <TableCell className="text-xs text-muted-foreground">{template.category}</TableCell>
                <TableCell>
                  <Badge className={status.className}>{status.label}</Badge>
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {template.body_param_count + template.header_param_count}
                </TableCell>
                <TableCell>{HEADER_LABELS[template.header_type]}</TableCell>
                <TableCell className="text-right tabular-nums">{template.buttons.length}</TableCell>
                <TableCell className="text-muted-foreground">
                  {formatDateTime(template.synced_at)}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

export function TemplatesPage() {
  const templates = useTemplates()
  const sync = useSyncTemplates()
  const canSync = useHasRole(ANALYST_ROLES)
  const [selected, setSelected] = useState<Template | null>(null)

  const handleSync = () =>
    sync.mutate(undefined, {
      onSuccess: ({ created, updated, missing }) => {
        toast.success(
          `Sincronizado: ${plural(created.length, 'novo', 'novos')}, ` +
            `${plural(updated.length, 'atualizado', 'atualizados')}, ` +
            `${plural(missing.length, 'ausente', 'ausentes')}.`,
        )
      },
    })

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeader title="Templates" description="Templates sincronizados com o provedor." />
        {canSync && (
          <Button onClick={handleSync} disabled={sync.isPending}>
            {sync.isPending ? <LoaderCircle className="animate-spin" aria-hidden /> : <RefreshCw aria-hidden />}
            Sincronizar
          </Button>
        )}
      </div>

      <div className="rise mt-6" style={{ animationDelay: '80ms' }}>
        {templates.isPending && <ListSkeleton />}
        {templates.isError && <ListError error={templates.error} onRetry={() => templates.refetch()} />}
        {templates.data?.length === 0 && (
          <ListEmpty
            icon={FileText}
            title="Nenhum template por aqui"
            description={
              canSync
                ? 'Sincronize para trazer os templates do provedor.'
                : 'Peça a um analista para sincronizar os templates.'
            }
          />
        )}
        {templates.data && templates.data.length > 0 && (
          <TemplatesTable templates={templates.data} onSelect={setSelected} />
        )}
      </div>

      <TemplatePreviewSheet template={selected} onClose={() => setSelected(null)} />
    </>
  )
}
