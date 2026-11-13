import { FlaskConical } from 'lucide-react'
import type { ReactNode } from 'react'

import { type Funnel, useCampaignFunnel } from '@/api/campaigns'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Badge } from '@/components/ui/badge'
import { formatBRL, formatDateTime, formatPercent, formatUSD } from '@/lib/format'

const number = (value: number) => value.toLocaleString('pt-BR')

const BASE_LABELS: Record<string, string> = {
  eligible: 'das elegíveis',
  accepted: 'das aceitas',
  delivered: 'das entregues',
  replied: 'das respostas',
}

/** Taxa nula = denominador zero: mostra "—" com o motivo, nunca 0%. */
function rateText(rate: number | null, of: string): string {
  return rate === null ? `— (sem ${of.replace('das ', '')})` : `${formatPercent(rate)} ${of}`
}

interface StageRowProps {
  label: string
  count: number
  rate: number | null
  of: string
  extra?: ReactNode
}

function StageRow({ label, count, rate, of, extra }: StageRowProps) {
  const base = BASE_LABELS[of] ?? of
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b py-2 last:border-b-0">
      <dt className="text-sm">{label}</dt>
      <dd className="flex flex-wrap items-baseline gap-x-3 text-right">
        <span className="font-medium tabular-nums">{number(count)}</span>
        <span className="text-xs text-muted-foreground tabular-nums">{rateText(rate, base)}</span>
        {extra}
      </dd>
    </div>
  )
}

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-2 rounded-lg border bg-card p-4">
      <div>
        <h3 className="text-sm font-medium">{title}</h3>
        {description && <p className="text-xs text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  )
}

function Fact({ label, value, help }: { label: string; value: ReactNode; help?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <dt className="text-sm text-muted-foreground">
        {label}
        {help && <span className="block text-xs">{help}</span>}
      </dt>
      <dd className="font-medium tabular-nums">{value}</dd>
    </div>
  )
}

const usd = (value: string | null) => (value === null ? '—' : formatUSD(Number(value)))

