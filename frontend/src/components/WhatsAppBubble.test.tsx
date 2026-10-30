import { render, screen } from '@testing-library/react'

import { parseWhatsAppText } from '@/lib/whatsappText'

import { WhatsAppBubble } from './WhatsAppBubble'

describe('WhatsAppBubble', () => {
  it('mostra valores preenchidos e destaca variável sem valor', () => {
    render(<WhatsAppBubble body="Oi, Ana! Até {{2}}." time="10:42" />)

    expect(screen.getByText(/Oi, Ana!/)).toBeInTheDocument()
    expect(screen.getByText('{{2}}')).toHaveClass('font-mono')
    expect(screen.getByText('10:42')).toBeInTheDocument()
  })

  it('renderiza *negrito* sem os asteriscos e mantém quebras de linha', () => {
    render(<WhatsAppBubble body={'Oferta *imperdível* hoje\nSó *até {{1}}*'} time="10:42" />)

    expect(screen.getByText('imperdível').tagName).toBe('STRONG')
    expect(screen.getByText('{{1}}').closest('strong')).toBeInTheDocument()
    const paragraph = screen.getByText('imperdível').closest('p')
    expect(paragraph?.textContent).toBe('Oferta imperdível hoje\nSó até {{1}}')
    expect(paragraph).toHaveClass('whitespace-pre-wrap')
  })

  it('renderiza botões como chips, rodapé e header de texto', () => {
    render(
      <WhatsAppBubble
        header={{ type: 'TEXT', value: 'Novidade' }}
        body="Corpo"
        footer="Cluster"
        buttons={['Quero', 'Parar promoções']}
        time="10:42"
      />,
    )

    expect(screen.getByText('Novidade')).toBeInTheDocument()
    expect(screen.getByText('Cluster')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Quero',
      'Parar promoções',
    ])
  })

  it('mostra a imagem do header só com URL https e usa marcador caso contrário', () => {
    const { rerender } = render(
      <WhatsAppBubble header={{ type: 'IMAGE', value: 'https://exemplo.com/f.jpg' }} body="x" />,
    )
    expect(screen.getByRole('img')).toHaveAttribute('src', 'https://exemplo.com/f.jpg')

    rerender(<WhatsAppBubble header={{ type: 'IMAGE', value: 'javascript:alert(1)' }} body="x" />)
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(screen.getByText('Imagem')).toBeInTheDocument()
  })

  it('renderiza como texto o que o usuário digitou', () => {
    render(<WhatsAppBubble body="<b>oi</b>" time="10:42" />)

    expect(screen.getByText('<b>oi</b>')).toBeInTheDocument()
  })
})

describe('parseWhatsAppText', () => {
  const bold = (text: string) =>
    parseWhatsAppText(text)
      .filter((segment) => segment.bold)
      .map((segment) => segment.text)

  it('aceita vários negritos e pontuação colada', () => {
    expect(bold('*um* e *dois*, (*três*).')).toEqual(['um', 'dois', 'três'])
  })

  it.each(['2*3*4', '* solto *', 'só * um', 'linha*\n*quebrada', '**'])('não negrita %j', (text) => {
    expect(bold(text)).toEqual([])
  })
})
