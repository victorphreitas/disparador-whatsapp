import { useHealth } from '@/api/useHealth'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

export function ProviderStatus() {
  const { data, isPending, isError } = useHealth()

  if (isPending) return <Skeleton className="h-6 w-28" />
  if (isError) return <Badge variant="destructive">API indisponível</Badge>

  return (
    <div className="flex items-center gap-1.5">
      <Badge variant="outline" className="font-mono tracking-wider uppercase">
        {data.provider}
      </Badge>
      {data.sandbox && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              tabIndex={0}
              className="sandbox-stripes rounded-sm bg-sandbox px-2 py-0.5 font-mono text-xs font-medium tracking-wider text-sandbox-foreground"
            >
              SANDBOX
            </span>
          </TooltipTrigger>
          <TooltipContent>Nenhuma mensagem real sai para clientes.</TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}
