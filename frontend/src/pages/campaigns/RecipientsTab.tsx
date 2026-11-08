import { Download, Users } from 'lucide-react'
import { useCallback, useState } from 'react'
import { toast } from 'sonner'

import {
  downloadRecipientsReport,
  type Recipient,
  type RecipientStatus,
  useRecipients,
} from '@/api/campaigns'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { Pagination } from '@/components/Pagination'
import { Button } from '@/components/ui/button'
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
import { downloadBlob } from '@/lib/download'
import { formatDateTime, maskPhone } from '@/lib/format'

import { nextAttemptLabel } from './campaignProgress'
import { ALL_RECIPIENT_STATUSES as ALL, RECIPIENT_STATUS_LABELS } from './labels'

const PAGE_SIZE = 50

const TIMES: readonly { key: keyof Recipient; label: string }[] = [
  { key: 'sent_at', label: 'Aceita' },
  { key: 'delivered_at', label: 'Entregue' },
  { key: 'read_at', label: 'Lida' },
  { key: 'failed_at', label: 'Falhou' },
]

function RecipientTimes({ recipient }: { recipient: Recipient }) {
  const times = TIMES.filter(({ key }) => recipient[key])
  const nextAttempt = nextAttemptLabel(recipient)
  if (times.length === 0 && !nextAttempt) return <>—</>
  return (
    <ul className="space-y-0.5 text-xs">
      {times.map(({ key, label }) => (
        <li key={key}>
          {label}: {formatDateTime(recipient[key] as string)}
        </li>
      ))}
      {nextAttempt && <li>{nextAttempt}</li>}
    </ul>
  )
}

function RecipientError({ recipient }: { recipient: Recipient }) {
  if (!recipient.error_title_pt) return <>—</>
  return (
    <span title={recipient.error_action_pt ?? undefined}>
      {recipient.last_error_code !== null && (
        <span className="font-mono text-xs">{recipient.last_error_code} · </span>
      )}
      {recipient.error_title_pt}
    </span>
  )
}

/** O filtro fica com a página de detalhe: o atalho "Ver destinatários adiados" também o muda. */
export function RecipientsTab({
  campaignId,
  live,
  status,
  onStatusChange,
}: {
  campaignId: number
  live: boolean
  /** `ALL_RECIPIENT_STATUSES` ou um status de destinatário. */
  status: string
  onStatusChange: (status: string) => void
}) {
  // A página volta para 1 sempre que o filtro muda, venha ele do seletor ou do atalho.
  const [paging, setPaging] = useState({ status, page: 1 })
  const page = paging.status === status ? paging.page : 1
  const setPage = useCallback((next: number) => setPaging({ status, page: next }), [status])
  const [exporting, setExporting] = useState(false)
  const filter = status === ALL ? undefined : (status as RecipientStatus)
  const recipients = useRecipients(campaignId, { status: filter, page, page_size: PAGE_SIZE }, live)
  useClampPage(recipients.data, setPage)

  const handleExport = async () => {
    setExporting(true)
    try {
      const blob = await downloadRecipientsReport(campaignId, { status: filter })
      downloadBlob(blob, `campanha_${campaignId}_destinatarios.csv`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Não foi possível exportar.')
    } finally {
      setExporting(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Select
          value={status}
          onValueChange={onStatusChange}
        >
          <SelectTrigger aria-label="Filtrar destinatários por status" className="w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todos os status</SelectItem>
            {Object.entries(RECIPIENT_STATUS_LABELS).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button variant="outline" disabled={exporting} onClick={() => void handleExport()}>
          <Download aria-hidden />
          Exportar CSV
        </Button>
      </div>

      {recipients.isPending && <ListSkeleton />}
      {recipients.isError && (
        <ListError error={recipients.error} onRetry={() => recipients.refetch()} />
      )}
      {recipients.data?.items.length === 0 && (
        <ListEmpty icon={Users} title="Nenhum destinatário encontrado" />
      )}
      {recipients.data && recipients.data.items.length > 0 && (
        <div className={recipients.isPlaceholderData ? 'opacity-60' : undefined}>
          <div className="rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Telefone</TableHead>
                  <TableHead>Nome</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Tentativas</TableHead>
                  <TableHead>Último erro</TableHead>
                  <TableHead>Horários</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {recipients.data.items.map((recipient) => (
                  <TableRow key={recipient.id}>
                    <TableCell className="font-mono text-xs">
                      {maskPhone(recipient.contact?.phone_e164 ?? recipient.raw_phone)}
                    </TableCell>
                    <TableCell className="font-medium">{recipient.contact?.name ?? '—'}</TableCell>
                    <TableCell>{RECIPIENT_STATUS_LABELS[recipient.status]}</TableCell>
                    <TableCell className="text-right tabular-nums">{recipient.attempts}</TableCell>
                    <TableCell className="max-w-72 whitespace-normal">
                      <RecipientError recipient={recipient} />
                    </TableCell>
                    <TableCell>
                      <RecipientTimes recipient={recipient} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={recipients.data.total}
            onPageChange={setPage}
          />
        </div>
      )}
    </div>
  )
}
