import type { Template, TemplateDetail } from '@/api/templates'

import { emptyMappingDraft, type RecipientMappingDraft } from './recipientMapping'
import { buildButtonSlots } from './suggestions'
import {
  firstRowPreview,
  inertOutcomeKeys,
  mappingGaps,
  mixesParameterFormats,
  replyableIndices,
  resolveFileTemplates,
  rowPreview,
  selectableTemplates,
  syncMapping,
  variableKeys,
} from './templateMapping'

function template(overrides: Partial<Template> = {}): Template {
  return {
    id: 1,
    provider: 'mock',
    name: 'oferta',
    language: 'pt_BR',
    category: 'MARKETING',
    status: 'APPROVED',
    parameter_format: 'POSITIONAL',
    body_text: 'Oi {{1}}',
    header_type: 'NONE',
    header_param_count: 0,
    body_param_count: 1,
    body_param_names: [],
    buttons: [],
    quality: null,
    rejected_reason: null,
    synced_at: null,
    ...overrides,
  }
}

const detail = (item: Template, issues: string[] = []) => ({ ...item, issues }) as TemplateDetail
const buttons = (...texts: string[]) => texts.map((text, index) => ({ index, text, type: 'QUICK_REPLY' }))

const HEADERS = ['telefone', 'nome', 'template', 'idioma', 'var1', 'var2', 'imagem_url']
const ROW = ['21988887777', 'Ana', 'oferta', '', 'Ana', 'Rio', 'https://x.test/a.jpg']

function draft(changes: Partial<RecipientMappingDraft> = {}): RecipientMappingDraft {
  return { ...emptyMappingDraft(), ...changes }
}
const fixed = (templateId: number): Partial<RecipientMappingDraft> => ({
  template: { mode: 'fixed', templateId },
})
const byColumn: Partial<RecipientMappingDraft> = {
  template: { mode: 'column', column: 'template', languageColumn: 'idioma', defaultTemplateId: null },
}

describe('selectableTemplates', () => {
  it('só aprovado, de marketing ou utilidade e sem pendências', () => {
    const items = [
      template({ id: 1 }),
      template({ id: 2, category: 'UTILITY' }),
      template({ id: 3, category: 'AUTHENTICATION' }),
      template({ id: 4, status: 'PAUSED' }),
      template({ id: 5 }),
      template({ id: 6 }),
    ]
    const details = items.slice(0, 5).map((item) => detail(item, item.id === 5 ? ['Botão de URL'] : []))

    expect(selectableTemplates(items, details).map(({ id }) => id)).toEqual([1, 2])
  })
})

describe('resolveFileTemplates', () => {
  const offer = template({ id: 1, name: 'oferta' })
  const english = template({ id: 2, name: 'oferta', language: 'en_US' })

  it('casa nome e idioma, com pt_BR quando o idioma está vazio', () => {
    const allRows = [ROW, ['2', '', 'oferta', 'en_US', '', '', '']]
    const { templates, missing } = resolveFileTemplates(
      { headers: HEADERS, allRows },
      draft(byColumn),
      [offer, english],
    )

    expect(templates.map(({ id }) => id)).toEqual([1, 2])
    expect(missing).toEqual([])
  })

  it('aponta templates ausentes e linhas sem template', () => {
    const allRows = [
      ['1', '', 'sumiu', 'pt_BR', '', '', ''],
      ['2', '', '', '', '', '', ''],
    ]
    const result = resolveFileTemplates({ headers: HEADERS, allRows }, draft(byColumn), [offer])

    expect(result.missing).toEqual(['sumiu (pt_BR)'])
    expect(result.rowsWithoutTemplate).toBe(1)
  })

  it('célula vazia usa o template padrão', () => {
    const allRows = [['2', '', '', '', '', '', '']]
    const withDefault = draft({
      template: { mode: 'column', column: 'template', languageColumn: null, defaultTemplateId: 1 },
    })

    const result = resolveFileTemplates({ headers: HEADERS, allRows }, withDefault, [offer])

    expect(result).toEqual({ templates: [offer], missing: [], rowsWithoutTemplate: 0 })
  })
})

