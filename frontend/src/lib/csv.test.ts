import { MAX_DATA_ROWS, readCsvContents, readCsvPreview } from './csv'

const csvFile = (content: string) => new File([content], 'lista.csv', { type: 'text/csv' })

describe('readCsvContents', () => {
  it('guarda tudo e deixa só 10 linhas na prévia', async () => {
    const lines = Array.from({ length: 25 }, (_, index) => `2199999${index};sim`)
    const contents = await readCsvContents(csvFile(['telefone;opt_in', ...lines].join('\n')))

    expect(contents.headers).toEqual(['telefone', 'opt_in'])
    expect(contents.rows).toHaveLength(10)
    expect(contents.allRows).toHaveLength(25)
  })

  it('não conta linhas em branco', async () => {
    const contents = await readCsvContents(csvFile('telefone\n1\n\n   \n2\n'))

    expect(contents.allRows).toHaveLength(2)
  })

  it('aceita exatamente o limite de linhas e recusa uma a mais', async () => {
    const lines = (count: number) => `telefone\n${'1\n'.repeat(count)}`

    await expect(readCsvContents(csvFile(lines(MAX_DATA_ROWS)))).resolves.toBeTruthy()
    await expect(readCsvContents(csvFile(lines(MAX_DATA_ROWS + 1)))).rejects.toThrow(
      'O arquivo passa de 20.000 linhas.',
    )
  })

  it('recusa arquivo só com cabeçalho', async () => {
    await expect(readCsvContents(csvFile('telefone;nome\n'))).rejects.toThrow(/não há linhas de dados/)
  })

  it('recusa arquivo vazio', async () => {
    await expect(readCsvContents(csvFile('  \n'))).rejects.toThrow('O arquivo está vazio.')
  })

  it('recusa arquivo acima de 5 MB', async () => {
    await expect(readCsvContents(csvFile('x'.repeat(5 * 1024 * 1024 + 1)))).rejects.toThrow(
      'O arquivo passa de 5 MB.',
    )
  })
})

describe('formatos de arquivo', () => {
  it('lê separador vírgula e remove o BOM', async () => {
    const { headers, allRows } = await readCsvContents(csvFile('\uFEFFtelefone,nome\n1,Ana\n'))

    expect(headers).toEqual(['telefone', 'nome'])
    expect(allRows).toEqual([['1', 'Ana']])
  })

  it('lê Latin-1 sem estragar os acentos', async () => {
    const bytes = Uint8Array.from([...'nome;opt_in\nJoão;não\n'].map((char) => char.charCodeAt(0)))
    const { allRows } = await readCsvContents(new File([bytes], 'latin1.csv'))

    expect(allRows).toEqual([['João', 'não']])
  })

  it('recusa cabeçalho repetido', async () => {
    await expect(readCsvContents(csvFile('nome;nome\n1;2\n'))).rejects.toThrow(
      'Colunas repetidas no cabeçalho: nome.',
    )
  })
})

describe('readCsvPreview', () => {
  it('continua lendo só o começo do arquivo', async () => {
    const preview = await readCsvPreview(csvFile(`telefone\n${'1\n'.repeat(50)}`))

    expect(preview.rows).toHaveLength(10)
  })
})
