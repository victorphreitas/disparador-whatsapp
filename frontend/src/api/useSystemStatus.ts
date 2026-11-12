import { useQuery } from '@tanstack/react-query'

import { api } from './client'
import type { components } from './schema'

export type RealSendStatus = components['schemas']['RealSendOut']

const SYSTEM_STATUS_REFRESH_MS = 30_000

/** Estado global de GET /system/status. Só leitura; falha (403, rede) não repete: quem usa trata como "sem dado". */
export function useSystemStatus() {
  return useQuery({
    queryKey: ['system-status'],
    queryFn: () => api.get('/system/status'),
    refetchInterval: SYSTEM_STATUS_REFRESH_MS,
    retry: false,
  })
}

/** Trava T11 fechada em TODOS os workers ativos: nenhuma mensagem real sai pelo envio automático. */
export function realSendBlocked(realSend: RealSendStatus | undefined): boolean {
  if (!realSend) return false
  const { active, allowed, blocked } = realSend.workers
  return active > 0 && allowed === 0 && blocked > 0
}
