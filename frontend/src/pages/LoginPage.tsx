import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { CircleAlert, LoaderCircle } from 'lucide-react'
import { useEffect } from 'react'
import { useForm } from 'react-hook-form'
import { Navigate, useLocation } from 'react-router-dom'
import { z } from 'zod'

import { SplashScreen } from '@/auth/guards'
import { useAuth } from '@/auth/useAuth'
import { PulseMark } from '@/components/PulseMark'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import { Input } from '@/components/ui/input'
import { env } from '@/lib/env'

const loginSchema = z.object({
  email: z.email('Informe um e-mail válido.'),
  password: z.string().min(1, 'Informe a senha.'),
})

type LoginValues = z.infer<typeof loginSchema>

const FUNNEL_STEPS = ['enviadas', 'entregues', 'respostas', 'interesse', 'venda']

export function LoginPage() {
  const { status, login } = useAuth()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from ?? '/campanhas'

  const form = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: '', password: '' },
  })
  const mutation = useMutation({ mutationFn: login, meta: { silent: true } })

  useEffect(() => {
    document.title = `Entrar · ${env.appName}`
  }, [])

  if (status === 'loading') return <SplashScreen />
  if (status !== 'anonymous') return <Navigate to={from} replace />

  return (
    <main className="grid min-h-svh bg-background lg:grid-cols-[1.15fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden bg-sidebar p-12 text-sidebar-foreground lg:flex">
        <div className="flex items-center gap-2.5 text-signal">
          <PulseMark />
          <span className="font-display text-lg font-semibold text-white">Pulso</span>
        </div>

        <svg
          viewBox="0 0 640 200"
          fill="none"
          aria-hidden
          className="absolute inset-x-0 top-1/2 w-full -translate-y-1/2 text-signal"
        >
          <path
            className="pulse-trace"
            pathLength="1"
            d="M0 110h170l18-22 16 22h44l16-82 26 150 22-92 12 24h92l16-14 16 14h192"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>

        <div>
          <p className="max-w-md font-display text-3xl leading-tight font-semibold text-white">
            Cada campanha, do envio à venda.
          </p>
          <ol className="mt-5 flex flex-wrap gap-x-2 gap-y-1 font-mono text-xs text-sidebar-muted">
            {FUNNEL_STEPS.map((step, index) => (
              <li key={step} className="flex items-center gap-2">
                {index > 0 && <span aria-hidden>→</span>}
                {step}
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="grid place-items-center p-6">
        <div className="rise w-full max-w-sm">
          <div className="mb-6 flex items-center gap-2 text-primary lg:hidden">
            <PulseMark />
            <span className="font-display text-lg font-semibold">Pulso</span>
          </div>
          <h1 className="font-display text-3xl font-semibold tracking-tight">Entrar</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">{env.appName}</p>

          <Form {...form}>
            <form
              noValidate
              onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
              className="mt-8 space-y-5"
            >
              {mutation.isError && (
                <Alert variant="destructive">
                  <CircleAlert aria-hidden />
                  <AlertDescription>{mutation.error.message}</AlertDescription>
                </Alert>
              )}

              <FormField
                control={form.control}
                name="email"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>E-mail</FormLabel>
                    <FormControl>
                      <Input type="email" autoComplete="username" autoFocus {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Senha</FormLabel>
                    <FormControl>
                      <Input type="password" autoComplete="current-password" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <Button type="submit" className="w-full" disabled={mutation.isPending}>
                {mutation.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
                Entrar
              </Button>
            </form>
          </Form>
        </div>
      </section>
    </main>
  )
}
