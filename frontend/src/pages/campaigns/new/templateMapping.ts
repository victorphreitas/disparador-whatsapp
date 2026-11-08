import type { Template, TemplateDetail } from '@/api/templates'
import type { CsvContents } from '@/lib/csv'

import {
  buildButtonSlots,
  type ButtonSlot,
  suggestMediaColumn,
  suggestVariableColumn,
} from './suggestions'
import type { HeaderSource, RecipientMappingDraft, VariableSource } from './recipientMapping'

// O mesmo DEFAULT_LANGUAGE do backend, usado quando a célula de idioma está vazia.
const DEFAULT_LANGUAGE = 'pt_BR'
const CAMPAIGN_CATEGORIES: readonly string[] = ['MARKETING', 'UTILITY']
const MEDIA_HEADERS: readonly string[] = ['IMAGE', 'VIDEO', 'DOCUMENT']

type CsvTable = Pick<CsvContents, 'headers' | 'allRows'>

/** Só o que o backend aceita disparar. Detalhe ainda não carregado não entra. */
export function selectableTemplates(
  templates: readonly Template[],
  details: readonly TemplateDetail[],
): Template[] {
  const issuesById = new Map(details.map(({ id, issues }) => [id, issues]))
  return templates.filter(
    ({ id, status, category }) =>
      status === 'APPROVED' &&
      CAMPAIGN_CATEGORIES.includes(category) &&
      issuesById.get(id)?.length === 0,
  )
}

export function isMediaHeader(template: Template): boolean {
  return MEDIA_HEADERS.includes(template.header_type)
}

function needsHeaderValue(template: Template): boolean {
  return isMediaHeader(template) || (template.header_type === 'TEXT' && template.header_param_count > 0)
}

function templateForRow(
  row: readonly string[],
  { headers }: Pick<CsvTable, 'headers'>,
  draft: RecipientMappingDraft,
  templates: readonly Template[],
): { template: Template | null; label: string | null } {
  const { template: choice } = draft
  const byId = (id: number | null) => templates.find((template) => template.id === id) ?? null
  if (choice.mode === 'fixed') return { template: byId(choice.templateId), label: null }

  const cell = (column: string | null) =>
    column === null ? '' : (row[headers.indexOf(column)] ?? '').trim()
  const name = cell(choice.column)
  if (!name) return { template: byId(choice.defaultTemplateId), label: null }
  const language = cell(choice.languageColumn) || DEFAULT_LANGUAGE
  return {
    template:
      templates.find((template) => template.name === name && template.language === language) ??
      null,
    label: `${name} (${language})`,
  }
}

export interface FileTemplates {
  templates: Template[]
  /** Templates citados no arquivo que não estão disponíveis para esta campanha. */
  missing: string[]
  /** Linhas sem template e sem template padrão. */
  rowsWithoutTemplate: number
}

/** Quais templates o arquivo usa: no modo coluna, são vários. */
export function resolveFileTemplates(
  csv: CsvTable,
  draft: RecipientMappingDraft,
  templates: readonly Template[],
): FileTemplates {
  if (draft.template.mode === 'fixed') {
    const { templateId } = draft.template
    return {
      templates: templates.filter(({ id }) => id === templateId),
      missing: [],
      rowsWithoutTemplate: 0,
    }
  }
  if (draft.template.column === null) return { templates: [], missing: [], rowsWithoutTemplate: 0 }

  const used = new Map<number, Template>()
  const missing = new Set<string>()
  let rowsWithoutTemplate = 0
  for (const row of csv.allRows) {
    const { template, label } = templateForRow(row, csv, draft, templates)
    if (template) used.set(template.id, template)
    else if (label) missing.add(label)
    else rowsWithoutTemplate += 1
  }
  return { templates: [...used.values()], missing: [...missing], rowsWithoutTemplate }
}

/** params.mode é único por campanha: vale o formato do template com mais variáveis. */
export function variableFormat(templates: readonly Template[]): RecipientMappingDraft['parameterFormat'] {
  const largest = templates.reduce<Template | null>(
    (best, template) =>
      !best || template.body_param_count > best.body_param_count ? template : best,
    null,
  )
  return largest?.parameter_format ?? 'POSITIONAL'
}

export function mixesParameterFormats(templates: readonly Template[]): boolean {
  const withVariables = templates.filter(({ body_param_count: count }) => count > 0)
  return new Set(withVariables.map(({ parameter_format: format }) => format)).size > 1
}

