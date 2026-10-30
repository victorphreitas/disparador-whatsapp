import { ArrowLeft, CircleAlert } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import { type Campaign, isLiveStatus, useLiveCampaign } from '@/api/campaigns'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { PageHeader } from '@/components/PageHeader'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { formatDateTime } from '@/lib/format'

import { CampaignActions } from './CampaignActions'
import { CampaignProgress } from './CampaignProgress'
import { CampaignStatusBadge } from './CampaignStatusBadge'
import { FailuresTab } from './FailuresTab'
import { RecipientsTab } from './RecipientsTab'

const SYSTEM_DEFAULT = 'Padrão do sistema'

function sendWindow({ send_window_start: start, send_window_end: end }: Campaign): string {
  return start && end ? `${start.slice(0, 5)} às ${end.slice(0, 5)}` : SYSTEM_DEFAULT
}

function sendRate({ rate_per_second: rate }: Campaign): string {
  return rate ? `${Number(rate).toLocaleString('pt-BR')} msgs/s` : SYSTEM_DEFAULT
}

function approval({ approved_by_name: name, approved_at: at, approved_by: id }: Campaign): string {
  if (id === null) return 'Ainda não aprovada'
  return `${name ?? `Usuário #${id}`} em ${formatDateTime(at)}`
}

function CampaignFacts({ campaign }: { campaign: Campaign }) {
  const facts = [
    { label: 'Provedor', value: campaign.wa_provider },
    { label: 'Aprovada por', value: approval(campaign) },
    { label: 'Janela de envio', value: sendWindow(campaign) },
    { label: 'Ritmo', value: sendRate(campaign) },
  ]
  if (campaign.scheduled_at) {
    facts.push({ label: 'Agendada para', value: formatDateTime(campaign.scheduled_at) })
  }
  return (
    <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-sm">
      {facts.map(({ label, value }) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function CampaignDetail({ campaign }: { campaign: Campaign }) {
  const live = isLiveStatus(campaign.status)

  return (
    <>
      {campaign.status === 'paused' && campaign.pause_reason && (
        <Alert variant="destructive" className="mb-4">
          <CircleAlert aria-hidden />
          <AlertTitle>Campanha pausada</AlertTitle>
          <AlertDescription>{campaign.pause_reason}</AlertDescription>
        </Alert>
      )}

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <PageHeader title={campaign.name} description={campaign.description ?? undefined} />
          <div className="mt-2">
            <CampaignStatusBadge status={campaign.status} />
          </div>
        </div>
        <CampaignActions campaign={campaign} />
      </div>
      <CampaignFacts campaign={campaign} />

      <div className="mt-6 space-y-6">
        <CampaignProgress counts={campaign.counts ?? {}} />
        <Tabs defaultValue="recipients">
          <TabsList>
            <TabsTrigger value="recipients">Destinatários</TabsTrigger>
            <TabsTrigger value="failures">Falhas</TabsTrigger>
            <TabsTrigger value="funnel">Funil</TabsTrigger>
          </TabsList>
          <TabsContent value="recipients" className="pt-3">
            <RecipientsTab campaignId={campaign.id} live={live} />
          </TabsContent>
          <TabsContent value="failures" className="pt-3">
            <FailuresTab campaignId={campaign.id} live={live} />
          </TabsContent>
          <TabsContent value="funnel" className="pt-3">
            <div className="grid h-40 place-items-center rounded-lg border border-dashed border-input text-sm text-muted-foreground">
              Disponível após o webhook (F05).
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}

export function CampaignDetailPage() {
  const campaignId = Number(useParams().id)
  const campaign = useLiveCampaign(campaignId)

  return (
    <>
      <Link
        to="/campanhas"
        className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" aria-hidden />
        Campanhas
      </Link>
      {campaign.isPending && <ListSkeleton />}
      {campaign.isError && <ListError error={campaign.error} onRetry={() => campaign.refetch()} />}
      {campaign.data && <CampaignDetail campaign={campaign.data} />}
    </>
  )
}