describe('variáveis', () => {
  it('posicionais: vale a maior contagem e sugere var1, var2', () => {
    const templates = [template({ body_param_count: 1 }), template({ id: 2, body_param_count: 3 })]
    const { variables, parameterFormat } = syncMapping(draft(), templates, HEADERS)

    expect(parameterFormat).toBe('POSITIONAL')
    expect(variableKeys(templates)).toEqual(['1', '2', '3'])
    expect(variables).toEqual({
      1: { source: 'column', column: 'var1' },
      2: { source: 'column', column: 'var2' },
      3: { source: 'column', column: null },
    })
  })

  it('nomeadas: sugere a coluna de mesmo nome', () => {
    const named = template({
      parameter_format: 'NAMED',
      body_param_count: 2,
      body_param_names: ['nome', 'cidade'],
    })
    const { variables, parameterFormat } = syncMapping(draft(), [named], HEADERS)

    expect(parameterFormat).toBe('NAMED')
    expect(variables).toEqual({
      nome: { source: 'column', column: 'nome' },
      cidade: { source: 'column', column: null },
    })
  })

  it('avisa quando o arquivo mistura os dois formatos', () => {
    const named = template({ parameter_format: 'NAMED', body_param_names: ['nome'] })

    expect(mixesParameterFormats([template(), named])).toBe(true)
    expect(mixesParameterFormats([template(), template({ id: 2 })])).toBe(false)
    expect(mixesParameterFormats([template(), { ...named, body_param_count: 0 }])).toBe(false)
  })

  it('mantém o que o usuário escolheu e é idempotente', () => {
    const start = draft({ variables: { 1: { source: 'fixed', value: 'amigo' } } })
    const once = syncMapping(start, [template()], HEADERS)

    expect(once.variables).toEqual({ 1: { source: 'fixed', value: 'amigo' } })
    expect(syncMapping(once, [template()], HEADERS)).toEqual(once)
  })
})

describe('cabeçalho', () => {
  it('mídia sugere a coluna de imagem', () => {
    const { header } = syncMapping(draft(), [template({ header_type: 'IMAGE' })], HEADERS)

    expect(header).toEqual({ source: 'column', column: 'imagem_url' })
  })

  it('texto com variável pede valor, sem sugerir a coluna de mídia', () => {
    const textual = template({ header_type: 'TEXT', header_param_count: 1 })

    expect(syncMapping(draft(), [textual], HEADERS).header).toEqual({ source: 'column', column: null })
  })

  it('texto sem variável não pede nada', () => {
    const plain = template({ header_type: 'TEXT' })
    const start = draft({ header: { source: 'column', column: 'imagem_url' } })

    expect(syncMapping(start, [plain], HEADERS).header).toEqual({ source: 'none' })
  })
})

describe('desfechos', () => {
  const twoButtons = template({ buttons: buttons('Tenho interesse', 'Parar promoções') })

  it('sugere pelo texto', () => {
    expect(syncMapping(draft(), [twoButtons], HEADERS).outcomes).toEqual({
      0: 'interest',
      1: 'opt_out',
    })
  })

  it('não apaga a escolha do usuário enquanto os botões forem os mesmos', () => {
    const once = syncMapping(draft(), [twoButtons], HEADERS)
    const edited = { ...once, outcomes: { ...once.outcomes, 1: 'other' as const } }

    expect(syncMapping(edited, [twoButtons], HEADERS).outcomes[1]).toBe('other')
  })

  it('refaz a sugestão quando os botões mudam', () => {
    const once = syncMapping(draft(), [twoButtons], HEADERS)
    const edited = { ...once, outcomes: { 0: 'other' as const } }
    const other = template({ id: 2, buttons: buttons('Quero fotos') })

    expect(syncMapping(edited, [other], HEADERS).outcomes).toEqual({ 0: 'photos' })
  })

  it('índice divergente fica de fora, mas o selo de descadastro continua', () => {
    const first = template({ buttons: buttons('Tenho interesse', 'Não, obrigado') })
    const second = template({ id: 2, buttons: buttons('Tenho interesse', 'Parar promoções') })
    const templates = [first, second]

    expect(syncMapping(draft(), templates, HEADERS).outcomes).toEqual({ 0: 'interest' })
    expect(buildButtonSlots(templates)[1]).toMatchObject({ outcome: null, optOut: true })
  })
})

