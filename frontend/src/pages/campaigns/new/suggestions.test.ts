import {
  buildButtonSlots,
  isQuickReply,
  isOptOutButton,
  suggestMediaColumn,
  suggestOutcome,
  suggestTemplateColumns,
  suggestVariableColumn,
} from './suggestions'

const EXAMPLE_HEADERS = [
  'telefone',
  'nome',
  'opt_in',
  'template',
  'idioma',
  'var1',
  'var2',
  'var3',
  'imagem_url',
  'segmento',
]

function buttons(...texts: string[]) {
  return { buttons: texts.map((text, index) => ({ index, text })) }
}

describe('colunas', () => {
  it('reconhece as colunas do CSV de exemplo', () => {
    expect(suggestTemplateColumns(EXAMPLE_HEADERS)).toEqual({
      column: 'template',
      languageColumn: 'idioma',
    })
    expect(suggestMediaColumn(EXAMPLE_HEADERS)).toBe('imagem_url')
  })

  it('sem par, não inventa coluna', () => {
    expect(suggestTemplateColumns(['telefone'])).toEqual({ column: null, languageColumn: null })
    expect(suggestMediaColumn(['telefone'])).toBeNull()
  })

  it('variável posicional procura varN', () => {
    expect(suggestVariableColumn('2', 'POSITIONAL', EXAMPLE_HEADERS)).toBe('var2')
    expect(suggestVariableColumn('9', 'POSITIONAL', EXAMPLE_HEADERS)).toBeNull()
  })

  it('variável nomeada procura o nome, sem depender de caixa ou acento', () => {
    expect(suggestVariableColumn('nome', 'NAMED', EXAMPLE_HEADERS)).toBe('nome')
    expect(suggestVariableColumn('data_evento', 'NAMED', ['Data Evento'])).toBe('Data Evento')
  })
})

describe('desfecho sugerido', () => {
  it.each([
    ['Parar promoções', 'opt_out'],
    ['SAIR', 'opt_out'],
    ['Quero sair da lista', 'opt_out'],
    ['Descadastrar', 'opt_out'],
    ['Não, obrigado', 'rejection'],
    ['Agora não', 'rejection'],
    ['NÃO', 'rejection'],
    ['Quero minhas fotos', 'photos'],
    ['Ver foto', 'photos'],
    ['Quero!', 'interest'],
    ['Quero saber', 'interest'],
  ])('%s → %s', (text, outcome) => {
    expect(suggestOutcome(text)).toBe(outcome)
  })

  it('não confunde parte de palavra com descadastramento', () => {
    expect(isOptOutButton('Assaírama')).toBe(false)
    expect(isOptOutButton('Reparar')).toBe(false)
    expect(suggestOutcome('Nãozinho')).toBe('interest')
  })
})

describe('botões por índice', () => {
  it('um template: desfecho de cada botão e opt-out identificado', () => {
    expect(buildButtonSlots([buttons('Quero', 'Agora não', 'Parar promoções')])).toEqual([
      { index: 0, texts: ['Quero'], outcome: 'interest', optOut: false, replyable: true, external: [] },
      { index: 1, texts: ['Agora não'], outcome: 'rejection', optOut: false, replyable: true, external: [] },
      { index: 2, texts: ['Parar promoções'], outcome: 'opt_out', optOut: true, replyable: true, external: [] },
    ])
  })

  describe('por tipo de botão (UX-01B.1)', () => {
    const typed = (...items: [string, string][]) => ({
      buttons: items.map(([type, text], index) => ({ index, type, text })),
    })

    it('só resposta rápida: todos classificáveis', () => {
      const slots = buildButtonSlots([typed(['QUICK_REPLY', 'Quero'], ['QUICK_REPLY', 'Parar promoções'])])
      expect(slots.map(({ replyable, external, optOut }) => ({ replyable, external, optOut }))).toEqual([
        { replyable: true, external: [], optOut: false },
        { replyable: true, external: [], optOut: true },
      ])
    })

    it('só URL ou só telefone: ação externa, sem opt-out mesmo com palavra de descadastro', () => {
      expect(buildButtonSlots([typed(['URL', 'Sair do site'])])[0]).toMatchObject({
        replyable: false,
        external: ['URL'],
        optOut: false,
      })
      expect(buildButtonSlots([typed(['PHONE_NUMBER', 'Ligar'])])[0]).toMatchObject({
        replyable: false,
        external: ['PHONE_NUMBER'],
      })
    })

    it('misto no mesmo índice entre templates: classificável, avisando a ação externa', () => {
      const slots = buildButtonSlots([typed(['QUICK_REPLY', 'Quero']), typed(['URL', 'Ver site'])])
      expect(slots[0]).toMatchObject({ replyable: true, external: ['URL'], texts: ['Quero', 'Ver site'] })
    })

    it('o tipo não muda texto nem sugestão, que formam a assinatura e o button_outcomes já enviados', () => {
      const untyped = buildButtonSlots([buttons('Quero', 'Ver site')])
      const withTypes = buildButtonSlots([typed(['QUICK_REPLY', 'Quero'], ['URL', 'Ver site'])])
      expect(withTypes.map(({ index, texts, outcome }) => ({ index, texts, outcome }))).toEqual(
        untyped.map(({ index, texts, outcome }) => ({ index, texts, outcome })),
      )
    })

    it('tipo em minúsculas também é resposta rápida', () => {
      expect(isQuickReply('quick_reply')).toBe(true)
      expect(isQuickReply('URL')).toBe(false)
      expect(isQuickReply(undefined)).toBe(true)
    })
  })

  it('templates com o mesmo sentido no índice mantêm a sugestão', () => {
    const [slot] = buildButtonSlots([buttons('Quero!'), buttons('Quero saber')])
    expect(slot).toMatchObject({ texts: ['Quero!', 'Quero saber'], outcome: 'interest' })
  })

  it('índice que muda de sentido entre templates fica sem desfecho e marca o opt-out', () => {
    const slots = buildButtonSlots([
      buttons('Quero minhas fotos', 'Agora não', 'Parar promoções'),
      buttons('Quero!', 'Não, obrigado', 'Parar promoções'),
      buttons('Quero saber', 'Parar promoções'),
    ])
    expect(slots[0].outcome).toBeNull()
    expect(slots[1]).toMatchObject({ outcome: null, optOut: true })
    expect(slots[2]).toMatchObject({ outcome: 'opt_out', optOut: true })
  })
})