function FunnelView({ funnel }: { funnel: Funnel }) {
  const { stages } = funnel
  return (
    <div className="space-y-4">
      {funnel.simulated && (
        <p className="flex items-center gap-2 rounded-md border border-dashed px-3 py-2 text-sm">
          <FlaskConical className="size-4 shrink-0" aria-hidden />
          <Badge variant="outline">Simulação</Badge>
          Números do provedor simulado: nenhum contato recebeu mensagens.
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Section
          title="Funil"
          description="Cada taxa diz sobre o que é calculada. Entregues contam só a entrega confirmada pelo webhook."
        >
          <dl>
            <Fact label="Elegíveis" value={number(funnel.eligible)} />
            <StageRow label="Aceitas pelo provedor" {...stages.accepted} />
            <StageRow label="Entregues (confirmadas)" {...stages.delivered} />
            <StageRow
              label="Responderam (confirmadas)"
              {...stages.replied}
              extra={
                <span className="text-xs text-muted-foreground tabular-nums">
                  {number(funnel.replies.confirmed_direct)} com citação ou botão ·{' '}
                  {number(funnel.replies.confirmed_by_user)} pela equipe
                </span>
              }
            />
            <StageRow
              label="Interesse"
              {...stages.interest}
              extra={
                <span className="text-xs text-muted-foreground tabular-nums">
                  {stages.interest.over_replied === null
                    ? '— das respostas'
                    : `${formatPercent(stages.interest.over_replied)} das respostas`}
                </span>
              }
            />
            <StageRow label="Rejeição" {...stages.rejection} />
            <StageRow label="Opt-out" {...stages.opt_out} />
            <StageRow label="Pediram fotos" {...stages.photos} />
            <StageRow label="Outro desfecho" {...stages.other} />
            <StageRow label="Respostas sem desfecho" {...stages.no_outcome} />
            <StageRow label="Sem resposta" {...stages.no_reply} />
          </dl>
        </Section>

        <div className="space-y-4">
          <Section title="Indicativo, fora da cadeia de conversão">
            <dl>
              <StageRow label="Leitura mínima (lida ou respondeu)" {...funnel.read_min} />
            </dl>
          </Section>

          <Section
            title="Respostas identificadas"
            description={`Por contato entregue, cada um contado uma vez. Inferidas: sem citação, única campanha enviada ao contato nas últimas ${funnel.replies.inferred_window_hours} h; indicam, mas não confirmam. Nenhuma resposta vira interesse sem desfecho.`}
          >
            <dl>
              <StageRow label="Confirmadas" {...funnel.replies.confirmed} />
              <StageRow label="Inferidas (sem citação)" {...funnel.replies.inferred} />
              <StageRow label="Total identificado (confirmadas + inferidas)" {...funnel.replies.identified} />
              <Fact
                label="Ambíguas, aguardando revisão"
                help="Mais de uma campanha possível ou outra mensagem nossa no meio: confirme na Inbox"
                value={`${number(funnel.replies.ambiguous.messages)} (${number(funnel.replies.ambiguous.contacts)} contatos)`}
              />
              <StageRow label="Reagiram" {...funnel.replies.reacted} />
            </dl>
          </Section>

          <Section
            title="Fora das taxas"
            description="Contados à parte para nada ficar escondido, sem entrar em nenhum numerador ou denominador."
          >
            <dl>
              <Fact
                label="Entrega inferida"
                help={`${number(funnel.delivery_inferred.replies)} respostas de mensagens sem confirmação de entrega`}
                value={number(funnel.delivery_inferred.count)}
              />
              <Fact
                label="Respostas possivelmente relacionadas"
                help={`Sem citação, mais de ${funnel.replies.inferred_window_hours} h depois do envio, na janela de atribuição`}
                value={number(funnel.weakly_related_replies.count)}
              />
              <Fact
                label="Conflitos de evidência, aguardando revisão"
                help="Botão ou citação que não confere com o envio"
                value={number(funnel.needs_review.count)}
              />
            </dl>
          </Section>

          <Section title="Sem entrega confirmada">
            <dl>
              <Fact label="Aceitas, aguardando webhook" value={number(funnel.not_delivered.pending)} />
              <Fact label="Aceitas e falharam depois" value={number(funnel.not_delivered.failed)} />
              <Fact label="Reagendadas" value={number(funnel.not_delivered.rescheduled)} />
              <Fact label="Recusadas pelo provedor" value={number(funnel.not_accepted.failed)} />
              <Fact
                label="Resultado desconhecido"
                help="O provedor pode ter aceitado; nunca reenviadas automaticamente"
                value={number(funnel.not_accepted.unknown)}
              />
              <Fact label="Ainda na fila" value={number(funnel.not_accepted.waiting)} />
              <Fact label="Canceladas antes do envio" value={number(funnel.not_accepted.cancelled)} />
              <Fact
                label="Prazo final encerrado"
                help="Não saíram porque o prazo final da campanha venceu; inclui adiadas (131049) que perderiam o prazo"
                value={number(funnel.not_accepted.expired + funnel.not_delivered.expired)}
              />
            </dl>
          </Section>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Vendas registradas manualmente" description="Fora do funil técnico.">
          <dl>
            <Fact label="Vendas" value={number(funnel.manual_sales.count)} />
            <Fact label="Valor" value={formatBRL(Number(funnel.manual_sales.value_brl))} />
          </dl>
        </Section>

        <Section title="Custo" description={funnel.cost.estimated_label}>
          <dl>
            <Fact label="Custo estimado das entregues" value={usd(funnel.cost.estimated)} />
            <Fact label="Estimado por entregue" value={usd(funnel.cost.per_delivered)} />
            <Fact label="Estimado por resposta" value={usd(funnel.cost.per_reply)} />
            <Fact label="Estimado por interessado" value={usd(funnel.cost.per_interest)} />
            <Fact
              label="Custo real"
              help="Aguardando a confirmação da moeda e da fatura do provedor"
              value="Indisponível"
            />
          </dl>
        </Section>
      </div>

      <p className="text-xs text-muted-foreground">Atualizado em {formatDateTime(funnel.as_of)}.</p>
    </div>
  )
}

export function FunnelTab({ campaignId, live }: { campaignId: number; live: boolean }) {
  const funnel = useCampaignFunnel(campaignId, live)
  if (funnel.isPending) return <ListSkeleton />
  if (funnel.isError) return <ListError error={funnel.error} onRetry={() => funnel.refetch()} />
  return <FunnelView funnel={funnel.data} />
}