describe('firstRowPreview', () => {
  const csv = { headers: HEADERS, rows: [ROW] }

  it('monta a prévia posicional com coluna e valor fixo', () => {
    const item = template({ body_param_count: 2 })
    const input = firstRowPreview(
      csv,
      draft({
        ...fixed(1),
        variables: {
          1: { source: 'column', column: 'nome' },
          2: { source: 'fixed', value: 'amigo' },
        },
      }),
      [item],
    )

    expect(input).toEqual({ template: item, body: { params: ['Ana', 'amigo'], header_value: null } })
  })

  it('monta a prévia nomeada', () => {
    const item = template({ parameter_format: 'NAMED', body_param_names: ['nome'] })
    const input = firstRowPreview(
      csv,
      draft({ ...fixed(1), variables: { nome: { source: 'column', column: 'nome' } } }),
      [item],
    )

    expect(input?.body.params).toEqual({ nome: 'Ana' })
  })

  it('no modo coluna usa o template da 1ª linha e o valor do cabeçalho', () => {
    const item = template({ header_type: 'IMAGE', body_param_count: 0 })
    const input = firstRowPreview(
      csv,
      draft({ ...byColumn, header: { source: 'column', column: 'imagem_url' } }),
      [item],
    )

    expect(input?.body.header_value).toBe('https://x.test/a.jpg')
  })

  it('sem template, sem prévia', () => {
    expect(firstRowPreview(csv, draft(), [template()])).toBeNull()
  })
})

describe('rowPreview', () => {
  const csv = {
    headers: HEADERS,
    allRows: [ROW, ['21988887778', 'Bia', 'sumiu', 'en_US', 'Bia', '', ''], ['21988887779', 'Caio', '', '', 'Caio', '', '']],
  }

  it('monta a linha pedida, não só a 1ª', () => {
    const item = template()
    const preview = rowPreview(csv, draft({ ...fixed(1), variables: { 1: { source: 'column', column: 'nome' } } }), [item], 2)

    expect(preview).toEqual({ kind: 'ready', input: { template: item, body: { params: ['Caio'], header_value: null } } })
  })

  it('diz por que a linha não tem prévia', () => {
    const item = template()
    expect(rowPreview(csv, draft(), [item], 0)).toEqual({ kind: 'choose_template' })
    expect(rowPreview(csv, draft({ template: { mode: 'column', column: null, languageColumn: 'idioma', defaultTemplateId: null } }), [item], 0)).toEqual({
      kind: 'choose_column',
    })
    expect(rowPreview(csv, draft(byColumn), [item], 1)).toEqual({ kind: 'missing_template', label: 'sumiu (en_US)' })
    expect(rowPreview(csv, draft(byColumn), [item], 2)).toEqual({ kind: 'no_template' })
    expect(rowPreview(csv, draft(fixed(1)), [item], 9)).toEqual({ kind: 'no_row' })
  })

  it('no modo coluna, célula vazia usa o template padrão', () => {
    const item = template()
    const withDefault = draft({ template: { mode: 'column', column: 'template', languageColumn: 'idioma', defaultTemplateId: 1 } })
    expect(rowPreview(csv, withDefault, [item], 2)).toMatchObject({ kind: 'ready' })
  })
})

