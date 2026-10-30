import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { ContactsPage } from './ContactsPage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CONTACT = {
  id: 3,
  phone_e164: '5521997436706',
  wa_id: null,
  name: 'Bruno Lima',
  attributes: { segmento: 'academia' },
  opt_in_status: 'opted_in',
  opt_in_source: null,
  opt_in_at: null,
  opted_out_at: null,
  last_inbound_at: null,
  last_marketing_sent_at: null,
  created_at: '2026-10-30T14:31:00Z',
  suppressed: false,
}

const SUPPRESSION = {
  id: 9,
  phone_e164: '5521997436706',
  reason: 'opt_out',
  source: 'button',
  note: null,
  created_at: '2026-10-30T14:31:00Z',
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

const page = (items: unknown[], total = items.length) => ({ items, total, page: 1, page_size: 50 })

function stubApi({ user = USER, total = 1 } = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/contacts') return json(page([CONTACT], total))
    if (pathname === '/contacts/3/opt-out') return json({ ...CONTACT, opt_in_status: 'opted_out' })
    if (pathname === '/suppressions' && init?.method === 'POST') return json(SUPPRESSION, 201)
    if (pathname === '/suppressions') return json(page([SUPPRESSION]))
    if (pathname === '/suppressions/9') return new Response(null, { status: 204 })
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const calls = (fetchMock: ReturnType<typeof stubApi>, method: string, path: string) =>
  fetchMock.mock.calls.filter(
    ([url, init]) => init?.method === method && new URL(String(url)).pathname === path,
  )

function renderPage() {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter>
        <ContactsPage />
      </MemoryRouter>
    </Providers>,
  )
}

describe('aba Contatos', () => {
  it('lista com telefone mascarado', async () => {
    stubApi()
    renderPage()

    expect(await screen.findByText('Bruno Lima')).toBeInTheDocument()
    expect(screen.getByText('5521*****6706')).toBeInTheDocument()
    expect(screen.getByText('Com opt-in')).toBeInTheDocument()
  })

  it('manda busca e filtros para a API e volta para a página 1', async () => {
    const fetchMock = stubApi({ total: 120 })
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Próxima página' }))
    await screen.findByText('Página 2 de 3')
    await user.type(screen.getByLabelText('Buscar contatos'), 'bru')
    await user.click(screen.getByRole('combobox', { name: 'Filtrar por opt-in' }))
    await user.click(await screen.findByRole('option', { name: 'Opt-out' }))

    await waitFor(() => {
      const last = new URL(String(fetchMock.mock.calls.at(-1)?.[0]))
      expect(Object.fromEntries(last.searchParams)).toEqual({
        q: 'bru',
        opt_in_status: 'opted_out',
        page: '1',
        page_size: '50',
      })
    })
  })

  it('marca opt-out só depois de confirmar', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Marcar opt-out' }))
    const dialog = await screen.findByRole('dialog')
    expect(calls(fetchMock, 'POST', '/contacts/3/opt-out')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: 'Marcar opt-out' }))

    await waitFor(() => expect(calls(fetchMock, 'POST', '/contacts/3/opt-out')).toHaveLength(1))
  })

  it('esconde importação do operador, mas mantém o opt-out', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    renderPage()

    await screen.findByText('Bruno Lima')
    expect(screen.queryByRole('button', { name: 'Importar CSV' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Marcar opt-out' })).toBeInTheDocument()
  })
})

describe('aba Supressões', () => {
  async function openTab(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('tab', { name: 'Supressões' }))
    await screen.findByText('Botão')
  }

  it('admin remove com confirmação', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()
    await openTab(user)

    await user.click(screen.getByRole('button', { name: 'Remover' }))
    const dialog = await screen.findByRole('dialog')
    expect(calls(fetchMock, 'DELETE', '/suppressions/9')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: 'Remover' }))

    await waitFor(() => expect(calls(fetchMock, 'DELETE', '/suppressions/9')).toHaveLength(1))
  })

  it('analista adiciona, mas não remove', async () => {
    const fetchMock = stubApi({ user: { ...USER, role: 'analyst' } })
    const user = userEvent.setup()
    renderPage()
    await openTab(user)
    expect(screen.queryByRole('button', { name: 'Remover' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Adicionar número' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Telefone'), '21987654321')
    await user.click(within(dialog).getByRole('button', { name: 'Adicionar' }))

    await waitFor(() => expect(calls(fetchMock, 'POST', '/suppressions')).toHaveLength(1))
    const body = JSON.parse(calls(fetchMock, 'POST', '/suppressions')[0][1]?.body as string)
    expect(body).toEqual({ phone: '21987654321', reason: 'manual', note: null })
  })

  it('valida o telefone antes de chamar a API', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()
    await openTab(user)

    await user.click(screen.getByRole('button', { name: 'Adicionar número' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Adicionar' }))

    expect(await within(dialog).findByText('Informe o telefone.')).toBeInTheDocument()
    expect(calls(fetchMock, 'POST', '/suppressions')).toHaveLength(0)
  })

  it('operador só consulta', async () => {
    stubApi({ user: { ...USER, role: 'operator' } })
    const user = userEvent.setup()
    renderPage()
    await openTab(user)

    expect(screen.queryByRole('button', { name: 'Adicionar número' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remover' })).not.toBeInTheDocument()
  })
})
