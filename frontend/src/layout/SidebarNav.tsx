import { Link, useLocation } from 'react-router-dom'

import { activeNavItem, type NavItem, navItemsFor } from '@/app/navigation'
import type { UserRole } from '@/auth/roles'
import { PulseMark } from '@/components/PulseMark'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'

const ITEM_CLASS = 'flex items-center gap-2.5 rounded-md px-3 py-2 text-sm'

function DisabledItem({ item }: { item: NavItem }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          aria-disabled="true"
          tabIndex={0}
          className={cn(ITEM_CLASS, 'cursor-not-allowed text-sidebar-muted/70')}
        >
          <item.icon className="size-4" aria-hidden />
          {item.label}
        </span>
      </TooltipTrigger>
      <TooltipContent side="right">Em breve</TooltipContent>
    </Tooltip>
  )
}

export function SidebarNav({ role, onNavigate }: { role: UserRole; onNavigate?: () => void }) {
  const { pathname } = useLocation()
  const items = navItemsFor(role)
  const active = activeNavItem(pathname, items)

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-14 items-center gap-2.5 px-5 text-signal">
        <PulseMark className="size-5" />
        <span className="font-display text-base font-semibold text-white">Pulso</span>
      </div>
      <nav aria-label="Menu principal" className="flex-1 space-y-0.5 px-3 py-3">
        {items.map((item) =>
          item.disabled ? (
            <DisabledItem key={item.to} item={item} />
          ) : (
            <Link
              key={item.to}
              to={item.to}
              onClick={onNavigate}
              aria-current={item === active ? 'page' : undefined}
              className={cn(
                ITEM_CLASS,
                'transition-colors hover:bg-sidebar-accent hover:text-white',
                item === active && 'bg-sidebar-accent font-medium text-white',
              )}
            >
              <item.icon
                className={cn('size-4', item === active && 'text-signal')}
                aria-hidden
              />
              {item.label}
            </Link>
          ),
        )}
      </nav>
    </div>
  )
}
