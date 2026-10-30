import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { AppRoutes } from '@/app/routes'
import { setToken } from '@/auth/tokenStore'

import { initialWizardState } from './wizardReducer'
import { clearWizard, loadWizard, saveWizard } from './wizardStorage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'analyst',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = { id: 7, name: 'Bodytech', status: 'draft', counts: {} }
const HEALTH = { status: 'ok', env: 'development', provider: 'mock', sandbox: true, db: 'ok' }

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

function stubApi({ user = USER, campaign = CAMPAIGN } = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/health') return json(HEALTH)
    if (pathname === '/campaigns/7/cancel' && init?.method === 'POST') {
      return json({ ...campaign, status: 'cancelled' })
    }
    if (pathname === '/campaigns/7') return json(campaign)
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const writes = (fetchMock: ReturnType<typeof stubApi>) =>
  fetchMock.mock.calls.filter(([, init]) => init?.method !== 'GET')

function Path() {
  return <output data-testid="path">{useLocation().pathname}</output>
}

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter initialEntries={['/campanhas/nova']}>
        <AppRoutes />
        <Path />
      </MemoryRouter>
    </Providers>,
  )
}

afterEach(() => clearWizard())

describe('NewCampaignPage', () => {
  it('abre na Tela 1 com as etapas seguintes bloqueadas', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Nova campanha' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Campanha e arquivo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Campanha e arquivo/ })).toHaveAttribute(
      'aria-current',
      'step',
    )
    expect(screen.getByRole('button', { name: /Mapeamento e validação/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Revisão e disparo/ })).toBeDisabled()
  })

  it.each(['operator'])('bloqueia %s', async (role) => {
    stubApi({ user: { ...USER, role } })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Acesso negado' })).toBeInTheDocument()
  })

  it('admin acessa', async () => {
    stubApi({ user: { ...USER, role: 'admin' } })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Nova campanha' })).toBeInTheDocument()
  })

  it('oferece retomar o rascunho sem escrever nada ao abrir', async () => {
    saveWizard({ ...initialWizardState(), campaignId: 7 })
    const fetchMock = stubApi()
    renderPage()

    expect(await screen.findByText(/campanha em andamento: Bodytech/)).toBeInTheDocument()
    expect(writes(fetchMock)).toEqual([])
  })

  it('descartar cancela o rascunho e limpa o que estava guardado', async () => {
    saveWizard({ ...initialWizardState(), campaignId: 7 })
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Descartar' }))

    await waitFor(() => expect(loadWizard()).toBeNull())
    expect(writes(fetchMock)).toHaveLength(1)
    expect(String(writes(fetchMock)[0][0])).toMatch(/\/campaigns\/7\/cancel$/)
    expect(screen.queryByText(/campanha em andamento/)).not.toBeInTheDocument()
  })

  it('campanha que saiu de rascunho vai para o detalhe e não pode ser retomada', async () => {
    saveWizard({ ...initialWizardState(), campaignId: 7 })
    const fetchMock = stubApi({ campaign: { ...CAMPAIGN, status: 'running' } })
    renderPage()

    await waitFor(() => expect(screen.getByTestId('path').textContent).toBe('/campanhas/7'))
    expect(loadWizard()).toBeNull()
    expect(writes(fetchMock)).toEqual([])
  })
})
