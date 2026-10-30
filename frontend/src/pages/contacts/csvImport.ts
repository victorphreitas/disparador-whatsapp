import Papa from 'papaparse'

import type { ImportIssue, ImportMappingBody } from '@/api/contacts'
import type { ColumnMapping } from '@/lib/csv'

export {
  assignColumn,
  type ColumnMapping,
  type CsvPreview,
  PREVIEW_ROWS,
  readCsvPreview,
  suggestMapping,
  toggleAttribute,
} from '@/lib/csv'

export function toImportMapping(mapping: ColumnMapping): ImportMappingBody | null {
  if (!mapping.phone) return null
  return {
    phone_col: mapping.phone,
    name_col: mapping.name,
    opt_in_col: mapping.optIn,
    attribute_cols: mapping.attributes,
  }
}

/** ";" e BOM para abrir direto no Excel em pt-BR; escapeFormulae porque o conteúdo veio de um arquivo. */
export function invalidRowsCsv(invalid: ImportIssue[]): string {
  const csv = Papa.unparse(
    {
      fields: ['linha', 'telefone', 'motivo'],
      data: invalid.map(({ row, phone, reason }) => [row, phone, reason]),
    },
    { delimiter: ';', escapeFormulae: true },
  )
  return `﻿${csv}`
}
