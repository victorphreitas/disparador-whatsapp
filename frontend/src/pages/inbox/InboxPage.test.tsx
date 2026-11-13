import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { InboxPage } from './InboxPage'

const USER = {
  id: 1,
  email: 'ana@exemplo.com',
  name: 'Ana',
  role: 'operator',
  is_active: true,
  created_at: '2026-10-30T00:00:00Z',
}

const CONVERSATION = {
  id: 11,
  contact: { id: 3, name: null, phone_e164: '5521987654120' },
  last_message_at: '2026-11-10T22:30:00Z',
  last_inbound_at: '2026-11-10T22:27:26Z',
  window_expires_at: '2099-11-11T22:27:26Z',
  window_open: true,
  unread_count: 1,
  message_count: 2,
  last_message: { direction: 'out', type: 'text', preview: 'Já te ajudo', wa_timestamp: '2026-11-10T22:30:00Z' },
}

const MESSAGES = {
  conversation_id: 11,
  total: 2,
  page: 1,
  page_size: 50,
  items: [
    {
      id: 2,
      direction: 'out',
      origin: 'api',
      type: 'text',
      body: 'Já te ajudo',
      status: 'delivered',
      history_status: null,
      wa_timestamp: '2026-11-10T22:30:00Z',
      created_at: '2026-11-10T22:30:00Z',
      needs_review: false,
    },
    {
      id: 1,
      direction: 'in',
      origin: 'api',
      type: 'text',
      body: 'Oi, tudo bem?',
      status: null,
      history_status: null,
      wa_timestamp: '2026-11-10T22:27:26Z',
      created_at: '2026-11-10T22:27:27Z',
      needs_review: false,
    },
  ],
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

type Stub = { conversations?: () => Response; messages?: () => Response }

function stubApi({
  conversations = () => json({ items: [CONVERSATION], total: 1, page: 1, page_size: 30 }),
  messages = () => json(MESSAGES),
}: Stub = {}) {
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    expect(init?.method ?? 'GET').toBe('GET') // a Inbox só lê
    const { pathname } = new URL(String(input))
    if (pathname === '/auth/me') return json(USER)
    if (pathname === '/conversations') return conversations()
    if (pathname === '/conversations/11/messages') return messages()
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderPage(path = '/inbox') {
  setToken('valido')
  return render(
    <Providers>
      <MemoryRouter initialEntries={[path]}>
        <InboxPage />
      </MemoryRouter>
    </Providers>,
  )
}

describe('InboxPage', () => {
  it('lista a conversa com telefone mascarado e abre as mensagens ao clicar', async () => {
    stubApi()
    const user = userEvent.setup()
    renderPage()

    const list = await screen.findByRole('list', { name: 'Conversas' })
    const item = within(list).getByRole('button', { name: /5521\*\*\*\*\*4120/ })
    expect(item).toHaveTextContent('Você: Já te ajudo')
    expect(item).toHaveTextContent('Janela aberta')
    expect(screen.queryByText('5521987654120')).not.toBeInTheDocument()
    expect(screen.getByText('Selecione uma conversa para ver as mensagens.')).toBeInTheDocument()

    await user.click(item)
    const thread = await screen.findByRole('list', { name: 'Mensagens' })
    const bubbles = within(thread).getAllByRole('listitem')
    // Mais antiga em cima: a recebida, depois a enviada.
    expect(bubbles.map((b) => b.dataset.direction)).toEqual(['in', 'out'])
    expect(bubbles[0]).toHaveTextContent('Recebida')
    expect(bubbles[1]).toHaveTextContent('Enviada')
    expect(bubbles[1]).toHaveTextContent('Entregue')
    expect(item).toHaveAttribute('aria-current', 'true')
  })

  it('abre a conversa indicada na URL', async () => {
    stubApi()
    renderPage('/inbox?conversa=11')
    expect(await screen.findByRole('list', { name: 'Mensagens' })).toBeInTheDocument()
    expect(screen.getByText(/Janela de 24 h aberta até/)).toBeInTheDocument()
  })

  it('mostra lista vazia', async () => {
    stubApi({ conversations: () => json({ items: [], total: 0, page: 1, page_size: 30 }) })
    renderPage()
    expect(await screen.findByText('Nenhuma conversa ainda')).toBeInTheDocument()
  })

  it('mostra erro da lista e permite tentar de novo', async () => {
    stubApi({ conversations: () => json({ error: { code: 'x', message: 'Falhou' } }, 403) })
    renderPage()
    expect(await screen.findByRole('button', { name: /tentar/i })).toBeInTheDocument()
  })

  it('mostra erro ao carregar as mensagens', async () => {
    stubApi({ messages: () => json({ error: { code: 'x', message: 'Falhou' } }, 403) })
    renderPage('/inbox?conversa=11')
    expect(await screen.findByRole('button', { name: /tentar/i })).toBeInTheDocument()
  })

  it('envia a busca para a API', async () => {
    const fetchMock = stubApi()
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('list', { name: 'Conversas' })
    await user.type(screen.getByRole('textbox', { name: /Buscar conversa/ }), '4120')
    await vi.waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL(String(input)))
      expect(urls.some((u) => u.pathname === '/conversations' && u.searchParams.get('q') === '4120')).toBe(
        true,
      )
    })
  })
})

