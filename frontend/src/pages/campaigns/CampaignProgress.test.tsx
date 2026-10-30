import { render, screen, within } from '@testing-library/react'

import { CampaignProgress } from './CampaignProgress'
import { summarizeProgress } from './campaignProgress'

describe('summarizeProgress', () => {
  it('conta enviadas como aceitas e ignora as linhas puladas nas válidas', () => {
    expect(
      summarizeProgress({ skipped: 5, queued: 2, sent: 3, delivered: 4, read: 1, failed: 2 }),
    ).toEqual({ valid: 12, sent: 8, failed: 2, percent: (8 / 12) * 100 })
  })

  it('sem válidas fica em zero, sem dividir por zero', () => {
    expect(summarizeProgress({ skipped: 3 })).toEqual({ valid: 0, sent: 0, failed: 0, percent: 0 })
    expect(summarizeProgress({}).percent).toBe(0)
  })

  it('chega a 100% quando todas foram enviadas', () => {
    expect(summarizeProgress({ delivered: 10 }).percent).toBe(100)
  })
})

describe('CampaignProgress', () => {
  it('mostra barra, percentual e os dez contadores em português', () => {
    render(<CampaignProgress counts={{ queued: 1200, sent: 300, delivered: 300, failed: 5 }} />)

    const region = screen.getByRole('region', { name: 'Progresso do envio' })
    expect(within(region).getByText('600 de 1.805 enviadas')).toBeInTheDocument()
    expect(within(region).getByText('33,2%')).toBeInTheDocument()
    expect(within(region).getByRole('progressbar')).toBeInTheDocument()
    expect(within(region).getAllByRole('term').map((term) => term.textContent)).toEqual([
      'Na fila',
      'Enviando',
      'Enviada',
      'Entregue',
      'Lida',
      'Falhou',
      'Adiada',
      'Suprimido',
      'Desconhecido',
      'Cancelada',
    ])
    expect(within(region).getByText('Na fila').nextSibling).toHaveTextContent('1.200')
  })

  it('status ausente aparece como zero', () => {
    render(<CampaignProgress counts={{}} />)

    expect(screen.getByText('Lida').nextSibling).toHaveTextContent('0')
  })
})
