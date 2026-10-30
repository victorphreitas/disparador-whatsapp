import { useQuery } from '@tanstack/react-query'

import { api } from './client'

const HEALTH_REFRESH_MS = 60_000

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: () => api.get('/health', { auth: false }),
    refetchInterval: HEALTH_REFRESH_MS,
  })
}
