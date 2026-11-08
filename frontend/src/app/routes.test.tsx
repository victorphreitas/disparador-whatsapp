import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { setToken } from '@/auth/tokenStore'

import { Providers } from './Providers'
import { AppRoutes } from './routes'

const ADMIN = {
  id: 1,
  email: 'admin@exemplo.com',
  name: 'Ana Admin',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}
const HEALTH = { status: 'ok', env: 'development', provider: 'mock', sandbox: true, db: 'ok' }

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status })
}

interface ApiStub {
  me?: () => Response
  token?: () => Response
  health?: unknown
}

function stubApi({
  me = () => json(200, ADMIN),
  token = () => json(200, tokenBody),
  health = HEALTH,
}: ApiStub = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/token') return token()
    if (pathname === '/auth/me') return me()
    if (pathname === '/health') return json(200, health)
    return json(404, {})
  })
  vi.stubGlobal('fetch', fetchMock)
}

const tokenBody = { access_token: 'novo-token', token_type: 'bearer', expires_in: 3600 }

function LocationProbe() {
  return <output data-testid="path">{useLocation().pathname}</output>
}

function renderApp(path: string, extra?: ReactNode) {
  return render(
    <Providers>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
        <LocationProbe />
        {extra}
      </MemoryRouter>
    </Providers>,
  )
}

const currentPath = () => screen.getByTestId('path').textContent

async function fillLogin(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText('E-mail'), 'admin@exemplo.com')
  await user.type(screen.getByLabelText('Senha'), 'segredo123')
  await user.click(screen.getByRole('button', { name: 'Entrar' }))
}

beforeEach(() => {
  setToken(null)
})

describe('redirecionamento do login', () => {
  it('manda visitante sem token para /login', async () => {
    stubApi()
    renderApp('/contatos')

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
    expect(currentPath()).toBe('/login')
  })

  it('depois do login volta para a página pedida', async () => {
    stubApi()
    const user = userEvent.setup()
    renderApp('/contatos')

    await fillLogin(user)

    expect(await screen.findByRole('heading', { name: 'Contatos' })).toBeInTheDocument()
    expect(currentPath()).toBe('/contatos')
    expect(localStorage.getItem('disparador.access_token')).toBe('novo-token')
  })

  it('senha errada fica no login e mostra a mensagem da API', async () => {
    stubApi({
      token: () =>
        json(401, { error: { code: 'unauthorized', message: 'E-mail ou senha inválidos.' } }),
    })
    const user = userEvent.setup()
    renderApp('/campanhas')

    await fillLogin(user)

    expect(await screen.findByText('E-mail ou senha inválidos.')).toBeInTheDocument()
    expect(currentPath()).toBe('/login')
  })

  it('valida o formulário antes de chamar a API', async () => {
    stubApi()
    const user = userEvent.setup()
    renderApp('/login')

    await user.click(await screen.findByRole('button', { name: 'Entrar' }))

    expect(await screen.findByText('Informe a senha.')).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })

  it('token vencido no boot volta para /login e limpa a sessão', async () => {
    setToken('vencido')
    stubApi({ me: () => json(401, { error: { code: 'unauthorized', message: 'Não autenticado.' } }) })
    renderApp('/campanhas')

    expect(await screen.findByRole('heading', { name: 'Entrar' })).toBeInTheDocument()
    expect(localStorage.getItem('disparador.access_token')).toBeNull()
  })

  it('usuário já logado não fica na tela de login', async () => {
    setToken('valido')
    stubApi()
    renderApp('/login')

    expect(await screen.findByRole('heading', { name: 'Campanhas' })).toBeInTheDocument()
  })
})

describe('layout', () => {
  it('mostra usuário e o provedor mock como simulação, sem selo SANDBOX', async () => {
    setToken('valido')
    stubApi()
    renderApp('/campanhas')

    expect(await screen.findByText('Simulação (mock)')).toBeInTheDocument()
    expect(screen.getByText('SIMULAÇÃO')).toBeInTheDocument()
    expect(screen.queryByText('SANDBOX')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ana Admin' })).toBeInTheDocument()
  })

  it('360dialog no sandbox mostra o selo SANDBOX, sem SIMULAÇÃO', async () => {
    setToken('valido')
    stubApi({ health: { ...HEALTH, provider: 'd360', sandbox: true } })
    renderApp('/campanhas')

    expect(await screen.findByText('360dialog')).toBeInTheDocument()
    expect(screen.getByText('SANDBOX')).toBeInTheDocument()
    expect(screen.queryByText('SIMULAÇÃO')).not.toBeInTheDocument()
  })

  it('360dialog fora do sandbox não mostra selo de teste', async () => {
    setToken('valido')
    stubApi({ health: { ...HEALTH, provider: 'd360', sandbox: false } })
    renderApp('/campanhas')

    expect(await screen.findByText('360dialog')).toBeInTheDocument()
    expect(screen.queryByText('SANDBOX')).not.toBeInTheDocument()
    expect(screen.queryByText('SIMULAÇÃO')).not.toBeInTheDocument()
  })

  it('esconde itens do menu conforme o papel', async () => {
    setToken('valido')
    stubApi({ me: () => json(200, { ...ADMIN, role: 'operator' }) })
    renderApp('/campanhas')

    const nav = await screen.findByRole('navigation', { name: 'Menu principal' })
    expect(within(nav).getByRole('link', { name: 'Campanhas' })).toBeInTheDocument()
    expect(within(nav).queryByText('Nova campanha')).not.toBeInTheDocument()
    expect(within(nav).queryByText('Configurações')).not.toBeInTheDocument()
  })

  it('bloqueia rota por URL direta quando o papel não permite', async () => {
    setToken('valido')
    stubApi({ me: () => json(200, { ...ADMIN, role: 'operator' }) })
    renderApp('/campanhas/nova')

    expect(await screen.findByRole('heading', { name: 'Acesso negado' })).toBeInTheDocument()
  })

  it('não abre Inbox pelo menu enquanto estiver desabilitado', async () => {
    setToken('valido')
    stubApi()
    renderApp('/campanhas')

    const nav = await screen.findByRole('navigation', { name: 'Menu principal' })
    expect(within(nav).queryByRole('link', { name: 'Inbox' })).not.toBeInTheDocument()
    expect(within(nav).getByText('Inbox')).toHaveAttribute('aria-disabled', 'true')
  })

  it('logout limpa o token e volta para /login', async () => {
    setToken('valido')
    stubApi()
    const user = userEvent.setup()
    renderApp('/campanhas')

    await user.click(await screen.findByRole('button', { name: 'Ana Admin' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Sair' }))

    await waitFor(() => expect(currentPath()).toBe('/login'))
    expect(localStorage.getItem('disparador.access_token')).toBeNull()
  })
})
