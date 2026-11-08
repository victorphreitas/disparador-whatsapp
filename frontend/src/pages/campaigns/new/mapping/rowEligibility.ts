import type { UploadResult } from '@/api/campaigns'
import type { CsvContents } from '@/lib/csv'

type InvalidRow = UploadResult['sample_invalid'][number]

/** O que o relatório da API diz sobre uma linha do arquivo. Nunca é palpite: na dúvida, `unknown`. */
export type RowEligibility =
  /** Sem relatório que valha para o arquivo e o mapeamento atuais. */
  | { kind: 'unvalidated' }
  | { kind: 'excluded'; errors: InvalidRow['errors'] }
  | { kind: 'eligible' }
  /** O relatório não traz esta linha: a amostra é limitada e não fica salva ao recarregar. */
  | { kind: 'unknown' }

/**
 * O backend numera pela linha física do arquivo (cabeçalho = 1) e pula linhas em branco; aqui o índice conta
 * só as linhas de dados. Por isso o número da linha sozinho não basta: a linha também precisa ter o mesmo
 * telefone, como veio no arquivo.
 */
export function rowEligibility(
  csv: Pick<CsvContents, 'headers' | 'allRows'>,
  phoneColumn: string | null,
  index: number,
  result: UploadResult | null,
): RowEligibility {
  if (!result) return { kind: 'unvalidated' }
  const row = csv.allRows[index]
  if (!row) return { kind: 'unknown' }
  // O relatório precisa ser deste arquivo inteiro para dizer algo de cada linha.
  const sameFile = result.total === csv.allRows.length
  if (sameFile && result.skipped === 0) return { kind: 'eligible' }

  const column = phoneColumn === null ? -1 : csv.headers.indexOf(phoneColumn)
  const phone = column < 0 ? null : (row[column] ?? '').trim()
  if (phone === null) return { kind: 'unknown' }

  const candidates = result.sample_invalid.filter((entry) => entry.phone === phone)
  const exact = candidates.find((entry) => entry.row === index + 2)
  if (exact) return { kind: 'excluded', errors: exact.errors }
  const repeated = csv.allRows.filter((other) => (other[column] ?? '').trim() === phone).length > 1
  if (candidates.length === 1 && !repeated) return { kind: 'excluded', errors: candidates[0].errors }

  // Só é elegível com certeza se a amostra tem todas as exclusões e nenhuma é deste telefone.
  const completeSample = result.sample_invalid.length === result.skipped
  if (sameFile && completeSample && candidates.length === 0) return { kind: 'eligible' }
  return { kind: 'unknown' }
}