const CAMPAIGN_A = {
  campaign_recipient_id: 104,
  campaign_id: 8,
  campaign_name: 'Lembrete sintético',
  sent_at: '2026-11-13T16:55:16Z',
}
const CAMPAIGN_B = { ...CAMPAIGN_A, campaign_recipient_id: 205, campaign_id: 9, campaign_name: 'Oferta sintética' }

function inbound(id: number, body: string | null, extra: Record<string, unknown>) {
  return {
    id,
    direction: 'in',
    origin: 'api',
    type: 'text',
    body,
    status: null,
    history_status: null,
    wa_timestamp: `2026-11-13T16:5${id}:42Z`,
    created_at: `2026-11-13T16:5${id}:43Z`,
    needs_review: false,
    correlation: null,
    attribution: null,
    ...extra,
  }
}

const attribution = (state: string, extra: Record<string, unknown> = {}) => ({
  state,
  source: 'time_window',
  campaign: null,
  candidates: [],
  reviewable: false,
  reviewed_at: null,
  ...extra,
})

const ATTRIBUTED = {
  conversation_id: 11,
  total: 7,
  page: 1,
  page_size: 50,
  items: [
    inbound(7, 'ainda vale?', {
      correlation: 'weak',
      attribution: attribution('possible', { candidates: [CAMPAIGN_A, CAMPAIGN_B], reviewable: true }),
    }),
    inbound(6, 'que horas?', {
      correlation: 'weak',
      attribution: attribution('possible', {
        source: null,
        campaign: CAMPAIGN_A,
        candidates: [CAMPAIGN_A],
        reviewable: true,
      }),
    }),
    inbound(5, 'Sessão de fotos??', {
      correlation: 'inferred',
      attribution: attribution('inferred', { campaign: CAMPAIGN_A, candidates: [CAMPAIGN_A], reviewable: true }),
    }),
    inbound(4, 'quanto custa?', {
      correlation: 'ambiguous',
      needs_review: true,
      attribution: attribution('ambiguous', { candidates: [CAMPAIGN_A, CAMPAIGN_B], reviewable: true }),
    }),
    inbound(3, '👍', {
      type: 'reaction',
      correlation: 'strong',
      attribution: attribution('reaction', { source: 'reaction', campaign: CAMPAIGN_A }),
    }),
    inbound(2, 'Quero!', {
      type: 'button',
      correlation: 'strong',
      attribution: attribution('confirmed', { source: 'button', campaign: CAMPAIGN_A }),
    }),
    inbound(1, null, { type: 'reaction', correlation: 'none' }),
  ],
}

