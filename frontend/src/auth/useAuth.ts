import { createContext, useContext } from 'react'

import { hasRole, type User, type UserRole } from './roles'

export interface Credentials {
  email: string
  password: string
}

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated' | 'error'

export interface AuthContextValue {
  status: AuthStatus
  user: User | null
  login: (credentials: Credentials) => Promise<void>
  logout: () => void
  retry: () => void
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth precisa estar dentro de <AuthProvider>')
  return context
}

/** Esconde ações na tela; quem decide de verdade é o backend. */
export function useHasRole(roles: readonly UserRole[]): boolean {
  const { user } = useAuth()
  return user !== null && hasRole(user.role, roles)
}
