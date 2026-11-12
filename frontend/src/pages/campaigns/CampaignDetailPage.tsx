import { ArrowLeft, CircleAlert } from 'lucide-react'
import { type ReactNode, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link, useParams } from 'react-router-dom'

import { type Campaign, isLiveStatus, useLiveCampaign } from '@/api/campaigns'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { PageHeader } from '@/components/PageHeader'
import { useHealth } from '@/api/useHealth'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { formatDateTime } from '@/lib/format'
import { providerIdentity } from '@/lib/providerIdentity'

import { CampaignActions } from './CampaignActions'
import { CampaignConfig } from './CampaignConfig'
import { CampaignProgress } from './CampaignProgress'
import { CampaignStatusBadge } from './CampaignStatusBadge'
import { FailuresTab } from './FailuresTab'
import { FunnelTab } from './FunnelTab'
import { ALL_RECIPIENT_STATUSES } from './labels'
import { RealSendNotice } from './RealSendNotice'
import { RecipientsTab } from './RecipientsTab'

function approval({ approved_by_name: name, approved_at: at, approved_by: id }: Campaign): string {
  if (id === null) return 'Ainda não aprovada'
  return `${name ?? `Usuário #${id}`} em ${formatDateTime(at)}`
}

function ProviderFact({ provider }: { provider: string }) {
  const health = useHealth()
  const identity = providerIdentity(provider, health.data)
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {identity.name}
      {identity.badge && (
        <Badge variant="outline" title={identity.help}>
          {identity.badge}
        </Badge>
      )}
      <span className="sr-only">{identity.help}</span>
    </span>
  )
}

function CampaignFacts({ campaign }: { campaign: Campaign }) {
  const facts: { label: string; value: ReactNode }[] = [
    { label: 'Provedor', value: <ProviderFact provider={campaign.wa_provider} /> },
    { label: 'Aprovada por', value: approval(campaign) },
  ]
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
  const [tab, setTab] = useState('recipients')
  const [recipientStatus, setRecipientStatus] = useState<string>(ALL_RECIPIENT_STATUSES)
  const recipientsPanel = useRef<HTMLDivElement>(null)

  const showDeferred = () => {
    // Aplica aba e filtro antes de mover o foco, para o leitor de tela já anunciar a lista filtrada.
    flushSync(() => {
      setTab('recipients')
      setRecipientStatus('deferred')
    })
    recipientsPanel.current?.focus()
    recipientsPanel.current?.scrollIntoView?.({ block: 'start' })
  }

  return (
    <>
      {campaign.status === 'paused' && campaign.pause_reason && (
        <Alert variant="destructive" className="mb-4">
          <CircleAlert aria-hidden />
          <AlertTitle>Campanha pausada</AlertTitle>
          <AlertDescription>{campaign.pause_reason}</AlertDescription>
        </Alert>
      )}

      <RealSendNotice campaign={campaign} />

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
        <CampaignProgress campaign={campaign} onShowDeferred={showDeferred} />
        <CampaignConfig campaign={campaign} />
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="recipients">Destinatários</TabsTrigger>
            <TabsTrigger value="failures">Falhas</TabsTrigger>
            <TabsTrigger value="funnel">Funil</TabsTrigger>
          </TabsList>
          <TabsContent value="recipients" className="pt-3" ref={recipientsPanel}>
            <RecipientsTab
              campaignId={campaign.id}
              live={live}
              status={recipientStatus}
              onStatusChange={setRecipientStatus}
            />
          </TabsContent>
          <TabsContent value="failures" className="pt-3">
            <FailuresTab campaignId={campaign.id} live={live} />
          </TabsContent>
          <TabsContent value="funnel" className="pt-3">
            <FunnelTab campaignId={campaign.id} live={live} />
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
