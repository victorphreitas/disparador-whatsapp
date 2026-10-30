import { LoaderCircle, ShieldAlert, WifiOff } from 'lucide-react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { Button } from '@/components/ui/button'

import { hasRole, type UserRole } from './roles'
import { useAuth } from './useAuth'

export function SplashScreen() {
  return (
    <div role="status" className="grid min-h-svh place-items-center bg-background">
      <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
      <span className="sr-only">Carregando…</span>
    </div>
  )
}

export function ProtectedRoute() {
  const { status, logout, retry } = useAuth()
  const location = useLocation()

  if (status === 'loading') return <SplashScreen />
  if (status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  if (status === 'error') {
    return (
      <div className="grid min-h-svh place-items-center bg-background p-6">
        <div className="max-w-sm text-center">
          <WifiOff className="mx-auto size-7 text-muted-foreground" aria-hidden />
          <h1 className="mt-4 font-display text-xl font-semibold">Não foi possível abrir sua sessão</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            A API não respondeu. Confira se ela está no ar e tente de novo.
          </p>
          <div className="mt-5 flex justify-center gap-2">
            <Button onClick={retry}>Tentar de novo</Button>
            <Button variant="outline" onClick={logout}>
              Sair
            </Button>
          </div>
        </div>
      </div>
    )
  }
  return <Outlet />
}

export function RequireRole({ roles }: { roles: readonly UserRole[] }) {
  const { user } = useAuth()

  if (user && hasRole(user.role, roles)) return <Outlet />
  return (
    <div className="grid place-items-center py-24 text-center">
      <div className="max-w-sm">
        <ShieldAlert className="mx-auto size-7 text-muted-foreground" aria-hidden />
        <h1 className="mt-4 font-display text-xl font-semibold">Acesso negado</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Seu perfil não tem permissão para abrir esta tela.
        </p>
      </div>
    </div>
  )
}
