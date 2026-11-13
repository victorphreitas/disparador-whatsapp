import { render, screen, within } from '@testing-library/react'

import { Providers } from '@/app/Providers'
import { setToken } from '@/auth/tokenStore'

import { bodytechFunnel } from './funnelFixture'
import { FunnelTab } from './FunnelTab'

function stub(body: unknown) {
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const { pathname } = new URL(String(input))
      if (pathname === '/campaigns/7/funnel') return new Response(JSON.stringify(body))
      return new Response('{}', { status: 404 })
    }),
  )
}

function renderTab() {
  setToken('valido')
  return render(
    <Providers>
      <FunnelTab campaignId={7} live={false} />
    </Providers>,
  )
}

const row = (region: HTMLElement, label: string) => within(region).getByText(label).closest('div') as HTMLElement

describe('FunnelTab', () => {
  it('mostra as taxas oficiais do cenário Bodytech com o denominador de cada uma', async () => {
    stub(bodytechFunnel())
    renderTab()
    const funnel = await screen.findByRole('region', { name: 'Funil' })
    expect(within(row(funnel, 'Entregues (confirmadas)')).getByText('79,3% das aceitas')).toBeInTheDocument()
    expect(within(row(funnel, 'Responderam (confirmadas)')).getByText('18,8% das entregues')).toBeInTheDocument()
    expect(within(row(funnel, 'Interesse')).getByText('13% das entregues')).toBeInTheDocument()
    expect(within(row(funnel, 'Interesse')).getByText('69,2% das respostas')).toBeInTheDocument()
    expect(within(row(funnel, 'Rejeição')).getByText('5,8% das entregues')).toBeInTheDocument()
    const indicative = screen.getByRole('region', { name: 'Indicativo, fora da cadeia de conversão' })
    expect(within(indicative).getByText('29% das entregues')).toBeInTheDocument()
  })

  it('separa inferidas, fracas e revisão das taxas, e nunca mostra custo estimado como real', async () => {
    stub(bodytechFunnel())
    renderTab()
    const outside = await screen.findByRole('region', { name: 'Fora das taxas' })
    expect(within(row(outside, 'Entrega inferida')).getByText('2')).toBeInTheDocument()
    expect(within(outside).getByText('2 respostas de mensagens sem confirmação de entrega')).toBeInTheDocument()
    expect(within(row(outside, 'Respostas possivelmente relacionadas')).getByText('3')).toBeInTheDocument()
    const cost = screen.getByRole('region', { name: 'Custo' })
    expect(within(cost).getByText(/Estimativa pela tabela de preços/)).toBeInTheDocument()
    expect(within(row(cost, 'Custo real')).getByText('Indisponível')).toBeInTheDocument()
    expect(within(cost).queryByText(/real.*US\$/)).not.toBeInTheDocument()
    const unknown = screen.getByText('Resultado desconhecido').closest('div') as HTMLElement
    expect(within(unknown).getByText('1')).toBeInTheDocument()
  })

  it('separa respostas confirmadas, inferidas, ambíguas e reações, contando cada contato uma vez', async () => {
    stub(bodytechFunnel())
    renderTab()
    const funnel = await screen.findByRole('region', { name: 'Funil' })
    expect(within(row(funnel, 'Responderam (confirmadas)')).getByText(/12 com citação ou botão/)).toBeInTheDocument()
    expect(within(row(funnel, 'Responderam (confirmadas)')).getByText(/1 pela equipe/)).toBeInTheDocument()
    const replies = screen.getByRole('region', { name: 'Respostas identificadas' })
    expect(within(replies).getByText(/últimas 24 h; indicam, mas não confirmam/)).toBeInTheDocument()
    expect(within(row(replies, 'Confirmadas')).getByText('13')).toBeInTheDocument()
    expect(within(row(replies, 'Inferidas (sem citação)')).getByText('5')).toBeInTheDocument()
    expect(within(row(replies, 'Inferidas (sem citação)')).getByText(/^7,[23]% das entregues$/)).toBeInTheDocument()
    expect(within(row(replies, 'Total identificado (confirmadas + inferidas)')).getByText('18')).toBeInTheDocument()
    expect(within(row(replies, 'Reagiram')).getByText('4')).toBeInTheDocument()
    expect(within(replies).getByText('2 (1 contatos)')).toBeInTheDocument()
    const outside = screen.getByRole('region', { name: 'Fora das taxas' })
    expect(within(row(outside, 'Conflitos de evidência, aguardando revisão')).getByText('1')).toBeInTheDocument()
    // A inferida nunca entra na etapa "Responderam".
    expect(within(row(funnel, 'Responderam (confirmadas)')).getByText('13')).toBeInTheDocument()
  })

  it('taxa sem denominador aparece como "—", nunca como 0%', async () => {
    const base = bodytechFunnel()
    const empty = (of: 'delivered' | 'replied') => ({ count: 0, of, rate: null })
    stub(
      bodytechFunnel({
        simulated: false,
        stages: {
          ...base.stages,
          delivered: { count: 0, of: 'accepted', rate: 0, confirmed_only: true },
          replied: empty('delivered'),
          interest: { ...empty('delivered'), over_replied: null },
          rejection: empty('delivered'),
          no_reply: empty('delivered'),
        },
      }),
    )
    renderTab()
    const funnel = await screen.findByRole('region', { name: 'Funil' })
    expect(within(row(funnel, 'Responderam (confirmadas)')).getByText('— (sem entregues)')).toBeInTheDocument()
    expect(within(row(funnel, 'Interesse')).getByText('— das respostas')).toBeInTheDocument()
    expect(within(row(funnel, 'Entregues (confirmadas)')).getByText('0% das aceitas')).toBeInTheDocument()
    expect(screen.queryByText('Simulação')).not.toBeInTheDocument()
  })
})