/** {{1}}, {{2}}… pela maior contagem, ou a união dos nomes. */
export function variableKeys(templates: readonly Template[]): string[] {
  const format = variableFormat(templates)
  const same = templates.filter(({ parameter_format: value }) => value === format)
  if (format === 'NAMED') return [...new Set(same.flatMap(({ body_param_names: names }) => names))]
  const size = Math.max(0, ...same.map(({ body_param_count: count }) => count))
  return Array.from({ length: size }, (_, index) => String(index + 1))
}

function syncedVariables(
  draft: RecipientMappingDraft,
  templates: readonly Template[],
  headers: readonly string[],
): Record<string, VariableSource> {
  const format = variableFormat(templates)
  return Object.fromEntries(
    variableKeys(templates).map((key) => [
      key,
      draft.variables[key] ?? {
        source: 'column',
        column: suggestVariableColumn(key, format, headers),
      },
    ]),
  )
}

function syncedHeader(
  draft: RecipientMappingDraft,
  templates: readonly Template[],
  headers: readonly string[],
): HeaderSource {
  if (!templates.some(needsHeaderValue)) return { source: 'none' }
  if (draft.header.source !== 'none') return draft.header
  const media = templates.some(isMediaHeader)
  return { source: 'column', column: media ? suggestMediaColumn(headers) : null }
}

function buttonsSignature(slots: readonly ButtonSlot[]): string {
  return JSON.stringify(slots.map(({ index, texts }) => [index, texts]))
}

type Outcomes = RecipientMappingDraft['outcomes']

/**
 * Sugere cada desfecho; "Automático pelo texto" é a ausência da chave. Só índices com resposta rápida: link e
 * ligação não voltam como resposta, e um desfecho neles não teria efeito (UX-01B.2).
 */
function suggestedOutcomes(slots: readonly ButtonSlot[]): Outcomes {
  return Object.fromEntries(
    slots.flatMap(({ index, outcome, replyable }) => (outcome && replyable ? [[String(index), outcome]] : [])),
  )
}

/**
 * Índices de botão cuja resposta volta e pode ser classificada, pelos templates que a campanha usa de fato.
 * null quando não dá para identificá-los com segurança: template não escolhido ou fora da lista, arquivo
 * ausente no modo coluna ou linha que cita template desconhecido. Nesses casos nada é removido.
 */
export function replyableIndices(
  csv: CsvTable | null,
  draft: RecipientMappingDraft,
  templates: readonly Template[],
): ReadonlySet<string> | null {
  const { template } = draft
  let used: readonly Template[]
  if (template.mode === 'fixed') {
    const found = templates.find(({ id }) => id === template.templateId)
    if (!found) return null
    used = [found]
  } else {
    if (!csv || template.column === null) return null
    const resolved = resolveFileTemplates(csv, draft, templates)
    if (resolved.missing.length > 0 || resolved.templates.length === 0) return null
    used = resolved.templates
  }
  return new Set(buildButtonSlots(used).flatMap(({ index, replyable }) => (replyable ? [String(index)] : [])))
}

/** Desfechos de índices sem resposta rápida, em ordem. Sem identificação segura, nenhum. */
export function inertOutcomeKeys(outcomes: Outcomes, replyable: ReadonlySet<string> | null): string[] {
  if (!replyable) return []
  return Object.keys(outcomes)
    .filter((key) => !replyable.has(key))
    .sort((a, b) => Number(a) - Number(b))
}

function withoutInertOutcomes(outcomes: Outcomes, replyable: ReadonlySet<string> | null): Outcomes {
  const inert = new Set(inertOutcomeKeys(outcomes, replyable))
  if (inert.size === 0) return outcomes
  return Object.fromEntries(Object.entries(outcomes).filter(([key]) => !inert.has(key)))
}

/**
 * Acompanha os templates escolhidos. Idempotente: mantém o que o usuário já definiu.
 *
 * `replyable` diz se os templates da campanha foram identificados com segurança (`replyableIndices`):
 * - conjunto: tira desfechos sem efeito; os de resposta rápida ficam como estão;
 * - null: não identificados (template fora da lista, linha com template desconhecido). Desfechos e assinatura
 *   ficam como estão: a lista incompleta não pode apagar a configuração;
 * - ausente: os `templates` recebidos são todos os da campanha.
 */
