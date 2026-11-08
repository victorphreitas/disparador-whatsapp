import { CircleAlert, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'

import type { Estimate } from '@/api/campaigns'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { formatBRL, formatUSD } from '@/lib/format'

const CATEGORY_LABELS: Record<string, string> = {
  MARKETING: 'Marketing',
  UTILITY: 'Utilidade',
  AUTHENTICATION: 'Autenticação',
}

/** Só para exibir: as decisões usam os campos do backend. */
const usd = (value: string) => formatUSD(Number(value))

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  )
}

function BudgetRelation({ estimate, onAdjust }: { estimate: Estimate; onAdjust: () => void }) {
  const { budget_cap_usd: cap, budget_ok: ok, cost_usd_max: max } = estimate
  if (!ok) {
    return (
      <Alert variant="destructive">
        <CircleAlert aria-hidden />
        <AlertTitle>O custo passa do teto de orçamento</AlertTitle>
        <AlertDescription>
          <p>
            O custo máximo estimado é {usd(max)} e o teto é {cap ? usd(cap) : 'zero'}. A campanha não
            pode ser iniciada assim.
          </p>
          <Button variant="outline" size="sm" className="mt-2" onClick={onAdjust}>
            Ajustar o teto
          </Button>
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <p className="text-sm">
      {cap
        ? `O custo máximo estimado de ${usd(max)} cabe no teto de ${usd(cap)}.`
        : 'Esta campanha não tem teto de orçamento.'}
    </p>
  )
}

export function CostSummary({
  estimate,
  error,
  loading,
  skipped,
  onRetry,
  onAdjust,
}: {
  estimate: Estimate | undefined
  error: Error | null
  loading: boolean
  skipped: number
  onRetry: () => void
  onAdjust: () => void
}) {
  const limit = estimate?.messaging_limit
  return (
    <section aria-label="Estimativa de custo" className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Estimativa de custo</h2>
      {error && <ListError error={error} onRetry={onRetry} />}
      {!error && !estimate && loading && <ListSkeleton />}
      {!error && estimate && limit && (
        <>
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            <Fact label="Prontos para envio">{estimate.valid.toLocaleString('pt-BR')}</Fact>
            <Fact label="Não serão enviados">{skipped.toLocaleString('pt-BR')}</Fact>
            <Fact label="Entregas esperadas">
              {estimate.expected_delivered.toLocaleString('pt-BR')}
            </Fact>
            <Fact label="Custo esperado">
              {usd(estimate.cost_usd_expected)} ({formatBRL(Number(estimate.cost_brl_expected))})
            </Fact>
            <Fact label="Custo máximo">{usd(estimate.cost_usd_max)}</Fact>
            <Fact label="Teto de orçamento">
              {estimate.budget_cap_usd ? usd(estimate.budget_cap_usd) : 'Sem teto'}
            </Fact>
            <Fact label="Limite de 24 horas">
              {limit.available_now.toLocaleString('pt-BR')} de {limit.limit.toLocaleString('pt-BR')}{' '}
              disponíveis agora
            </Fact>
            <Fact label="Dias necessários">{limit.days_needed}</Fact>
          </dl>
          {Object.entries(estimate.by_category).length > 0 && (
            <ul className="text-xs text-muted-foreground">
              {Object.entries(estimate.by_category).map(([category, item]) => (
                <li key={category}>
                  {CATEGORY_LABELS[category] ?? category}: {item.count.toLocaleString('pt-BR')} a{' '}
                  {usd(item.unit_price_usd)} por entrega
                </li>
              ))}
            </ul>
          )}
          <BudgetRelation estimate={estimate} onAdjust={onAdjust} />
          {limit.days_needed > 1 && (
            <Alert>
              <TriangleAlert aria-hidden />
              <AlertTitle>O envio não cabe no limite de um dia</AlertTitle>
              <AlertDescription>
                Pelo limite de 24 horas, a campanha deve levar cerca de {limit.days_needed} dias.
              </AlertDescription>
            </Alert>
          )}
          {estimate.surcharge_note && (
            <p className="text-sm text-muted-foreground">{estimate.surcharge_note}</p>
          )}
          <p className="text-xs text-muted-foreground">
            Estimativa pela tabela de preços do sistema, não é o valor cobrado. O custo real só é
            conhecido depois do envio. Os mesmos preços estimados valem para o teto durante o envio.
          </p>
        </>
      )}
    </section>
  )
}
