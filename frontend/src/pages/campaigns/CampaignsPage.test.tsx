import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { CampaignsPage } from './CampaignsPage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'analyst',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CAMPAIGN = {
  id: 7,
  name: 'Bodytech',
  status: 'running',
  created_at: '2026-10-30T14:31:00Z',
  counts: { skipped: 2, queued: 4, sent: 3, delivered: 2, failed: 1 },
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

function stubApi({ items = [CAMPAIGN], user = USER } = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/campaigns') {
      return json({ items, total: items.length, page: 1, page_size: 50 })
    }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter>
        <CampaignsPage />
      </MemoryRouter>
    </Providers>,
  )
}

describe('CampaignsPage', () => {
  it('lista válidos, enviados, falhas e progresso', async () => {
    stubApi()
    renderPage()

    const link = await screen.findByRole('link', { name: 'Bodytech' })
    expect(link).toHaveAttribute('href', '/campanhas/7')
    const row = link.closest('tr') as HTMLElement
    const cells = within(row).getAllByRole('cell').map((cell) => cell.textContent)
    expect(cells).toEqual([
      'Bodytech',
      'Em andamentoNa fila para envio',
      '30/10/2026, 11:31',
      '10',
      '5',
      '1',
      '60%',
    ])
  })

  it('mostra o estado derivado só quando acrescenta informação', async () => {
    stubApi({
      items: [
        { ...CAMPAIGN, id: 1, name: 'Com falhas', status: 'completed', counts: { sent: 2, failed: 1 } },
        { ...CAMPAIGN, id: 2, name: 'Sem falhas', status: 'completed', counts: { sent: 3 } },
        {
          ...CAMPAIGN,
          id: 3,
          name: 'Pausada',
          status: 'paused',
          pause_reason: 'Erro de conta',
          counts: { queued: 3 },
        },
      ] as (typeof CAMPAIGN)[],
    })
    renderPage()

    const statusOf = async (name: string) => {
      const row = (await screen.findByRole('link', { name })).closest('tr') as HTMLElement
      return within(row).getAllByRole('cell')
    }
    const failed = await statusOf('Com falhas')
    expect(failed[1]).toHaveTextContent('ConcluídaConcluída com falhas')
    expect(failed[6]).toHaveTextContent('100%')
    expect((await statusOf('Sem falhas'))[1].textContent).toBe('Concluída')
    expect((await statusOf('Pausada'))[1]).toHaveTextContent('PausadaErro de conta')
  })

  it('filtro de status vai para a API', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await screen.findByRole('link', { name: 'Bodytech' })
    await user.click(screen.getByRole('combobox', { name: 'Filtrar por status' }))
    await user.click(await screen.findByRole('option', { name: 'Pausada' }))

    await waitFor(() =>
      expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain('status=paused'),
    )
  })

  it('Nova campanha aparece para analista e leva ao assistente', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByRole('link', { name: 'Nova campanha' })).toHaveAttribute(
      'href',
      '/campanhas/nova',
    )
  })

  it('esconde Nova campanha do operador', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    renderPage()

    await screen.findByRole('link', { name: 'Bodytech' })
    expect(screen.queryByRole('link', { name: 'Nova campanha' })).not.toBeInTheDocument()
  })

  it('mostra estado vazio', async () => {
    stubApi({ items: [] })
    renderPage()

    expect(await screen.findByText('Nenhuma campanha ainda')).toBeInTheDocument()
  })
})