export function syncMapping(
  draft: RecipientMappingDraft,
  templates: readonly Template[],
  headers: readonly string[],
  replyable?: ReadonlySet<string> | null,
): RecipientMappingDraft {
  const slots = buildButtonSlots(templates)
  // Mesmo formato de sempre: mudar a assinatura trocaria as escolhas de todo rascunho pelas sugestões.
  const signature = buttonsSignature(slots)
  const base = {
    ...draft,
    parameterFormat: variableFormat(templates),
    variables: syncedVariables(draft, templates, headers),
    header: syncedHeader(draft, templates, headers),
  }
  if (replyable === null && draft.buttonsSignature !== null) return base
  const known =
    replyable ?? new Set(slots.flatMap(({ index, replyable: reply }) => (reply ? [String(index)] : [])))
  return {
    ...base,
    outcomes:
      signature === draft.buttonsSignature ? withoutInertOutcomes(draft.outcomes, known) : suggestedOutcomes(slots),
    buttonsSignature: signature,
  }
}

function sourceValue(
  source: VariableSource | HeaderSource | undefined,
  headers: readonly string[],
  row: readonly string[],
): string {
  if (source?.source === 'fixed') return source.value
  if (source?.source !== 'column' || source.column === null) return ''
  return (row[headers.indexOf(source.column)] ?? '').trim()
}

export interface LivePreviewInput {
  template: Template
  body: {
    params: string[] | Record<string, string>
    header_value: string | null
  }
}

/** Por que uma linha não tem prévia: cada caso pede uma ação diferente. */
export type RowPreview =
  | { kind: 'ready'; input: LivePreviewInput }
  /** Modo único sem template escolhido. */
  | { kind: 'choose_template' }
  /** Modo coluna sem a coluna do template. */
  | { kind: 'choose_column' }
  /** A linha cita um template que não está entre os disponíveis. */
  | { kind: 'missing_template'; label: string }
  /** Célula vazia e nenhum template padrão. */
  | { kind: 'no_template' }
  | { kind: 'no_row' }

/** O que a linha `index` manda para POST /templates/{id}/preview. Quem monta a mensagem é o backend. */
export function rowPreview(
  csv: CsvTable,
  draft: RecipientMappingDraft,
  templates: readonly Template[],
  index: number,
): RowPreview {
  const row = csv.allRows[index]
  if (!row) return { kind: 'no_row' }
  const { template, label } = templateForRow(row, csv, draft, templates)
  if (!template) {
    if (draft.template.mode === 'fixed') return { kind: 'choose_template' }
    if (draft.template.column === null) return { kind: 'choose_column' }
    return label ? { kind: 'missing_template', label } : { kind: 'no_template' }
  }

  const value = (key: string) => sourceValue(draft.variables[key], csv.headers, row)
  const params =
    template.parameter_format === 'NAMED'
      ? Object.fromEntries(template.body_param_names.map((name) => [name, value(name)]))
      : Array.from({ length: template.body_param_count }, (_, position) => value(String(position + 1)))
  const header = sourceValue(draft.header, csv.headers, row)
  return { kind: 'ready', input: { template, body: { params, header_value: header || null } } }
}

/** A 1ª linha da amostra; mantido para quem só precisa dela. */
export function firstRowPreview(
  csv: Pick<CsvContents, 'headers' | 'rows'>,
  draft: RecipientMappingDraft,
  templates: readonly Template[],
): LivePreviewInput | null {
  const preview = rowPreview({ headers: csv.headers, allRows: csv.rows }, draft, templates, 0)
  return preview.kind === 'ready' ? preview.input : null
}

/** O que falta para poder validar. Só o que a tela consegue saber; o resto é com o backend. */
export function mappingGaps(draft: RecipientMappingDraft, templates: readonly Template[]): string[] {
  const { template, header, variables } = draft
  const gaps: string[] = []
  if (!draft.phone) gaps.push('Escolha a coluna do telefone.')
  if (template.mode === 'fixed' && template.templateId === null) gaps.push('Escolha o template.')
  if (template.mode === 'column' && !template.column) gaps.push('Escolha a coluna do template.')

  for (const [key, source] of Object.entries(variables)) {
    const empty = source.source === 'column' ? !source.column : !source.value.trim()
    if (empty) gaps.push(`Defina a variável {{${key}}}.`)
  }
  if (header.source === 'column' && !header.column) gaps.push('Escolha a coluna do cabeçalho.')
  if (header.source === 'fixed') {
    const value = header.value.trim()
    if (!value) gaps.push('Informe o valor do cabeçalho.')
    else if (templates.some(isMediaHeader) && !/^https:\/\/\S+/.test(value)) {
      gaps.push('A URL do cabeçalho precisa começar com https://.')
    }
  }
  return gaps
}
