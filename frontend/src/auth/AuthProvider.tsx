import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { api, setUnauthorizedHandler } from '@/api/client'

import { getToken, setToken } from './tokenStore'
import { AuthContext, type AuthContextValue, type AuthStatus, type Credentials } from './useAuth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [token, setTokenState] = useState(getToken)

  const applyToken = useCallback((next: string | null) => {
    setToken(next)
    setTokenState(next)
  }, [])

  // O token faz parte da chave para um usuário nunca ver, nem por um instante, os dados do anterior.
  const me = useQuery({
    queryKey: ['auth', 'me', token],
    queryFn: () => api.get('/auth/me'),
    enabled: token !== null,
  })

  const login = useCallback(
    async ({ email, password }: Credentials) => {
      const form = new URLSearchParams({ username: email, password })
      const { access_token } = await api.post('/auth/token', { form, auth: false })
      applyToken(access_token)
    },
    [applyToken],
  )

  const logout = useCallback(() => {
    applyToken(null)
    queryClient.clear()
  }, [applyToken, queryClient])

  useEffect(() => {
    setUnauthorizedHandler(() => {
      logout()
      toast.info('Sua sessão expirou. Entre novamente.')
    })
    return () => setUnauthorizedHandler(null)
  }, [logout])

  const { data: user, isError, refetch } = me

  const value = useMemo<AuthContextValue>(() => {
    let status: AuthStatus = 'loading'
    if (token === null) status = 'anonymous'
    else if (user) status = 'authenticated'
    else if (isError) status = 'error'

    return {
      status,
      user: token === null ? null : (user ?? null),
      login,
      logout,
      retry: () => void refetch(),
    }
  }, [token, user, isError, login, logout, refetch])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
