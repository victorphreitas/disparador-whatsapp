import { CircleAlert } from 'lucide-react'
import { useMemo } from 'react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import type { CsvContents } from '@/lib/csv'

import { OPT_IN_LIMITS, OPT_IN_TEXTS, summarizeOptIn } from '../optIn'

export function OptInSample({ csv, column }: { csv: CsvContents; column: string | null }) {
  const summary = useMemo(
    () => summarizeOptIn(csv.headers, csv.allRows, column),
    [csv.headers, csv.allRows, column],
  )

  return (
    <section aria-label="Como o opt-in foi entendido" className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-medium">Como o opt-in foi entendido</h2>
      {column === null && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertTitle>Nenhuma coluna de opt-in escolhida</AlertTitle>
          <AlertDescription>
            Todas as linhas ficam como "Sem informação no arquivo". Só pode receber quem já tiver
            opt-in registrado no cadastro.
          </AlertDescription>
        </Alert>
      )}
      <ul className="space-y-3">
        {summary.groups.map(({ category, count, examples }) => (
          <li key={category} className="text-sm">
            <p className="flex items-baseline justify-between gap-3">
              <span className="font-medium">{OPT_IN_TEXTS[category].label}</span>
              <span className="tabular-nums">{count.toLocaleString('pt-BR')}</span>
            </p>
            <p className="text-xs text-muted-foreground">{OPT_IN_TEXTS[category].effect}</p>
            {examples.length > 0 && (
              <p className="text-xs text-muted-foreground">Exemplos: {examples.join(', ')}</p>
            )}
          </li>
        ))}
      </ul>
      <div className="border-t pt-2 text-xs text-muted-foreground">
        <p className="font-medium text-foreground">Estimativa pelo arquivo, não a decisão final</p>
        <p>Esta prévia não considera necessariamente:</p>
        <ul className="list-disc pl-4">
          {OPT_IN_LIMITS.map((limit) => (
            <li key={limit}>{limit}</li>
          ))}
        </ul>
        <p className="mt-1">A decisão definitiva vem da validação da API.</p>
      </div>
    </section>
  )
}