describe('UX-01B.2: desfechos só para resposta rápida', () => {
  const typed = (...items: [string, string][]) =>
    items.map(([type, text], index) => ({ index, type, text }))
  const quick = template({ id: 1, name: 'so_resposta', buttons: typed(['QUICK_REPLY', 'Quero'], ['QUICK_REPLY', 'Parar promoções']) })
  const link = template({ id: 2, name: 'so_link', buttons: typed(['URL', 'Ver site']) })
  const phone = template({ id: 3, name: 'so_telefone', buttons: typed(['PHONE_NUMBER', 'Ligar']) })
  const mixed = template({
    id: 4,
    name: 'misto',
    buttons: typed(['QUICK_REPLY', 'Quero'], ['URL', 'Ver site'], ['PHONE_NUMBER', 'Ligar'], ['QUICK_REPLY', 'Parar promoções']),
  })
  const all = [quick, link, phone, mixed]
  const indices = (id: number) => replyableIndices(null, draft(fixed(id)), all)

  it('template único: só os índices de resposta rápida', () => {
    expect(indices(1)).toEqual(new Set(['0', '1']))
    expect(indices(2)).toEqual(new Set())
    expect(indices(3)).toEqual(new Set())
    expect(indices(4)).toEqual(new Set(['0', '3']))
  })

  it('sugestão não cria desfecho para link nem ligação', () => {
    expect(syncMapping(draft(fixed(4)), [mixed], HEADERS).outcomes).toEqual({ 0: 'interest', 3: 'opt_out' })
    expect(syncMapping(draft(fixed(2)), [link], HEADERS).outcomes).toEqual({})
    expect(syncMapping(draft(fixed(3)), [phone], HEADERS).outcomes).toEqual({})
  })

  describe('modo coluna', () => {
    const rows = (...names: string[]) => names.map((name) => ['21988887777', 'Ana', name, '', 'Ana', '', ''])
    const csvOf = (...names: string[]) => ({ headers: HEADERS, allRows: rows(...names) })
    // Índice 0: resposta rápida em `so_resposta` e link em `link_primeiro`.
    const sameIndex = template({ id: 5, name: 'link_primeiro', buttons: typed(['URL', 'Ver site'], ['QUICK_REPLY', 'Quero']) })

    it('basta um template usado ter resposta rápida no índice para manter o desfecho', () => {
      expect(replyableIndices(csvOf('so_resposta', 'link_primeiro'), draft(byColumn), [quick, sameIndex])).toEqual(
        new Set(['0', '1']),
      )
    })

    it('índice sem resposta rápida em nenhum template usado não tem desfecho', () => {
      expect(replyableIndices(csvOf('so_link', 'so_telefone'), draft(byColumn), all)).toEqual(new Set())
    })

    it('só contam os templates que as linhas usam de fato', () => {
      expect(replyableIndices(csvOf('so_link'), draft(byColumn), all)).toEqual(new Set())
    })

    it('template desconhecido, coluna não escolhida ou arquivo ausente: não identifica', () => {
      expect(replyableIndices(csvOf('so_resposta', 'sumiu'), draft(byColumn), all)).toBeNull()
      expect(
        replyableIndices(csvOf('so_resposta'), draft({ template: { mode: 'column', column: null, languageColumn: null, defaultTemplateId: null } }), all),
      ).toBeNull()
      expect(replyableIndices(null, draft(byColumn), all)).toBeNull()
    })
  })

  it('template fixo ausente da lista ou não escolhido: não identifica', () => {
    expect(indices(99)).toBeNull()
    expect(replyableIndices(null, draft(), all)).toBeNull()
  })

  it('rascunho antigo: tira só os desfechos sem efeito, preservando os de resposta rápida', () => {
    const synced = syncMapping(draft(fixed(4)), [mixed], HEADERS)
    const legacy = { ...synced, outcomes: { 0: 'rejection', 1: 'interest', 2: 'interest', 3: 'other' } as const }

    const normalized = syncMapping(legacy, [mixed], HEADERS, indices(4))

    expect(normalized.outcomes).toEqual({ 0: 'rejection', 3: 'other' })
    expect(normalized.buttonsSignature).toBe(synced.buttonsSignature)
    expect(inertOutcomeKeys(legacy.outcomes, indices(4))).toEqual(['1', '2'])
  })

  it('sem identificação segura, nada é removido', () => {
    const synced = syncMapping(draft(fixed(4)), [mixed], HEADERS)
    const legacy = { ...synced, outcomes: { 0: 'interest', 1: 'interest' } as const }

    expect(syncMapping(legacy, [mixed], HEADERS, null).outcomes).toEqual(legacy.outcomes)
    expect(inertOutcomeKeys(legacy.outcomes, null)).toEqual([])
  })

  it('template fora da lista não troca desfechos nem assinatura pelas sugestões de uma lista vazia', () => {
    const synced = syncMapping(draft(fixed(4)), [mixed], HEADERS)
    const unknown = syncMapping({ ...synced, template: { mode: 'fixed', templateId: 99 } }, [], HEADERS, null)

    expect(unknown.outcomes).toEqual(synced.outcomes)
    expect(unknown.buttonsSignature).toBe(synced.buttonsSignature)
  })

  it('índice sem botão no template também é desfecho sem efeito', () => {
    expect(inertOutcomeKeys({ 0: 'interest', 7: 'interest' }, indices(1))).toEqual(['7'])
  })
})

describe('mappingGaps', () => {
  it('lista o que falta', () => {
    const gaps = mappingGaps(
      draft({
        phone: null,
        variables: { 1: { source: 'column', column: null } },
        header: { source: 'fixed', value: 'http://inseguro' },
      }),
      [template({ header_type: 'IMAGE' })],
    )

    expect(gaps).toEqual([
      'Escolha a coluna do telefone.',
      'Escolha o template.',
      'Defina a variável {{1}}.',
      'A URL do cabeçalho precisa começar com https://.',
    ])
  })

  it('não reclama de mapeamento completo', () => {
    expect(mappingGaps(draft({ phone: 'telefone', ...fixed(1) }), [template()])).toEqual([])
  })
})
