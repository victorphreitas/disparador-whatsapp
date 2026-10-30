import { MutationCache, QueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { ApiError } from '@/api/client'

const MAX_RETRIES = 2

function isClientError(error: unknown): boolean {
  return error instanceof ApiError && error.status >= 400 && error.status < 500
}

/**
 * Queries mostram o erro na própria tela. Mutations viram toast, exceto com `meta: { silent: true }`
 * (quando a tela trata o erro) e no 401, que já leva ao login.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        retry: (failureCount, error) => !isClientError(error) && failureCount < MAX_RETRIES,
      },
    },
    mutationCache: new MutationCache({
      onError: (error, _variables, _context, mutation) => {
        if (mutation.meta?.silent) return
        if (error instanceof ApiError && error.status === 401) return
        toast.error(error.message)
      },
    }),
  })
}
