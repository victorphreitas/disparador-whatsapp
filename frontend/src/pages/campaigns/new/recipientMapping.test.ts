import {
  emptyMappingDraft,
  mappedColumns,
  reconcileMapping,
  type RecipientMappingDraft,
  toRecipientMapping,
  uploadSignature,
} from './recipientMapping'

function draft(overrides: Partial<RecipientMappingDraft> = {}): RecipientMappingDraft {
  return {
    ...emptyMappingDraft(),
    phone: 'telefone',
    template: { mode: 'fixed', templateId: 3 },
    ...overrides,
  }
}

describe('toRecipientMapping', () => {
  it('fica null sem telefone ou sem template', () => {
    expect(toRecipientMapping(draft({ phone: null }))).toBeNull()
    expect(toRecipientMapping(draft({ template: { mode: 'fixed', templateId: null } }))).toBeNull()
    expect(
      toRecipientMapping(
        draft({
          template: { mode: 'column', column: null, languageColumn: null, defaultTemplateId: null },
        }),
      ),
    ).toBeNull()
  })

  it('monta o mínimo no formato do backend', () => {
    expect(toRecipientMapping(draft({ name: 'nome', optIn: 'opt_in', attributes: ['loja'] }))).toEqual({
      phone_col: 'telefone',
      name_col: 'nome',
      opt_in_col: 'opt_in',
      attribute_cols: ['loja'],
      template: { mode: 'fixed', template_id: 3 },
      params: null,
      fixed_params: {},
      header_media_col: null,
      header_media_fixed: null,
    })
  })

  it('modo coluna com idioma e template padrão', () => {
    const body = toRecipientMapping(
      draft({
        template: { mode: 'column', column: 'template', languageColumn: 'idioma', defaultTemplateId: 9 },
      }),
    )
    expect(body?.template).toEqual({
      mode: 'column',
      column: 'template',
      language_column: 'idioma',
      template_id: 9,
    })
  })

  it('posicional: colunas na ordem das variáveis', () => {
    const body = toRecipientMapping(
      draft({
        variables: {
          '2': { source: 'column', column: 'var2' },
          '1': { source: 'column', column: 'var1' },
        },
      }),
    )
    expect(body?.params).toEqual({ mode: 'positional', columns: ['var1', 'var2'] })
    expect(body?.fixed_params).toEqual({})
  })

  it('posicional: valor fixo guarda a posição com coluna vazia', () => {
    const body = toRecipientMapping(
      draft({
        variables: {
          '1': { source: 'fixed', value: 'Cluster' },
          '2': { source: 'column', column: 'nome' },
          '3': { source: 'fixed', value: 'sexta' },
        },
      }),
    )
    expect(body?.params).toEqual({ mode: 'positional', columns: ['', 'nome', ''] })
    expect(body?.fixed_params).toEqual({ '1': 'Cluster', '3': 'sexta' })
  })

  it('posicional só com valores fixos não manda params', () => {
    const body = toRecipientMapping(draft({ variables: { '1': { source: 'fixed', value: 'x' } } }))
    expect(body?.params).toBeNull()
    expect(body?.fixed_params).toEqual({ '1': 'x' })
  })

  it('nomeado: mapa de variável para coluna e fixos pelo nome', () => {
    const body = toRecipientMapping(
      draft({
        parameterFormat: 'NAMED',
        variables: {
          nome: { source: 'column', column: 'cliente' },
          data: { source: 'fixed', value: 'amanhã' },
        },
      }),
    )
    expect(body?.params).toEqual({ mode: 'named', map: { nome: 'cliente' } })
    expect(body?.fixed_params).toEqual({ data: 'amanhã' })
  })

  it('nomeado só com fixos não manda params', () => {
    const body = toRecipientMapping(
      draft({ parameterFormat: 'NAMED', variables: { data: { source: 'fixed', value: 'x' } } }),
    )
    expect(body?.params).toBeNull()
  })

  it('valor fixo em branco não vai: o backend aponta a variável vazia', () => {
    const body = toRecipientMapping(draft({ variables: { '1': { source: 'fixed', value: '  ' } } }))
    expect(body?.fixed_params).toEqual({})
  })

  it('header usa no máximo uma das fontes', () => {
    const column = toRecipientMapping(draft({ header: { source: 'column', column: 'imagem_url' } }))
    expect(column).toMatchObject({ header_media_col: 'imagem_url', header_media_fixed: null })

    const fixed = toRecipientMapping(draft({ header: { source: 'fixed', value: ' https://a.com/f.jpg ' } }))
    expect(fixed).toMatchObject({ header_media_col: null, header_media_fixed: 'https://a.com/f.jpg' })

    const none = toRecipientMapping(draft())
    expect(none).toMatchObject({ header_media_col: null, header_media_fixed: null })
  })
})

describe('uploadSignature', () => {
  const file = new File(['x'], 'a.csv', { lastModified: 1 })

  it('é igual para o mesmo arquivo e mapeamento, mesmo com outra ordem de desfechos', () => {
    const a = uploadSignature(file, draft({ outcomes: { '0': 'interest', '1': 'rejection' } }))
    const b = uploadSignature(file, draft({ outcomes: { '1': 'rejection', '0': 'interest' } }))
    expect(a).toBe(b)
  })

  it('muda com o arquivo', () => {
    const other = new File(['xy'], 'a.csv', { lastModified: 1 })
    expect(uploadSignature(file, draft())).not.toBe(uploadSignature(other, draft()))
  })
})

describe('reconcileMapping', () => {
  it('limpa colunas que não existem mais em todas as seções', () => {
    const result = reconcileMapping(
      draft({
        phone: 'telefone',
        template: { mode: 'column', column: 'template', languageColumn: 'idioma', defaultTemplateId: 2 },
        variables: {
          '1': { source: 'column', column: 'var1' },
          '2': { source: 'fixed', value: 'x' },
        },
        header: { source: 'column', column: 'imagem_url' },
      }),
      ['telefone', 'idioma'],
    )
    expect(result.template).toEqual({
      mode: 'column',
      column: null,
      languageColumn: 'idioma',
      defaultTemplateId: 2,
    })
    expect(result.variables).toEqual({
      '1': { source: 'column', column: null },
      '2': { source: 'fixed', value: 'x' },
    })
    expect(result.header).toEqual({ source: 'column', column: null })
  })
})

describe('troca de arquivo', () => {
  it('arquivo com coluna de template sugere o modo coluna', () => {
    const { template } = reconcileMapping(emptyMappingDraft(), ['telefone', 'template', 'idioma'])

    expect(template).toEqual({
      mode: 'column',
      column: 'template',
      languageColumn: 'idioma',
      defaultTemplateId: null,
    })
  })

  it('não troca um template fixo já escolhido', () => {
    const fixed = { mode: 'fixed', templateId: 3 } as const
    const { template } = reconcileMapping({ ...emptyMappingDraft(), template: fixed }, ['template'])

    expect(template).toEqual(fixed)
  })

  it('lista as colunas em uso, sem repetir', () => {
    const columns = mappedColumns({
      ...emptyMappingDraft(),
      phone: 'telefone',
      optIn: 'opt_in',
      attributes: ['segmento'],
      variables: {
        1: { source: 'column', column: 'var1' },
        2: { source: 'column', column: 'var1' },
        3: { source: 'fixed', value: 'x' },
      },
      header: { source: 'column', column: 'imagem_url' },
    })

    expect(columns).toEqual(['telefone', 'opt_in', 'segmento', 'var1', 'imagem_url'])
  })
})
