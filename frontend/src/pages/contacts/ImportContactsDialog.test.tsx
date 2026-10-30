import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { Dialog, DialogContent } from '@/components/ui/dialog'

import { invalidRowsCsv, readCsvPreview, suggestMapping } from './csvImport'
import { ImportFlow } from './ImportContactsDialog'

const CSV = [
  'Telefone;Nome;Opt-in;segmento;loja',
  ...Array.from({ length: 12 }, (_, i) => `2198765430${i};Cliente ${i};sim;academia;Leblon`),
].join('\n')

const REPORT = {
  created: 9,
  updated: 2,
  skipped: 1,
  opt_out_preserved: 1,
  invalid: [{ row: 4, phone: '123', reason: 'número muito curto' }],
  warnings: [],
  encoding: 'utf-8',
  delimiter: ';',
}

function csvFile(content: BlobPart = CSV) {
  return new File([content], 'contatos.csv', { type: 'text/csv' })
}

function stubImport(response: () => Response) {
  const fetchMock = vi.fn<typeof fetch>(async () => response())
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderFlow() {
  const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <Dialog open>
        <DialogContent>
          <ImportFlow onClose={() => {}} />
        </DialogContent>
      </Dialog>
    </QueryClientProvider>,
  )
}

async function pickColumn(user: ReturnType<typeof userEvent.setup>, label: string, option: string) {
  await user.click(screen.getByRole('combobox', { name: label }))
  await user.click(await screen.findByRole('option', { name: option }))
}

async function uploadFile(user: ReturnType<typeof userEvent.setup>, file = csvFile()) {
  await user.upload(screen.getByLabelText('Arquivo CSV'), file)
}

