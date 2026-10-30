import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { CampaignDetailPage } from './CampaignDetailPage'

const POLL_MS = 20

vi.mock('@/lib/env', async (original) => {
  const module = await original<typeof import('@/lib/env')>()
  return { env: { ...module.env, pollIntervalMs: 20 } }
})

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = {
  id: 7,
  name: 'Bodytech',
  description: null,
  status: 'running',
  wa_provider: 'mock',
  scheduled_at: null,
  rate_per_second: '2.00',
  send_window_start: '09:00:00',
  send_window_end: '20:00:00',
  approved_by: 1,
  approved_by_name: 'Ana Admin',
  approved_at: '2026-10-30T14:31:00Z',
  pause_reason: null,
  counts: { queued: 2, sent: 2 },
}

const RECIPIENT = {
  id: 1,
  status: 'failed',
  raw_phone: '21997436706',
  attempts: 2,
  last_error_code: 131026,
  error_title_pt: 'Mensagem não entregável',
  error_action_pt: 'O contato foi suprimido.',
  sent_at: '2026-10-30T14:31:00Z',
  delivered_at: null,
  read_at: null,
  failed_at: '2026-10-30T14:32:00Z',
  contact: { id: 3, name: 'Bruno Lima', phone_e164: '5521997436706', attributes: {} },
}

const FAILURE = {
  code: 131026,
  title_pt: 'Mensagem não entregável',
  kind: 'SUPPRESS_CONTACT',
  count: 12,
  recommended_action_pt: 'O contato foi suprimido.',
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

interface Stub {
  campaign?: () => unknown
  user?: typeof USER
  recipient?: unknown
}

function stubApi({ campaign = () => CAMPAIGN, user = USER, recipient = RECIPIENT }: Stub = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/campaigns/7/recipients') {
      return json({ items: [recipient], total: 1, page: 1, page_size: 50 })
    }
    if (pathname === '/campaigns/7/recipients/report.csv') return new Response('linha;telefone\n')
    if (pathname === '/campaigns/7/failures') return json([FAILURE])
    if (pathname === '/campaigns/7/pause') return json({ ...CAMPAIGN, status: 'paused' })
    if (pathname === '/campaigns/7/resume') return json(CAMPAIGN)
    if (pathname === '/campaigns/7/cancel') return json({ ...CAMPAIGN, status: 'cancelled' })
    if (pathname === '/campaigns/7') return json(campaign())
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const calls = (fetchMock: ReturnType<typeof stubApi>, path: string, method = 'GET') =>
  fetchMock.mock.calls.filter(
    ([url, init]) => new URL(String(url)).pathname === path && init?.method === method,
  )

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter initialEntries={['/campanhas/7']}>
        <Routes>
          <Route path="/campanhas/:id" element={<CampaignDetailPage />} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('estado operacional', () => {
  it('detalhe usa o estado derivado sem mudar o badge', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, counts: { skipped: 2, sent: 6, failed: 1, deferred: 1 } }),
    })
    renderPage()

    expect(await screen.findByText('Aguardando próxima tentativa')).toBeInTheDocument()
    expect(screen.getByText('Em andamento')).toBeInTheDocument()
    expect(screen.getByText('87,5%')).toBeInTheDocument()
    expect(screen.getByText('Aceitas: 6 de 8 (75%)')).toBeInTheDocument()
  })

  it('motivo da pausa aparece uma vez só, no alerta', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused', pause_reason: 'Erro de conta' }),
    })
    renderPage()

    expect(await screen.findByText('Erro de conta')).toBeInTheDocument()
    expect(screen.getAllByText('Erro de conta')).toHaveLength(1)
  })
})

describe('polling', () => {
  it.each(['running', 'scheduled'])('fica ligado com status %s', async (status) => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
    renderPage()

    await screen.findByRole('heading', { name: 'Bodytech' })

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7').length).toBeGreaterThan(3))
    await waitFor(() =>
      expect(calls(fetchMock, '/campaigns/7/recipients').length).toBeGreaterThan(3),
    )
  })

  it.each(['draft', 'paused', 'completed', 'cancelled'])(
    'fica desligado com status %s',
    async (status) => {
      const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status }) })
      renderPage()

      await screen.findByRole('heading', { name: 'Bodytech' })
      await screen.findByText('Bruno Lima')
      await wait(POLL_MS * 5)

      expect(calls(fetchMock, '/campaigns/7')).toHaveLength(1)
      expect(calls(fetchMock, '/campaigns/7/recipients')).toHaveLength(1)
    },
  )

  it('desliga sozinho quando a campanha termina e atualiza a tela', async () => {
    let requests = 0
    const fetchMock = stubApi({
      campaign: () => {
        requests += 1
        return requests < 3 ? CAMPAIGN : { ...CAMPAIGN, status: 'completed' }
      },
    })
    renderPage()

    expect(await screen.findAllByText('Concluída')).toHaveLength(2)
    await wait(POLL_MS * 5)

    expect(calls(fetchMock, '/campaigns/7')).toHaveLength(3)
  })
})

