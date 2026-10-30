import { Plus, Search, ShieldOff, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import {
  type Suppression,
  useRemoveSuppression,
  useSuppressions,
} from '@/api/contacts'
import type { components } from '@/api/schema'
import { ADMIN_ROLES, ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { Pagination } from '@/components/Pagination'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useClampPage } from '@/hooks/useClampPage'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { formatDateTime, maskPhone } from '@/lib/format'

import { AddSuppressionDialog } from './AddSuppressionDialog'
import { SUPPRESSION_REASONS } from './labels'

const PAGE_SIZE = 50

const SOURCE_LABELS: Record<components['schemas']['SuppressionSource'], string> = {
  button: 'Botão',
  keyword: 'Palavra-chave',
  webhook_error: 'Erro no envio',
  manual: 'Manual',
  import: 'Importação',
}

export function SuppressionsTab() {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [adding, setAdding] = useState(false)
  const [removeTarget, setRemoveTarget] = useState<Suppression | null>(null)
  const canAdd = useHasRole(ANALYST_ROLES)
  const canRemove = useHasRole(ADMIN_ROLES)

  const q = useDebouncedValue(search).trim()
  const suppressions = useSuppressions({ q: q || undefined, page, page_size: PAGE_SIZE })
  const remove = useRemoveSuppression()
  useClampPage(suppressions.data, setPage)

  const handleRemove = () => {
    if (!removeTarget) return
    remove.mutate(removeTarget.id, {
      onSuccess: () => {
        toast.success('Número removido da lista de supressão.')
        setRemoveTarget(null)
      },
    })
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-56 flex-1">
          <Search
            className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            aria-label="Buscar supressões"
            placeholder="Buscar por telefone"
            className="pl-8"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(1)
            }}
          />
        </div>
        {canAdd && (
          <Button onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            Adicionar número
          </Button>
        )}
      </div>

      {suppressions.isPending && <ListSkeleton />}
      {suppressions.isError && (
        <ListError error={suppressions.error} onRetry={() => suppressions.refetch()} />
      )}
      {suppressions.data?.items.length === 0 && (
        <ListEmpty
          icon={ShieldOff}
          title={q ? 'Nenhum número encontrado' : 'Nenhum número suprimido'}
          description={
            q ? 'Tente outra busca.' : 'Opt-outs e números inválidos aparecem aqui automaticamente.'
          }
        />
      )}
      {suppressions.data && suppressions.data.items.length > 0 && (
        <div className={suppressions.isPlaceholderData ? 'opacity-60' : undefined}>
          <div className="rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Telefone</TableHead>
                  <TableHead>Motivo</TableHead>
                  <TableHead>Origem</TableHead>
                  <TableHead>Observação</TableHead>
                  <TableHead>Adicionado em</TableHead>
                  {canRemove && (
                    <TableHead className="text-right">
                      <span className="sr-only">Ações</span>
                    </TableHead>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {suppressions.data.items.map((suppression) => (
                  <TableRow key={suppression.id}>
                    <TableCell className="font-mono text-xs">
                      {maskPhone(suppression.phone_e164)}
                    </TableCell>
                    <TableCell>{SUPPRESSION_REASONS[suppression.reason]}</TableCell>
                    <TableCell>{SOURCE_LABELS[suppression.source]}</TableCell>
                    <TableCell className="max-w-56 truncate text-muted-foreground">
                      {suppression.note ?? '—'}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {formatDateTime(suppression.created_at)}
                    </TableCell>
                    {canRemove && (
                      <TableCell className="text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setRemoveTarget(suppression)}
                        >
                          <Trash2 aria-hidden />
                          Remover
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={suppressions.data.total}
            onPageChange={setPage}
          />
        </div>
      )}

      <AddSuppressionDialog open={adding} onOpenChange={setAdding} />
      <ConfirmDialog
        open={removeTarget !== null}
        onOpenChange={(open) => !open && setRemoveTarget(null)}
        title="Remover da lista de supressão?"
        description={`${maskPhone(removeTarget?.phone_e164)} volta a poder receber mensagens. O status de opt-in do contato não muda: reativá-lo é um passo separado.`}
        confirmLabel="Remover"
        pending={remove.isPending}
        onConfirm={handleRemove}
      />
    </div>
  )
}
