import { useHealth } from '@/api/useHealth'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { providerIdentity } from '@/lib/providerIdentity'

export function ProviderStatus() {
  const { data, isPending, isError } = useHealth()

  if (isPending) return <Skeleton className="h-6 w-28" />
  if (isError) return <Badge variant="destructive">API indisponível</Badge>

  const identity = providerIdentity(data.provider, data)
  return (
    <div className="flex items-center gap-1.5">
      <Badge variant="outline" className="font-mono tracking-wider">
        {identity.name}
      </Badge>
      {identity.badge && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              tabIndex={0}
              aria-label={`${identity.badge}: ${identity.help}`}
              className="sandbox-stripes rounded-sm bg-sandbox px-2 py-0.5 font-mono text-xs font-medium tracking-wider text-sandbox-foreground"
            >
              {identity.badge}
            </span>
          </TooltipTrigger>
          <TooltipContent>{identity.help}</TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}
