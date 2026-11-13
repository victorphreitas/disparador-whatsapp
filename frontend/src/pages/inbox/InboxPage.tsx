import { cn } from 'cn'
import { ChevronUp, Inbox, MessageSquare, Search } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { ApiError } from '@/api/client'
import {
  type AttributionCampaign,
  type AttributionReview,
  type Conversation,
  type InboxMessage,
  type MessageAttribution,
  useConversationMessages,
  useConversations,
  useReviewAttribution,
} from '@/api/conversations'
import { INBOX_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import { PageHeader } from '@/components/PageHeader'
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
import { useClampPage } from '@/hooks/useClampPage'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { formatDateTime, formatTime, maskPhone } from '@/lib/format'

const PAGE_SIZE = 30
const ALL = 'all'

const TYPE_LABELS: Record<string, string> = {
  image: 'Imagem',
  video: 'Vídeo',
  audio: 'Áudio',
  document: 'Documento',
  sticker: 'Figurinha',
  location: 'Localização',
  template: 'Template',
}

const ORIGIN_LABELS: Record<string, string> = {
  history: 'Histórico',
  app_echo: 'Enviada pelo app',
  mock: 'Simulação',
}

const STATUS_LABELS: Record<string, string> = {
  pending: 'Aceita pela API',
  sent: 'Enviada',
  delivered: 'Entregue',
  read: 'Lida',
  failed: 'Falhou',
  deleted: 'Apagada',
}

function contactLabel(conversation: Conversation): string {
  return conversation.contact.name ?? maskPhone(conversation.contact.phone_e164)
}

function messageText(body: string | null | undefined, type: string): string {
  if (type === 'reaction') return body ? `Reagiu com ${body}` : '[Reação removida]'
  if (body) return body
  return TYPE_LABELS[type] ? `[${TYPE_LABELS[type]}]` : '[Mensagem sem texto]'
}

function ConversationList({
  conversations,
  selectedId,
  onSelect,
}: {
  conversations: Conversation[]
  selectedId: number | null
  onSelect: (id: number) => void
}) {
  return (
    <ul aria-label="Conversas" className="divide-y rounded-lg border bg-card">
      {conversations.map((conversation) => {
        const last = conversation.last_message
        const selected = conversation.id === selectedId
        return (
          <li key={conversation.id}>
            <button
              type="button"
              aria-current={selected ? 'true' : undefined}
              onClick={() => onSelect(conversation.id)}
              className={cn(
                'flex w-full flex-col gap-1 px-4 py-3 text-left transition-colors hover:bg-muted/60',
                selected && 'bg-muted',
              )}
            >
              <span className="flex items-center justify-between gap-2">
                <span className="truncate font-medium">{contactLabel(conversation)}</span>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {formatDateTime(conversation.last_message_at)}
                </span>
              </span>
              <span className="flex items-center gap-2 text-sm text-muted-foreground">
                <span className="min-w-0 flex-1 truncate">
                  {last
                    ? `${last.direction === 'out' ? 'Você: ' : ''}${messageText(last.preview, last.type)}`
                    : 'Sem mensagens'}
                </span>
                {conversation.window_open && (
                  <Badge className="shrink-0 bg-emerald-100 text-emerald-900">Janela aberta</Badge>
                )}
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

const campaignLabel = (campaign: AttributionCampaign | null | undefined) =>
  campaign ? `«${campaign.campaign_name}»` : 'da campanha'

/** Texto da atribuição. Confirmação (prova ou decisão da equipe) nunca se confunde com sugestão. */
function attributionText(attribution: MessageAttribution): string {
  const campaign = campaignLabel(attribution.campaign)
  switch (attribution.state) {
    case 'confirmed':
      return `Resposta confirmada à campanha ${campaign}`
    case 'reaction':
      return `Reação à mensagem da campanha ${campaign}`
    case 'confirmed_by_user':
      return `Resposta à campanha ${campaign}, confirmada pela equipe`
    case 'inferred':
      return `Possível resposta à campanha ${campaign} (sem citação; única campanha nas últimas 24 h)`
    case 'possible':
      if (!attribution.campaign && attribution.candidates.length > 1)
        return 'Talvez relacionada a uma das campanhas abaixo (sem citação; mais de 24 h depois dos envios)'
      if (!attribution.source)
        return `Talvez relacionada à campanha ${campaign} (sem citação; classificada pela regra anterior)`
      return `Talvez relacionada à campanha ${campaign} (sem citação; mais de 24 h depois do envio)`
    case 'ambiguous':
      return 'Resposta ambígua: aguardando revisão'
    case 'conflict':
      return 'Evidências divergentes: aguardando revisão'
    case 'rejected':
      return 'A equipe marcou que não é resposta a uma campanha'
  }
}

function AttributionNote({ message, attribution }: { message: InboxMessage; attribution: MessageAttribution }) {
  const canReview = useHasRole(INBOX_ROLES) && attribution.reviewable
  const review = useReviewAttribution()
  const confirmed = ['confirmed', 'reaction', 'confirmed_by_user'].includes(attribution.state)
  const pending = ['ambiguous', 'conflict'].includes(attribution.state)

  const decide = (body: AttributionReview, done: string) =>
    review.mutate(
      { messageId: message.id, body },
      {
        onSuccess: () => toast.success(done),
        onError: (err) =>
          toast.error(err instanceof ApiError ? err.message : 'Não foi possível revisar a atribuição.'),
      },
    )

  return (
    <div
      data-attribution={attribution.state}
      className={cn(
        'mt-2 rounded border px-2 py-1 text-xs',
        confirmed && 'border-emerald-300 bg-emerald-50 text-emerald-900',
        pending && 'border-amber-300 bg-amber-50 text-amber-900',
        !confirmed && !pending && 'border-slate-200 bg-slate-50 text-slate-700',
      )}
    >
      <p>{attributionText(attribution)}</p>
      {canReview && (
        <div className="mt-1 flex flex-wrap gap-1">
          {!attribution.campaign && attribution.candidates.length > 0 ? (
            attribution.candidates.map((candidate) => (
              <Button
                key={candidate.campaign_recipient_id}
                size="sm"
                variant="outline"
                disabled={review.isPending}
                onClick={() =>
                  decide(
                    { decision: 'confirm', campaign_recipient_id: candidate.campaign_recipient_id },
                    `Resposta vinculada à campanha ${campaignLabel(candidate)}.`,
                  )
                }
              >
                É resposta a {campaignLabel(candidate)}
              </Button>
            ))
          ) : (
            <Button
              size="sm"
              variant="outline"
              disabled={review.isPending}
              onClick={() =>
                decide(
                  { decision: 'confirm', campaign_recipient_id: attribution.campaign?.campaign_recipient_id },
                  `Resposta confirmada à campanha ${campaignLabel(attribution.campaign)}.`,
                )
              }
            >
              Confirmar resposta
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            disabled={review.isPending}
            onClick={() => decide({ decision: 'reject' }, 'Marcada como não relacionada à campanha.')}
          >
            Não é resposta
          </Button>
        </div>
      )}
    </div>
  )
}

function MessageBubble({ message }: { message: InboxMessage }) {
  const outbound = message.direction === 'out'
  const unknown = message.direction === 'unknown'
  const origin = ORIGIN_LABELS[message.origin]
  return (
    <li
      data-direction={message.direction}
      className={cn('flex', outbound ? 'justify-end' : 'justify-start', unknown && 'justify-center')}
    >
      <div
        className={cn(
          'max-w-[75%] rounded-lg px-3 py-2 text-sm text-wa-ink shadow-sm',
          outbound ? 'bg-wa-bubble' : 'bg-white',
          unknown && 'border border-dashed border-amber-400 bg-amber-50',
        )}
      >
        <p className="sr-only">
          {outbound ? 'Enviada' : unknown ? 'Direção desconhecida' : 'Recebida'}
        </p>
        <p className="break-words whitespace-pre-wrap">{messageText(message.body, message.type)}</p>
        {message.attribution && <AttributionNote message={message} attribution={message.attribution} />}
        <p className="mt-1 flex flex-wrap items-center justify-end gap-x-2 text-[11px] text-wa-meta">
          {origin && <span>{origin}</span>}
          {message.needs_review && !message.attribution && <span>Em revisão</span>}
          {outbound && message.status && <span>{STATUS_LABELS[message.status] ?? message.status}</span>}
          <span>{message.wa_timestamp ? formatTime(message.wa_timestamp) : '—'}</span>
        </p>
      </div>
    </li>
  )
}

function ConversationPane({ conversation }: { conversation: Conversation }) {
  const [page, setPage] = useState(1)
  const messages = useConversationMessages(conversation.id, page)
  const data = messages.data
  const hasOlder = data ? data.page * data.page_size < data.total : false

  return (
    <section aria-label={`Conversa com ${contactLabel(conversation)}`} className="flex min-h-0 flex-col">
      <header className="flex items-center justify-between gap-3 border-b px-4 py-3">
        <div>
          <h2 className="font-medium">{contactLabel(conversation)}</h2>
          <p className="font-mono text-xs text-muted-foreground">
            {maskPhone(conversation.contact.phone_e164)}
          </p>
        </div>
        <p className="text-right text-xs text-muted-foreground">
          {conversation.window_open
            ? `Janela de 24 h aberta até ${formatDateTime(conversation.window_expires_at)}`
            : 'Janela de 24 h fechada: só template aprovado'}
        </p>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto bg-wa-wallpaper p-4">
        {messages.isPending ? (
          <ListSkeleton rows={4} />
        ) : messages.isError ? (
          <ListError error={messages.error} onRetry={() => void messages.refetch()} />
        ) : data.items.length === 0 ? (
          <ListEmpty icon={MessageSquare} title="Nenhuma mensagem nesta conversa" />
        ) : (
          <>
            {hasOlder && (
              <div className="mb-3 text-center">
                <Button variant="outline" size="sm" onClick={() => setPage((p) => p + 1)}>
                  <ChevronUp aria-hidden />
                  Mensagens anteriores
                </Button>
              </div>
            )}
            {page > 1 && (
              <div className="mb-3 text-center">
                <Button variant="ghost" size="sm" onClick={() => setPage(1)}>
                  Voltar às mais recentes
                </Button>
              </div>
            )}
            {/* A API manda as mais recentes primeiro; a leitura é de cima (antigas) para baixo. */}
            <ol aria-label="Mensagens" className="space-y-2">
              {[...data.items].reverse().map((message) => (
                <MessageBubble key={message.id} message={message} />
              ))}
            </ol>
          </>
        )}
      </div>
    </section>
  )
}

export function InboxPage() {
  const [params, setParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const [windowFilter, setWindowFilter] = useState(ALL)
  const [page, setPage] = useState(1)
  const q = useDebouncedValue(search).trim()

  const conversations = useConversations({
    q: q || undefined,
    window_open: windowFilter === ALL ? undefined : windowFilter === 'open',
    page,
    page_size: PAGE_SIZE,
  })
  useClampPage(conversations.data, setPage)

  const selectedParam = Number(params.get('conversa'))
  const items = conversations.data?.items ?? []
  const selected = items.find((c) => c.id === selectedParam) ?? null

  const select = (id: number) => setParams({ conversa: String(id) })

  return (
    <>
      <PageHeader title="Inbox" description="Respostas dos clientes e janela de 24 horas." />
      <div className="rise mt-6 flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-xs">
          <Search
            className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            aria-label="Buscar conversa por nome ou telefone"
            placeholder="Nome ou telefone"
            className="pl-8"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(1)
            }}
          />
        </div>
        <Select
          value={windowFilter}
          onValueChange={(value) => {
            setWindowFilter(value)
            setPage(1)
          }}
        >
          <SelectTrigger aria-label="Filtrar pela janela de 24 h" className="w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todas as conversas</SelectItem>
            <SelectItem value="open">Janela aberta</SelectItem>
            <SelectItem value="closed">Janela fechada</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(18rem,24rem)_1fr]">
        <div>
          {conversations.isPending ? (
            <ListSkeleton />
          ) : conversations.isError ? (
            <ListError error={conversations.error} onRetry={() => void conversations.refetch()} />
          ) : items.length === 0 ? (
            <ListEmpty
              icon={Inbox}
              title={q || windowFilter !== ALL ? 'Nenhuma conversa com esse filtro' : 'Nenhuma conversa ainda'}
              description="As mensagens recebidas pelo WhatsApp aparecem aqui depois de processadas."
            />
          ) : (
            <>
              <ConversationList conversations={items} selectedId={selected?.id ?? null} onSelect={select} />
              <Pagination
                page={page}
                pageSize={PAGE_SIZE}
                total={conversations.data.total}
                onPageChange={setPage}
              />
            </>
          )}
        </div>
        <div className="flex h-[70vh] min-h-96 flex-col overflow-hidden rounded-lg border bg-card">
          {selected ? (
            <ConversationPane key={selected.id} conversation={selected} />
          ) : (
            <div className="grid flex-1 place-items-center p-6 text-sm text-muted-foreground">
              Selecione uma conversa para ver as mensagens.
            </div>
          )}
        </div>
      </div>
    </>
  )
}
