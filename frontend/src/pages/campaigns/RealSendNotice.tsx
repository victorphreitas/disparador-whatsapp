import { ShieldAlert } from 'lucide-react'

import type { Campaign } from '@/api/campaigns'
import { realSendBlocked, useSystemStatus } from '@/api/useSystemStatus'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'

const WAITING = new Set<Campaign['status']>(['draft', 'scheduled', 'running', 'paused'])

/**
 * Aviso da trava T11 (WA_REAL_SEND_ENABLED=false nos workers ativos), lido de /system/status.
 * Só informa: não muda o que o botão Iniciar faz. Simulação (mock) nunca mostra.
 */
export function RealSendNotice({ campaign }: { campaign: Pick<Campaign, 'status' | 'wa_provider'> }) {
  const status = useSystemStatus()
  const realSend = status.data?.real_send
  if (campaign.wa_provider === 'mock' || !WAITING.has(campaign.status) || !realSendBlocked(realSend)) {
    return null
  }
  return (
    <Alert className="mb-4 border-amber-300 bg-amber-50 text-amber-900">
      <ShieldAlert aria-hidden />
      <AlertTitle>Envio real automático desabilitado neste ambiente</AlertTitle>
      <AlertDescription>
        <p>
          Iniciar deixa a campanha em andamento, mas nenhuma mensagem sai sozinha: a trava de envio
          real está fechada nos workers. O envio só acontece pelo executor restrito da homologação.
        </p>
        {realSend?.warning && <p className="mt-1">{realSend.warning}</p>}
      </AlertDescription>
    </Alert>
  )
}
