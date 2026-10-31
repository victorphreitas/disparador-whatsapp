import type { OutcomeType, RecipientMappingBody } from '@/api/campaigns'
import { type ColumnMapping, suggestMapping } from '@/lib/csv'

import { suggestTemplateColumns } from './suggestions'

export const OUTCOME_LABELS: readonly { value: OutcomeType; label: string }[] = [
  { value: 'interest', label: 'Interesse' },
  { value: 'rejection', label: 'Rejeição' },
  { value: 'photos', label: 'Fotos' },
  { value: 'opt_out', label: 'Opt-out' },
  { value: 'other', label: 'Outro' },
]

export type TemplateChoice =
  | { mode: 'fixed'; templateId: number | null }
  | {
      mode: 'column'
      column: string | null
      languageColumn: string | null
      /** Usado nas linhas com a célula de template vazia. */
      defaultTemplateId: number | null
    }

export type VariableSource =
  | { source: 'column'; column: string | null }
  | { source: 'fixed'; value: string }

export type HeaderSource =
  | { source: 'none' }
  | { source: 'column'; column: string | null }
  | { source: 'fixed'; value: string }

/** O que o usuário escolheu na tela. Pode estar incompleto; `toRecipientMapping` diz quando não está. */
export interface RecipientMappingDraft extends ColumnMapping {
  template: TemplateChoice
  parameterFormat: 'POSITIONAL' | 'NAMED'
  /** Chave = "1", "2"… (posicional) ou o nome da variável. */
  variables: Record<string, VariableSource>
  header: HeaderSource
  outcomes: Record<string, OutcomeType>
  /** Botões a que `outcomes` se refere: se mudarem, as escolhas deixam de fazer sentido. */
  buttonsSignature: string | null
}

export function emptyMappingDraft(): RecipientMappingDraft {
  return {
    phone: null,
    name: null,
    optIn: null,
    attributes: [],
    template: { mode: 'fixed', templateId: null },
    parameterFormat: 'POSITIONAL',
    variables: {},
    header: { source: 'none' },
    outcomes: {},
    buttonsSignature: null,
  }
}

function toTemplate(template: TemplateChoice): RecipientMappingBody['template'] | null {
  if (template.mode === 'fixed') {
    return template.templateId === null ? null : { mode: 'fixed', template_id: template.templateId }
  }
  if (!template.column) return null
  return {
    mode: 'column',
    column: template.column,
    language_column: template.languageColumn,
    template_id: template.defaultTemplateId,
  }
}

function toParams(draft: RecipientMappingDraft): RecipientMappingBody['params'] {
  const entries = Object.entries(draft.variables)
  const columnOf = (source: VariableSource) => (source.source === 'column' ? source.column : null)

  if (draft.parameterFormat === 'NAMED') {
    const map = Object.fromEntries(
      entries.flatMap(([key, source]) => {
        const column = columnOf(source)
        return column ? [[key, column]] : []
      }),
    )
    return Object.keys(map).length > 0 ? { mode: 'named', map } : null
  }

  const size = Math.max(0, ...entries.map(([key]) => Number(key)))
  // "" guarda a posição de um valor fixo: quem preenche é fixed_params.
  const columns = Array.from({ length: size }, (_, index) => {
    const source = draft.variables[String(index + 1)]
    return (source && columnOf(source)) ?? ''
  })
  return columns.some(Boolean) ? { mode: 'positional', columns } : null
}

function toFixedParams(draft: RecipientMappingDraft): Record<string, string> {
  return Object.fromEntries(
    Object.entries(draft.variables).flatMap(([key, source]) =>
      source.source === 'fixed' && source.value.trim() ? [[key, source.value]] : [],
    ),
  )
}

/** null enquanto faltar o mínimo (telefone e template). O resto quem julga é o backend. */
export function toRecipientMapping(draft: RecipientMappingDraft): RecipientMappingBody | null {
  const template = toTemplate(draft.template)
  if (!draft.phone || !template) return null
  const { header } = draft
  return {
    phone_col: draft.phone,
    name_col: draft.name,
    opt_in_col: draft.optIn,
    attribute_cols: draft.attributes,
    template,
    params: toParams(draft),
    fixed_params: toFixedParams(draft),
    header_media_col: header.source === 'column' ? header.column : null,
    header_media_fixed: header.source === 'fixed' && header.value.trim() ? header.value.trim() : null,
  }
}

/** Identifica o que foi validado: se mudar, o relatório na tela está desatualizado. */
export function uploadSignature(file: File, draft: RecipientMappingDraft): string {
  const outcomes = Object.entries(draft.outcomes).sort(([a], [b]) => a.localeCompare(b))
  return JSON.stringify([file.name, file.size, file.lastModified, toRecipientMapping(draft), outcomes])
}

/** Colunas usadas no mapeamento, para avisar quais somem ao trocar o arquivo. */
export function mappedColumns(draft: RecipientMappingDraft): string[] {
  const { template, header } = draft
  const columns = [
    draft.phone,
    draft.name,
    draft.optIn,
    ...draft.attributes,
    ...(template.mode === 'column' ? [template.column, template.languageColumn] : []),
    ...Object.values(draft.variables).map((source) =>
      source.source === 'column' ? source.column : null,
    ),
    header.source === 'column' ? header.column : null,
  ]
  return [...new Set(columns.filter((column) => column !== null))]
}

/** Arquivo novo: mantém as escolhas cujas colunas ainda existem e sugere o que ficou vazio. */
export function reconcileMapping(
  draft: RecipientMappingDraft,
  headers: readonly string[],
): RecipientMappingDraft {
  const known = (column: string | null) => (column && headers.includes(column) ? column : null)
  const suggested = suggestMapping([...headers])
  const { template, header } = draft
  const templateColumns = suggestTemplateColumns(headers)
  const nothingChosen = template.mode === 'fixed' && template.templateId === null

  return {
    ...draft,
    phone: known(draft.phone) ?? suggested.phone,
    name: known(draft.name) ?? suggested.name,
    optIn: known(draft.optIn) ?? suggested.optIn,
    attributes: draft.attributes.filter((column) => headers.includes(column)),
    template:
      template.mode === 'column'
        ? {
            ...template,
            column: known(template.column),
            languageColumn: known(template.languageColumn),
          }
        : nothingChosen && templateColumns.column
          ? { mode: 'column', ...templateColumns, defaultTemplateId: null }
          : template,
    variables: Object.fromEntries(
      Object.entries(draft.variables).map(([key, source]) => [
        key,
        source.source === 'column' ? { ...source, column: known(source.column) } : source,
      ]),
    ),
    header: header.source === 'column' ? { ...header, column: known(header.column) } : header,
  }
}
