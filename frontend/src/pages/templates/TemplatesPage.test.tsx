import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { TemplatesPage } from './TemplatesPage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'admin',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const TEMPLATE = {
  id: 7,
  provider: 'mock',
  name: 'convite_evento_fotos',
  language: 'pt_BR',
  category: 'MARKETING',
  status: 'APPROVED',
  parameter_format: 'POSITIONAL',
  body_text: 'Oi, {{1}}!',
  header_type: 'IMAGE',
  header_param_count: 1,
  body_param_count: 1,
  body_param_names: [],
  buttons: [{ index: 0, type: 'QUICK_REPLY', text: 'Quero' }],
  quality: 'GREEN',
  rejected_reason: null,
  synced_at: '2026-10-30T14:31:00Z',
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

function stubApi(templates: unknown[] = [TEMPLATE], user = USER) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(user)
    if (pathname === '/templates/sync') return json({ provider: 'mock', created: ['a'], updated: [], missing: [] })
    if (pathname === '/templates') return json(templates)
    if (pathname === '/templates/7/preview') {
      const { params } = JSON.parse(init?.body as string) as { params: string[] }
      const name = params[0]
      return json({
        preview: {
          header: { type: 'IMAGE', value: null },
          body: name ? `Oi, ${name}!` : 'Oi, {{1}}!',
          footer: null,
          buttons: ['Quero'],
        },
        errors: name ? ['O header de imagem precisa de uma URL.'] : ['O parâmetro {{1}} está vazio.'],
        issues: [],
        valid: false,
      })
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
        <TemplatesPage />
      </MemoryRouter>
    </Providers>,
  )
}

describe('TemplatesPage', () => {
  it('lista os templates com status traduzido', async () => {
    stubApi()
    renderPage()

    const row = (await screen.findByText('convite_evento_fotos')).closest('tr') as HTMLElement
    expect(within(row).getByText('Aprovado')).toBeInTheDocument()
    expect(within(row).getByText('Imagem')).toBeInTheDocument()
  })

  it('atualiza o balão ao preencher a variável e aponta o erro', async () => {
    stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'convite_evento_fotos' }))
    const sheet = await screen.findByRole('dialog')
    expect(await within(sheet).findByText('{{1}}', { selector: 'span' })).toBeInTheDocument()
    expect(within(sheet).queryByText('O parâmetro {{1}} está vazio.')).not.toBeInTheDocument()

    await user.type(within(sheet).getByLabelText('{{1}}'), 'Bruno')

    expect(await within(sheet).findByText('Oi, Bruno!')).toBeInTheDocument()
    expect(
      await within(sheet).findByText('O header de imagem precisa de uma URL.'),
    ).toBeInTheDocument()
  })

  it('sincroniza e mostra o resultado', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: 'Sincronizar' }))

    expect(await screen.findByText('Sincronizado: 1 novo, 0 atualizados, 0 ausentes.')).toBeInTheDocument()
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/templates/sync'))).toBe(true),
    )
  })

  it('esconde Sincronizar do operador', async () => {
    stubApi([TEMPLATE], { ...USER, role: 'operator' })
    renderPage()

    await screen.findByText('convite_evento_fotos')
    expect(screen.queryByRole('button', { name: 'Sincronizar' })).not.toBeInTheDocument()
  })

  it('mostra estado vazio e erro', async () => {
    stubApi([])
    const { unmount } = renderPage()
    expect(await screen.findByText('Nenhum template por aqui')).toBeInTheDocument()
    unmount()

    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) =>
        new URL(String(input)).pathname === '/auth/me'
          ? json(USER)
          : json({ error: { code: 'x', message: 'Sem acesso.' } }, 403),
      ),
    )
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Sem acesso.')
  })
})
