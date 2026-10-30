import { CircleCheck } from 'lucide-react'

import { useCampaignFailures } from '@/api/campaigns'
import { ListEmpty, ListError, ListSkeleton } from '@/components/ListStates'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

export function FailuresTab({ campaignId, live }: { campaignId: number; live: boolean }) {
  const failures = useCampaignFailures(campaignId, live)

  if (failures.isPending) return <ListSkeleton />
  if (failures.isError) {
    return <ListError error={failures.error} onRetry={() => failures.refetch()} />
  }
  if (failures.data.length === 0) {
    return <ListEmpty icon={CircleCheck} title="Nenhuma falha nesta campanha" />
  }

  return (
    <div className="rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Código</TableHead>
            <TableHead className="text-right">Contagem</TableHead>
            <TableHead>Significado</TableHead>
            <TableHead>Ação recomendada</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {failures.data.map((group) => (
            <TableRow key={group.code ?? 'sem-codigo'}>
              <TableCell className="font-mono text-xs">{group.code ?? '—'}</TableCell>
              <TableCell className="text-right font-medium tabular-nums">
                {group.count.toLocaleString('pt-BR')}
              </TableCell>
              <TableCell className="whitespace-normal">{group.title_pt}</TableCell>
              <TableCell className="whitespace-normal text-muted-foreground">
                {group.recommended_action_pt}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