describe('fluxo de mapeamento de colunas', () => {
  it('mostra só as 10 primeiras linhas e sugere as colunas pelo nome', async () => {
    const user = userEvent.setup()
    renderFlow()

    await uploadFile(user)

    await screen.findByRole('combobox', { name: 'Telefone' })
    const table = screen.getByRole('table')
    expect(within(table).getAllByRole('row')).toHaveLength(11)
    expect(within(table).getByText('Cliente 9')).toBeInTheDocument()
    expect(within(table).queryByText('Cliente 10')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Telefone' })).toHaveTextContent('Telefone')
    expect(screen.getByRole('combobox', { name: 'Nome' })).toHaveTextContent('Nome')
    expect(screen.getByRole('combobox', { name: 'Opt-in' })).toHaveTextContent('Opt-in')
  })

  it('envia o arquivo e o mapeamento escolhido e mostra o relatório', async () => {
    const fetchMock = stubImport(() => new Response(JSON.stringify(REPORT), { status: 200 }))
    const user = userEvent.setup()
    renderFlow()
    await uploadFile(user)
    await screen.findByRole('combobox', { name: 'Telefone' })

    await pickColumn(user, 'Nome', 'Não importar')
    await user.click(screen.getByRole('checkbox', { name: 'loja' }))
    await user.click(screen.getByRole('button', { name: 'Importar' }))

    expect(await screen.findByText('Linhas inválidas')).toBeInTheDocument()
    expect(screen.getByText('número muito curto')).toBeInTheDocument()
    expect(screen.getByText('Criados').nextSibling).toHaveTextContent('9')
    expect(screen.getByRole('button', { name: 'Baixar inválidos' })).toBeInTheDocument()

    const [url, init] = fetchMock.mock.calls[0]
    const form = init?.body as FormData
    expect(String(url)).toMatch(/\/contacts\/import$/)
    expect((form.get('file') as File).name).toBe('contatos.csv')
    expect(JSON.parse(form.get('mapping') as string)).toEqual({
      phone_col: 'Telefone',
      name_col: null,
      opt_in_col: 'Opt-in',
      attribute_cols: ['loja'],
    })
  })

  it('não repete coluna: escolher como telefone tira dos outros papéis e dos atributos', async () => {
    const user = userEvent.setup()
    renderFlow()
    await uploadFile(user)
    await screen.findByRole('combobox', { name: 'Telefone' })

    await user.click(screen.getByRole('checkbox', { name: 'loja' }))
    await pickColumn(user, 'Nome', 'loja')
    expect(screen.queryByRole('checkbox', { name: 'loja' })).not.toBeInTheDocument()

    await pickColumn(user, 'Telefone', 'loja')
    expect(screen.getByRole('combobox', { name: 'Nome' })).toHaveTextContent('Não importar')
    expect(screen.getByRole('combobox', { name: 'Telefone' })).toHaveTextContent('loja')
  })

  it('exige coluna de telefone antes de importar', async () => {
    const user = userEvent.setup()
    renderFlow()
    await uploadFile(user, csvFile('celular_cliente,nome\n21987654301,Ana\n'))
    await screen.findByRole('combobox', { name: 'Telefone' })

    expect(screen.getByRole('button', { name: 'Importar' })).toBeDisabled()

    await pickColumn(user, 'Telefone', 'celular_cliente')
    expect(screen.getByRole('button', { name: 'Importar' })).toBeEnabled()
  })

  it('mostra o erro da API e deixa corrigir', async () => {
    stubImport(
      () =>
        new Response(
          JSON.stringify({ error: { code: 'invalid_csv', message: 'O arquivo passa de 20.000 linhas.' } }),
          { status: 422 },
        ),
    )
    const user = userEvent.setup()
    renderFlow()
    await uploadFile(user)
    await screen.findByRole('combobox', { name: 'Telefone' })

    await user.click(screen.getByRole('button', { name: 'Importar' }))

    expect(await screen.findByText('O arquivo passa de 20.000 linhas.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Importar' })).toBeEnabled()
  })

  it('recusa arquivo com colunas repetidas sem sair do upload', async () => {
    const user = userEvent.setup()
    renderFlow()

    await uploadFile(user, csvFile('telefone;nome;nome\n1;2;3\n'))

    expect(await screen.findByText('Colunas repetidas no cabeçalho: nome.')).toBeInTheDocument()
    expect(screen.getByLabelText('Arquivo CSV')).toBeInTheDocument()
  })
})

describe('leitura do CSV', () => {
  it('lê como o backend: Latin-1, sem normalizar para windows-1252', async () => {
    // 0xE7 0xE3 = "çã"; 0x96 é "–" no windows-1252, mas U+0096 no Latin-1 do Python.
    const bytes = new Uint8Array([
      ...new TextEncoder().encode('telefone;op'),
      0xe7,
      0xe3,
      0x96,
      0x6f,
      0x0a,
      0x31,
      0x3b,
      0x32,
    ])

    const { headers } = await readCsvPreview(csvFile(bytes))

    expect(headers).toEqual(['telefone', 'opçã\u0096o'])
  })

  it('tira BOM, espaços e colunas sem nome', async () => {
    const { headers, rows } = await readCsvPreview(csvFile('﻿ telefone ;;nome\n 1 ;x; Ana \n'))

    expect(headers).toEqual(['telefone', 'nome'])
    expect(rows).toEqual([['1', 'Ana']])
  })

  it('sugere colunas sem depender de acento ou caixa', () => {
    expect(suggestMapping(['NÚMERO', 'Opt_In', 'cliente', 'x'])).toEqual({
      phone: 'NÚMERO',
      name: 'cliente',
      optIn: 'Opt_In',
      attributes: [],
    })
  })

  it('arquivo de inválidos abre no Excel e neutraliza fórmula', () => {
    const csv = invalidRowsCsv([{ row: 3, phone: '=1+1', reason: 'inválido' }])

    expect(csv.startsWith('﻿linha;telefone;motivo')).toBe(true)
    expect(csv).toContain(`3;"'=1+1";inválido`)
  })
})
