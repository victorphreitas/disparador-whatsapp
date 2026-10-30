import { Search, Upload, UserX, Users } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { type Contact, type OptInStatus, useContacts, useOptOutContact } from '@/api/contacts'
import { ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { Pagination } from '@/components/Pagination'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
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

import { ImportContactsDialog } from './ImportContactsDialog'

const PAGE_SIZE = 50
const ALL = 'all'

const OPT_IN_BADGES: Record<OptInStatus, { label: string; className: string }> = {
  opted_in: { label: 'Com opt-in', className: 'bg-emerald-100 text-emerald-900' },
  unknown: { label: 'Sem opt-in', className: 'bg-stone-200 text-stone-800' },
  opted_out: { label: 'Opt-out', className: 'bg-red-100 text-red-900' },
}

function ContactsTable({
  contacts,
  onOptOut,
}: {
  contacts: Contact[]
  onOptOut: (contact: Contact) => void
}) {
  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Nome</TableHead>
            <TableHead>Telefone</TableHead>
            <TableHead>Opt-in</TableHead>
            <TableHead>Atributos</TableHead>
            <TableHead>Criado em</TableHead>
            <TableHead className="text-right">
              <span className="sr-only">Ações</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {contacts.map((contact) => {
            const optIn = OPT_IN_BADGES[contact.opt_in_status]
            return (
              <TableRow key={contact.id}>
                <TableCell className="font-medium">{contact.name ?? '—'}</TableCell>
                <TableCell className="font-mono text-xs">{maskPhone(contact.phone_e164)}</TableCell>
                <TableCell>
                  <div className="flex gap-1">
                    <Badge className={optIn.className}>{optIn.label}</Badge>
                    {contact.suppressed && <Badge variant="destructive">Suprimido</Badge>}
                  </div>
                </TableCell>
                <TableCell className="max-w-48 truncate text-xs text-muted-foreground">
                  {Object.keys(contact.attributes).join(', ') || '—'}
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {formatDateTime(contact.created_at)}
                </TableCell>
                <TableCell className="text-right">
                  {contact.opt_in_status !== 'opted_out' && (
                    <Button variant="ghost" size="sm" onClick={() => onOptOut(contact)}>
                      <UserX aria-hidden />
                      Marcar opt-out
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

export function ContactsTab() {
  const [search, setSearch] = useState('')
  const [optIn, setOptIn] = useState(ALL)
  const [suppressed, setSuppressed] = useState(ALL)
  const [page, setPage] = useState(1)
  const [optOutTarget, setOptOutTarget] = useState<Contact | null>(null)
  const [importing, setImporting] = useState(false)
  const canImport = useHasRole(ANALYST_ROLES)

  const q = useDebouncedValue(search).trim()
  const contacts = useContacts({
    q: q || undefined,
    opt_in_status: optIn === ALL ? undefined : (optIn as OptInStatus),
    suppressed: suppressed === ALL ? undefined : suppressed === 'yes',
    page,
    page_size: PAGE_SIZE,
  })
  const optOut = useOptOutContact()
  useClampPage(contacts.data, setPage)

  const filtered = q !== '' || optIn !== ALL || suppressed !== ALL

  const handleOptOut = () => {
    if (!optOutTarget) return
    optOut.mutate(optOutTarget.id, {
      onSuccess: () => {
        toast.success('Opt-out registrado. O contato não recebe mais campanhas.')
        setOptOutTarget(null)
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
            aria-label="Buscar contatos"
            placeholder="Buscar por nome ou telefone"
            className="pl-8"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(1)
            }}
          />
        </div>
        <Select
          value={optIn}
          onValueChange={(value) => {
            setOptIn(value)
            setPage(1)
          }}
        >
          <SelectTrigger aria-label="Filtrar por opt-in" className="w-40">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todo opt-in</SelectItem>
            <SelectItem value="opted_in">Com opt-in</SelectItem>
            <SelectItem value="unknown">Sem opt-in</SelectItem>
            <SelectItem value="opted_out">Opt-out</SelectItem>
          </SelectContent>
        </Select>
        <Select
          value={suppressed}
          onValueChange={(value) => {
            setSuppressed(value)
            setPage(1)
          }}
        >
          <SelectTrigger aria-label="Filtrar por supressão" className="w-40">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todos</SelectItem>
            <SelectItem value="yes">Suprimidos</SelectItem>
            <SelectItem value="no">Não suprimidos</SelectItem>
          </SelectContent>
        </Select>
        {canImport && (
          <Button onClick={() => setImporting(true)}>
            <Upload aria-hidden />
            Importar CSV
          </Button>
        )}
      </div>

      {contacts.isPending && <ListSkeleton />}
      {contacts.isError && <ListError error={contacts.error} onRetry={() => contacts.refetch()} />}
      {contacts.data?.items.length === 0 && (
        <ListEmpty
          icon={Users}
          title={filtered ? 'Nenhum contato encontrado' : 'Nenhum contato ainda'}
          description={
            filtered ? 'Tente outra busca ou limpe os filtros.' : 'Importe um CSV para começar.'
          }
        />
      )}
      {contacts.data && contacts.data.items.length > 0 && (
        <div className={contacts.isPlaceholderData ? 'opacity-60' : undefined}>
          <ContactsTable contacts={contacts.data.items} onOptOut={setOptOutTarget} />
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={contacts.data.total}
            onPageChange={setPage}
          />
        </div>
      )}

      <ConfirmDialog
        open={optOutTarget !== null}
        onOpenChange={(open) => !open && setOptOutTarget(null)}
        title="Marcar opt-out?"
        description={`${optOutTarget?.name ?? maskPhone(optOutTarget?.phone_e164)} entra na lista de supressão e deixa de receber campanhas. Só um admin pode reverter.`}
        confirmLabel="Marcar opt-out"
        pending={optOut.isPending}
        onConfirm={handleOptOut}
      />
      <ImportContactsDialog open={importing} onOpenChange={setImporting} />
    </div>
  )
}
