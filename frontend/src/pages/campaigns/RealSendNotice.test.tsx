import { render, screen, waitFor } from '@testing-library/react'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { RealSendNotice } from './RealSendNotice'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const WARNING =
  'Envio real desabilitado (WA_REAL_SEND_ENABLED=false) em todos os workers ativos: 3 mensagem(ns) pronta(s) aguardando na fila, sem gastar tentativa.'

function realSend(workers: { active: number; allowed: number; blocked: number }, warning: string | null) {
  return {
    api_config: { provider: 'd360', real_provider: true, enabled: false, allowed: false },
    workers: { ...workers, unknown: 0, consistent: true },
    held_ready: 3,
    warning,
  }
}

function stubApi(status: number, body: unknown) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return new Response(JSON.stringify(USER))
    if (pathname === '/system/status') {
      return new Response(JSON.stringify(body), { status })
    }
    return new Response('{}', { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const statusCalls = (fetchMock: ReturnType<typeof stubApi>) =>
  fetchMock.mock.calls.filter(([url]) => new URL(String(url)).pathname === '/system/status').length

function renderNotice(campaign: { status: 'draft' | 'running' | 'cancelled'; wa_provider: 'd360' | 'mock' }) {
  setToken('valido')
  return render(
    <Providers>
      <p>pronto</p>
      <RealSendNotice campaign={campaign} />
    </Providers>,
  )
}

const TITLE = 'Envio real automático desabilitado neste ambiente'

describe('RealSendNotice', () => {
  it('avisa, com o texto da API, quando a trava está fechada em todos os workers', async () => {
    stubApi(200, { real_send: realSend({ active: 1, allowed: 0, blocked: 1 }, WARNING) })
    renderNotice({ status: 'running', wa_provider: 'd360' })
    expect(await screen.findByText(TITLE)).toBeInTheDocument()
    expect(screen.getByText(WARNING)).toBeInTheDocument()
    expect(screen.getByText(/executor restrito da homologação/)).toBeInTheDocument()
  })

  it('também avisa no rascunho, antes do Iniciar', async () => {
    stubApi(200, { real_send: realSend({ active: 1, allowed: 0, blocked: 1 }, null) })
    renderNotice({ status: 'draft', wa_provider: 'd360' })
    expect(await screen.findByText(TITLE)).toBeInTheDocument()
  })

  it.each([
    ['worker com envio liberado', { active: 1, allowed: 1, blocked: 0 }, 'running', 'd360'],
    ['nenhum worker ativo', { active: 0, allowed: 0, blocked: 0 }, 'running', 'd360'],
    ['campanha de simulação', { active: 1, allowed: 0, blocked: 1 }, 'running', 'mock'],
    ['campanha encerrada', { active: 1, allowed: 0, blocked: 1 }, 'cancelled', 'd360'],
  ] as const)('não avisa com %s', async (_label, workers, status, provider) => {
    const fetchMock = stubApi(200, { real_send: realSend(workers, null) })
    renderNotice({ status, wa_provider: provider })
    await waitFor(() => expect(statusCalls(fetchMock)).toBeGreaterThan(0))
    await screen.findByText('pronto')
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument()
  })

  it('sem permissão para o status, não avisa e não insiste', async () => {
    const fetchMock = stubApi(403, { detail: 'Você não tem permissão para esta ação.' })
    renderNotice({ status: 'running', wa_provider: 'd360' })
    await waitFor(() => expect(statusCalls(fetchMock)).toBe(1))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(statusCalls(fetchMock)).toBe(1)
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument()
  })
})
