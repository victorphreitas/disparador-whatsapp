import { ChevronDown, LogOut, Menu } from 'lucide-react'
import { Suspense, useState } from 'react'
import { Outlet } from 'react-router-dom'

import { ROLE_LABELS } from '@/auth/roles'
import { useAuth } from '@/auth/useAuth'
import { ListSkeleton } from '@/components/ListStates'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from '@/components/ui/sheet'

import { ProviderStatus } from './ProviderStatus'
import { SidebarNav } from './SidebarNav'

export function AppLayout() {
  const { user, logout } = useAuth()
  const [menuOpen, setMenuOpen] = useState(false)

  // ProtectedRoute só renderiza o layout com usuário carregado.
  if (!user) return null

  return (
    <div className="min-h-svh md:pl-56">
      <aside className="fixed inset-y-0 left-0 hidden w-56 md:block">
        <SidebarNav role={user.role} />
      </aside>

      <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b bg-background/90 px-4 backdrop-blur md:px-8">
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger asChild>
            <Button variant="ghost" size="icon" className="md:hidden" aria-label="Abrir menu">
              <Menu />
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="w-64 border-0 p-0">
            <SheetTitle className="sr-only">Menu</SheetTitle>
            <SheetDescription className="sr-only">Navegação principal do sistema</SheetDescription>
            <SidebarNav role={user.role} onNavigate={() => setMenuOpen(false)} />
          </SheetContent>
        </Sheet>

        <div className="ml-auto flex items-center gap-3">
          <ProviderStatus />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm">
                {user.name}
                <ChevronDown className="text-muted-foreground" aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel className="font-normal">
                <p className="text-sm font-medium">{user.email}</p>
                <p className="text-xs text-muted-foreground">{ROLE_LABELS[user.role]}</p>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={logout}>
                <LogOut aria-hidden />
                Sair
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 md:px-8">
        <Suspense fallback={<ListSkeleton />}>
          <Outlet />
        </Suspense>
      </main>
    </div>
  )
}