function stubReview() {
  const posts: { path: string; body: unknown }[] = []
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const { pathname } = new URL(String(input))
    if ((init?.method ?? 'GET') === 'POST') {
      posts.push({ path: pathname, body: JSON.parse(String(init?.body)) })
      return json(ATTRIBUTED.items[0])
    }
    if (pathname === '/auth/me') return json(USER)
    if (pathname === '/conversations') return json({ items: [CONVERSATION], total: 1, page: 1, page_size: 30 })
    if (pathname === '/conversations/11/messages') return json(ATTRIBUTED)
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return posts
}

describe('InboxPage: atribuição das respostas', () => {
  it('distingue confirmada, reação, possível e ambígua, sem chamar sugestão de confirmação', async () => {
    stubReview()
    renderPage('/inbox?conversa=11')
    const thread = await screen.findByRole('list', { name: 'Mensagens' })
    const [removed, button, reaction, ambiguous, inferred] = within(thread).getAllByRole('listitem')
    expect(removed).toHaveTextContent('[Reação removida]')
    expect(within(removed).queryByRole('button')).not.toBeInTheDocument()
    expect(button).toHaveTextContent('Resposta confirmada à campanha «Lembrete sintético»')
    expect(within(button).queryByRole('button')).not.toBeInTheDocument()
    expect(reaction).toHaveTextContent('Reagiu com 👍')
    expect(reaction).toHaveTextContent('Reação à mensagem da campanha «Lembrete sintético»')
    expect(ambiguous).toHaveTextContent('Resposta ambígua: aguardando revisão')
    expect(within(ambiguous).getByRole('button', { name: 'É resposta a «Oferta sintética»' })).toBeInTheDocument()
    expect(inferred).toHaveTextContent('Possível resposta à campanha «Lembrete sintético»')
    expect(inferred).not.toHaveTextContent('confirmada')
  })

  it('confirma uma possível resposta e escolhe a campanha de uma ambígua', async () => {
    const posts = stubReview()
    const user = userEvent.setup()
    renderPage('/inbox?conversa=11')
    const thread = await screen.findByRole('list', { name: 'Mensagens' })
    const items = within(thread).getAllByRole('listitem')
    await user.click(within(items[4]).getByRole('button', { name: 'Confirmar resposta' }))
    await user.click(within(items[3]).getByRole('button', { name: 'É resposta a «Oferta sintética»' }))
    await user.click(within(items[3]).getByRole('button', { name: 'Não é resposta' }))
    await vi.waitFor(() => expect(posts).toHaveLength(3))
    expect(posts[0]).toEqual({
      path: '/messages/5/attribution',
      body: { decision: 'confirm', campaign_recipient_id: 104 },
    })
    expect(posts[1]).toEqual({
      path: '/messages/4/attribution',
      body: { decision: 'confirm', campaign_recipient_id: 205 },
    })
    expect(posts[2]).toEqual({ path: '/messages/4/attribution', body: { decision: 'reject' } })
  })

  it('mostra as candidatas de uma possível com várias campanhas e rotula a classificação antiga', async () => {
    const posts = stubReview()
    const user = userEvent.setup()
    renderPage('/inbox?conversa=11')
    const thread = await screen.findByRole('list', { name: 'Mensagens' })
    const items = within(thread).getAllByRole('listitem')
    const [legacy, several] = [items[5], items[6]]
    expect(legacy).toHaveTextContent(
      'Talvez relacionada à campanha «Lembrete sintético» (sem citação; classificada pela regra anterior)',
    )
    expect(within(legacy).getByRole('button', { name: 'Confirmar resposta' })).toBeInTheDocument()
    expect(several).toHaveTextContent('Talvez relacionada a uma das campanhas abaixo')
    expect(several).not.toHaveTextContent('da campanha')
    expect(within(several).queryByRole('button', { name: 'Confirmar resposta' })).not.toBeInTheDocument()
    await user.click(within(several).getByRole('button', { name: 'É resposta a «Lembrete sintético»' }))
    await vi.waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0]).toEqual({
      path: '/messages/7/attribution',
      body: { decision: 'confirm', campaign_recipient_id: 104 },
    })
  })
})
