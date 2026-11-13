import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import type { Campaign } from '@/api/campaigns'
import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { rateOptions } from './campaignConfig'
import { SendControls } from './SendControls'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = {
  id: 8,
  name: 'Homologação',
  status: 'paused',
  rate_per_second: '0.50',
  rate_ceiling_per_second: '0.50',
  send_deadline: null,
} as unknown as Campaign

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function stubApi({ role = 'admin', answer }: { role?: string; answer?: (path: string, body: unknown) => Response } = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json({ ...USER, role })
    const body = init?.body ? JSON.parse(String(init.body)) : null
    if (answer) return answer(pathname, body)
    return json({ ...CAMPAIGN, ...body })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderControls(campaign: Campaign = CAMPAIGN) {
  setToken('valido')
  return render(
    <Providers>
      <SendControls campaign={campaign} />
    </Providers>,
  )
}

const posts = (fetchMock: ReturnType<typeof stubApi>, path: string) =>
  fetchMock.mock.calls
    .filter(([url, init]) => new URL(String(url)).pathname === path && init?.method === 'POST')
    .map(([, init]) => JSON.parse(String(init?.body)))

describe('rateOptions', () => {
  it('oferece só degraus até o teto aprovado, incluindo o próprio teto', () => {
    expect(rateOptions(0.5)).toEqual([0.5, 0.2, 0.1, 0.05, 0.02])
    expect(rateOptions(0.3)).toEqual([0.3, 0.2, 0.1, 0.05, 0.02])
    expect(rateOptions(null)).toEqual([])
  })
})

describe('SendControls', () => {
  it('admin reduz o ritmo com confirmação e motivo; nada acima do teto é oferecido', async () => {
    const fetchMock = stubApi()
    renderControls()
    await userEvent.click(await screen.findByRole('button', { name: 'Ajustar ritmo' }))

    expect(screen.getByRole('button', { name: /0,5 msg\/s \(atual\)/ })).toBeDisabled()
    expect(screen.queryByRole('button', { name: /^1 msg\/s/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Escolha um ritmo' })).toBeDisabled()

    await userEvent.click(screen.getByRole('button', { name: '0,1 msg/s' }))
    await userEvent.type(screen.getByLabelText(/Motivo/), '429 do provedor')
    await userEvent.click(screen.getByRole('button', { name: 'Confirmar 0,1 msg/s' }))

    await waitFor(() =>
      expect(posts(fetchMock, '/campaigns/8/rate')).toEqual([{ rate_per_second: '0.1', reason: '429 do provedor' }]),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('mostra a recusa do servidor sem fechar o diálogo', async () => {
    stubApi({
      answer: () =>
        json(
          { error: { code: 'rate_above_ceiling', message: 'O ritmo vai até 0,5 msg/s, o aprovado no início da campanha.' } },
          422,
        ),
    })
    renderControls()
    await userEvent.click(await screen.findByRole('button', { name: 'Ajustar ritmo' }))
    await userEvent.click(screen.getByRole('button', { name: '0,2 msg/s' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmar 0,2 msg/s' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('O ritmo vai até 0,5 msg/s')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('prazo final vai em horário de São Paulo com o offset explícito', async () => {
    const fetchMock = stubApi()
    renderControls()
    await userEvent.click(await screen.findByRole('button', { name: 'Definir prazo final' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('nunca adiado')
    await userEvent.type(screen.getByLabelText(/Prazo/), '2099-11-13T20:00')
    await userEvent.click(screen.getByRole('button', { name: 'Confirmar prazo' }))
    await waitFor(() =>
      expect(posts(fetchMock, '/campaigns/8/deadline')).toEqual([
        { send_deadline: '2099-11-13T20:00:00-03:00', reason: null },
      ]),
    )
  })

  it('campanha com prazo oferece antecipar', async () => {
    stubApi()
    renderControls({ ...CAMPAIGN, send_deadline: '2099-11-13T23:00:00Z' })
    expect(await screen.findByRole('button', { name: 'Antecipar prazo final' })).toBeInTheDocument()
  })

  it.each(['analyst', 'operator'])('%s não vê os ajustes', async (role) => {
    const fetchMock = stubApi({ role })
    renderControls()
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it.each(['completed', 'cancelled'])('campanha %s não oferece ajustes', async (status) => {
    const fetchMock = stubApi()
    renderControls({ ...CAMPAIGN, status } as Campaign)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('rascunho só oferece o prazo (o ritmo é revisado no início)', async () => {
    stubApi()
    renderControls({ ...CAMPAIGN, status: 'draft', rate_ceiling_per_second: null } as Campaign)
    expect(await screen.findByRole('button', { name: 'Definir prazo final' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ajustar ritmo' })).not.toBeInTheDocument()
  })
})
