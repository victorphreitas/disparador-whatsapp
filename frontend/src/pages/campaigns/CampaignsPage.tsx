import { Megaphone, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { type Campaign, type CampaignStatus, useCampaigns } from '@/api/campaigns'
import { ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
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
import { formatDateTime, formatPercent } from '@/lib/format'

import { summarizeProgress } from './campaignProgress'
import { CampaignStatusBadge } from './CampaignStatusBadge'
import { CAMPAIGN_STATUS_BADGES } from './labels'

const PAGE_SIZE = 50
const ALL = 'all'

function CampaignRow({ campaign }: { campaign: Campaign }) {
  const { valid, sent, failed, percent } = summarizeProgress(campaign.counts ?? {})
  return (
    <TableRow>
      <TableCell className="max-w-72 truncate font-medium">
        <Link to={`/campanhas/${campaign.id}`} className="rounded-sm hover:underline">
          {campaign.name}
        </Link>
      </TableCell>
      <TableCell>
        <CampaignStatusBadge status={campaign.status} />
      </TableCell>
      <TableCell className="text-muted-foreground">{formatDateTime(campaign.created_at)}</TableCell>
      <TableCell className="text-right tabular-nums">{valid.toLocaleString('pt-BR')}</TableCell>
      <TableCell className="text-right tabular-nums">{sent.toLocaleString('pt-BR')}</TableCell>
      <TableCell className="text-right tabular-nums">{failed.toLocaleString('pt-BR')}</TableCell>
      <TableCell>
        <div className="flex items-center gap-2">
          <Progress value={percent} aria-hidden className="w-24" />
          <span className="text-xs tabular-nums">{formatPercent(percent / 100)}</span>
        </div>
      </TableCell>
    </TableRow>
  )
}

export function CampaignsPage() {
  const [status, setStatus] = useState(ALL)
  const [page, setPage] = useState(1)
  const canCreate = useHasRole(ANALYST_ROLES)
  const campaigns = useCampaigns({
    status: status === ALL ? undefined : (status as CampaignStatus),
    page,
    page_size: PAGE_SIZE,
  })
  useClampPage(campaigns.data, setPage)

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeader
          title="Campanhas"
          description="Acompanhe os disparos e o progresso de cada envio."
        />
        {canCreate && (
          <Button asChild>
            <Link to="/campanhas/nova">
              <Plus aria-hidden />
              Nova campanha
            </Link>
          </Button>
        )}
      </div>

      <div className="rise mt-6 space-y-3" style={{ animationDelay: '80ms' }}>
        <Select
          value={status}
          onValueChange={(value) => {
            setStatus(value)
            setPage(1)
          }}
        >
          <SelectTrigger aria-label="Filtrar por status" className="w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todos os status</SelectItem>
            {Object.entries(CAMPAIGN_STATUS_BADGES).map(([value, { label }]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        {campaigns.isPending && <ListSkeleton />}
        {campaigns.isError && (
          <ListError error={campaigns.error} onRetry={() => campaigns.refetch()} />
        )}
        {campaigns.data?.items.length === 0 && (
          <ListEmpty
            icon={Megaphone}
            title={status === ALL ? 'Nenhuma campanha ainda' : 'Nenhuma campanha com este status'}
            description={status === ALL && canCreate ? 'Crie a primeira a partir de um CSV.' : undefined}
          />
        )}
        {campaigns.data && campaigns.data.items.length > 0 && (
          <div className={campaigns.isPlaceholderData ? 'opacity-60' : undefined}>
            <div className="rounded-lg border bg-card">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Nome</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Criada em</TableHead>
                    <TableHead className="text-right">Válidos</TableHead>
                    <TableHead className="text-right">Enviados</TableHead>
                    <TableHead className="text-right">Falhas</TableHead>
                    <TableHead>Progresso</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {campaigns.data.items.map((campaign) => (
                    <CampaignRow key={campaign.id} campaign={campaign} />
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pagination
              page={page}
              pageSize={PAGE_SIZE}
              total={campaigns.data.total}
              onPageChange={setPage}
            />
          </div>
        )}
      </div>
    </>
  )
}