describe('cabeçalho', () => {
  it('mostra provedor, aprovação, janela e ritmo', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByText('mock')).toBeInTheDocument()
    expect(screen.getByText('Ana Admin em 30/10/2026, 11:31')).toBeInTheDocument()
    expect(screen.getByText('09:00 às 20:00')).toBeInTheDocument()
    expect(screen.getByText('2 msgs/s')).toBeInTheDocument()
  })

  it('sem janela e ritmo próprios mostra o padrão do sistema', async () => {
    stubApi({
      campaign: () => ({
        ...CAMPAIGN,
        rate_per_second: null,
        send_window_start: null,
        send_window_end: null,
      }),
    })
    renderPage()

    expect(await screen.findAllByText('Padrão do sistema')).toHaveLength(2)
  })

  it('alerta no topo com o motivo da pausa', async () => {
    stubApi({
      campaign: () => ({ ...CAMPAIGN, status: 'paused', pause_reason: 'Erro de conta: bloqueada' }),
    })
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Erro de conta: bloqueada')
  })

  it('campanha inexistente mostra o erro', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) =>
        new URL(String(input)).pathname === '/auth/me'
          ? json(USER)
          : json({ error: { code: 'campaign_not_found', message: 'Campanha não encontrada.' } }, 404),
      ),
    )
    renderPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Campanha não encontrada.')
  })
})

describe('ações', () => {
  it('pausa só depois de confirmar', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Pausar' }))
    const dialog = await screen.findByRole('dialog')
    expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: 'Pausar' }))

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/pause', 'POST')).toHaveLength(1))
  })

  it('campanha pausada oferece retomar, não pausar', async () => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'paused' }) })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Retomar' }))
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Retomar' }),
    )

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/resume', 'POST')).toHaveLength(1))
    expect(screen.queryByRole('button', { name: 'Pausar' })).not.toBeInTheDocument()
  })

  it('cancela com confirmação', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Cancelar campanha' }))

    await waitFor(() => expect(calls(fetchMock, '/campaigns/7/cancel', 'POST')).toHaveLength(1))
  })

  it('campanha encerrada não tem ações', async () => {
    stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'completed' }) })
    renderPage()

    await screen.findAllByText('Concluída')
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })

  it('operador acompanha, mas não age', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    renderPage()

    await screen.findByText('Em andamento')
    await screen.findByText('Bruno Lima')
    expect(screen.queryByRole('button', { name: 'Pausar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })
})

describe('abas', () => {
  it('destinatários: telefone mascarado, tentativas, erro em português e horários', async () => {
    stubApi()
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).getByText('5521*****6706')).toBeInTheDocument()
    expect(within(row).getByText('Falhou')).toBeInTheDocument()
    expect(within(row).getByText(/131026/)).toBeInTheDocument()
    expect(within(row).getByText('Mensagem não entregável')).toBeInTheDocument()
    expect(within(row).getByText('Enviada: 30/10/2026, 11:31')).toBeInTheDocument()
    expect(within(row).queryByText('5521997436706')).not.toBeInTheDocument()
  })

  it('destinatário adiado mostra quando volta a ser elegível', async () => {
    stubApi({
      recipient: {
        ...RECIPIENT,
        status: 'deferred',
        attempts: 1,
        failed_at: null,
        next_attempt_at: '2099-01-02T14:31:00Z',
      },
    })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).getByText('Enviada: 30/10/2026, 11:31')).toBeInTheDocument()
    expect(
      within(row).getByText('Próxima tentativa: a partir de 02/01/2099, 11:31'),
    ).toBeInTheDocument()
  })

  it('tentativa vencida aparece como elegível, sem dizer que está em envio', async () => {
    stubApi({
      recipient: {
        ...RECIPIENT,
        status: 'queued',
        attempts: 1,
        sent_at: null,
        failed_at: null,
        next_attempt_at: '2020-01-02T14:31:00Z',
      },
    })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(
      within(row).getByText('Elegível para nova tentativa desde 02/01/2020, 11:31'),
    ).toBeInTheDocument()
  })

  it('destinatário sem nova tentativa não mostra a data', async () => {
    stubApi({ recipient: { ...RECIPIENT, next_attempt_at: '2099-01-02T14:31:00Z' } })
    renderPage()

    const row = (await screen.findByText('Bruno Lima')).closest('tr') as HTMLElement
    expect(within(row).queryByText(/Próxima tentativa|Elegível/)).not.toBeInTheDocument()
  })

  it('filtro de status vai para a API e para o CSV', async () => {
    const fetchMock = stubApi({ campaign: () => ({ ...CAMPAIGN, status: 'completed' }) })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    const user = userEvent.setup()
    renderPage()

    await screen.findByText('Bruno Lima')
    await user.click(screen.getByRole('combobox', { name: 'Filtrar destinatários por status' }))
    await user.click(await screen.findByRole('option', { name: 'Falhou' }))
    await waitFor(() =>
      expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain('status=failed'),
    )

    await user.click(screen.getByRole('button', { name: 'Exportar CSV' }))

    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled())
    const [url] = calls(fetchMock, '/campaigns/7/recipients/report.csv')[0]
    expect(new URL(String(url)).searchParams.get('status')).toBe('failed')
  })

  it('falhas agrupadas com significado e ação', async () => {
    stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: 'Falhas' }))

    const row = (await screen.findByText('12')).closest('tr') as HTMLElement
    expect(within(row).getByText('131026')).toBeInTheDocument()
    expect(within(row).getByText('Mensagem não entregável')).toBeInTheDocument()
    expect(within(row).getByText('O contato foi suprimido.')).toBeInTheDocument()
  })

  it('funil fica para o F05', async () => {
    stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: 'Funil' }))

    expect(await screen.findByText('Disponível após o webhook (F05).')).toBeInTheDocument()
  })
})
