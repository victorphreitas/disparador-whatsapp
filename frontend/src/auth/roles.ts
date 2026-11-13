import type { components } from '@/api/schema'

export type User = components['schemas']['UserOut']
export type UserRole = User['role']

export const ROLE_LABELS: Record<UserRole, string> = {
  admin: 'Administrador',
  analyst: 'Analista',
  operator: 'Operador',
}

/** Quem altera dados: analista para cima. */
export const ANALYST_ROLES: readonly UserRole[] = ['analyst']
export const ADMIN_ROLES: readonly UserRole[] = ['admin']
/** Inbox e desfechos (inclui a revisão da atribuição de respostas): operador para cima. */
export const INBOX_ROLES: readonly UserRole[] = ['analyst', 'operator']

/** Mesma regra do backend: admin sempre passa. */
export function hasRole(role: UserRole, allowed?: readonly UserRole[]): boolean {
  return !allowed || role === 'admin' || allowed.includes(role)
}
