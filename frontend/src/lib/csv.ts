import Papa from 'papaparse'

export const MAX_FILE_BYTES = 5 * 1024 * 1024
export const MAX_DATA_ROWS = 20_000
export const PREVIEW_ROWS = 10

export interface CsvPreview {
  headers: string[]
  rows: string[][]
}

/** O arquivo inteiro em memória. Nunca vai para sessionStorage nem para logs. */
export interface CsvContents extends CsvPreview {
  allRows: string[][]
}

export interface ColumnMapping {
  phone: string | null
  name: string | null
  optIn: string | null
  attributes: string[]
}

type SingleRole = 'phone' | 'name' | 'optIn'

const ALIASES: Record<SingleRole, readonly string[]> = {
  phone: ['telefone', 'phone', 'celular', 'whatsapp', 'fone', 'tel', 'numero', 'waid'],
  name: ['nome', 'name', 'cliente', 'contato'],
  optIn: ['optin', 'consentimento', 'aceite'],
}

/** Mesma regra do backend: UTF-8 (com ou sem BOM) e, se não decodificar, Latin-1 byte a byte. */
function decodeCsv(bytes: Uint8Array): string {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    // O rótulo 'latin1' do TextDecoder é windows-1252, que daria outro nome de coluna que o backend.
    let text = ''
    for (const byte of bytes) text += String.fromCharCode(byte)
    return text
  }
}

async function readTable(file: File, preview?: number): Promise<CsvPreview> {
  if (file.size > MAX_FILE_BYTES) throw new Error('O arquivo passa de 5 MB.')
  const text = decodeCsv(new Uint8Array(await file.arrayBuffer()))
  if (!text.trim()) throw new Error('O arquivo está vazio.')

  const { data } = Papa.parse<string[]>(text, {
    preview,
    skipEmptyLines: 'greedy',
    delimitersToGuess: [',', ';', '\t'],
  })
  const [rawHeaders = [], ...rawRows] = data
  const headers = rawHeaders.map((header) => header.trim())
  if (!headers.some(Boolean)) throw new Error('O cabeçalho (primeira linha) está vazio.')

  const duplicated = [...new Set(headers.filter((h, i) => h && headers.indexOf(h) !== i))]
  if (duplicated.length > 0) {
    throw new Error(`Colunas repetidas no cabeçalho: ${duplicated.sort().join(', ')}.`)
  }

  const kept = headers.flatMap((header, index) => (header ? [index] : []))
  return {
    headers: kept.map((index) => headers[index]),
    rows: rawRows.map((row) => kept.map((index) => (row[index] ?? '').trim())),
  }
}

/** Lê o cabeçalho e as primeiras linhas. Erros no formato do backend, em português. */
export function readCsvPreview(file: File): Promise<CsvPreview> {
  return readTable(file, PREVIEW_ROWS + 1)
}

/** Lê tudo, para contar as linhas e resumir colunas. Mesmos limites do backend. */
export async function readCsvContents(file: File): Promise<CsvContents> {
  const { headers, rows } = await readTable(file)
  if (rows.length === 0) throw new Error('O arquivo só tem o cabeçalho: não há linhas de dados.')
  if (rows.length > MAX_DATA_ROWS) throw new Error('O arquivo passa de 20.000 linhas.')
  return { headers, rows: rows.slice(0, PREVIEW_ROWS), allRows: rows }
}

/** "Opt-in" → "optin", "Número" → "numero". */
export function foldHeader(header: string): string {
  return header
    .normalize('NFKD')
    .replace(/[^\p{L}\p{N}]/gu, '')
    .toLowerCase()
}

export function suggestMapping(headers: string[]): ColumnMapping {
  const find = (role: SingleRole) =>
    headers.find((header) => ALIASES[role].includes(foldHeader(header))) ?? null
  return { phone: find('phone'), name: find('name'), optIn: find('optIn'), attributes: [] }
}

/** Cada coluna tem um papel só: escolher para um papel tira dos outros. */
export function assignColumn<T extends ColumnMapping>(
  mapping: T,
  role: SingleRole,
  column: string | null,
): T {
  const clear = (value: string | null) => (value === column ? null : value)
  return {
    ...mapping,
    phone: clear(mapping.phone),
    name: clear(mapping.name),
    optIn: clear(mapping.optIn),
    attributes: mapping.attributes.filter((attribute) => attribute !== column),
    [role]: column,
  }
}

export function toggleAttribute<T extends ColumnMapping>(mapping: T, column: string): T {
  const { attributes } = mapping
  return {
    ...mapping,
    attributes: attributes.includes(column)
      ? attributes.filter((attribute) => attribute !== column)
      : [...attributes, column],
  }
}
