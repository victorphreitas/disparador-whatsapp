import {
  FileText,
  Inbox,
  type LucideIcon,
  Megaphone,
  Send,
  Settings,
  Users,
} from 'lucide-react'

import { hasRole, type UserRole } from '@/auth/roles'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  /** Papéis que veem o item. Sem isso, todos veem. */
  roles?: readonly UserRole[]
  /** Aparece no menu, mas ainda não abre. */
  disabled?: boolean
}

export const CAMPAIGN_CREATORS: readonly UserRole[] = ['analyst']
export const SETTINGS_ROLES: readonly UserRole[] = ['admin']

export const NAV_ITEMS: readonly NavItem[] = [
  { to: '/campanhas', label: 'Campanhas', icon: Megaphone },
  { to: '/campanhas/nova', label: 'Nova campanha', icon: Send, roles: CAMPAIGN_CREATORS },
  { to: '/templates', label: 'Templates', icon: FileText },
  { to: '/contatos', label: 'Contatos', icon: Users },
  { to: '/inbox', label: 'Inbox', icon: Inbox, disabled: true },
  { to: '/configuracoes', label: 'Configurações', icon: Settings, roles: SETTINGS_ROLES, disabled: true },
]

export function navItemsFor(role: UserRole): NavItem[] {
  return NAV_ITEMS.filter((item) => hasRole(role, item.roles))
}

/** O item mais específico vence: /campanhas/nova não acende "Campanhas", /campanhas/12 acende. */
export function activeNavItem(pathname: string, items: readonly NavItem[]): NavItem | undefined {
  return items
    .filter((item) => pathname === item.to || pathname.startsWith(`${item.to}/`))
    .sort((a, b) => b.to.length - a.to.length)[0]
}
