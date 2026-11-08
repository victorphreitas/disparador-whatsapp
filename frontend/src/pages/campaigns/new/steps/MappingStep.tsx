import { ArrowLeft, ArrowRight, CircleAlert } from 'lucide-react'
import { type Dispatch, type ReactNode, useEffect, useMemo, useState } from 'react'

import { useCampaign } from '@/api/campaigns'
import { useApprovedTemplates, useTemplateDetails } from '@/api/templates'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { ButtonsSection } from '../mapping/ButtonsSection'
import { ColumnsSection } from '../mapping/ColumnsSection'
import { HeaderSection } from '../mapping/HeaderSection'
import { LivePreview } from '../mapping/LivePreview'
import { rowEligibility } from '../mapping/rowEligibility'
import { MappingNav, type MappingNavItem } from '../mapping/MappingNav'
import { OptInSample } from '../mapping/OptInSample'
import { TemplateSection } from '../mapping/TemplateSection'
import { VariablesSection } from '../mapping/VariablesSection'
import { ConfigConflict } from '../review/ConfigConflict'
import { SECTION_IDS, useFocusTarget } from '../sectionFocus'
import { buildButtonSlots } from '../suggestions'
import {
  inertOutcomeKeys,
  isMediaHeader,
  mappingGaps,
  mixesParameterFormats,
  replyableIndices,
  resolveFileTemplates,
  rowPreview,
  selectableTemplates,
  syncMapping,
} from '../templateMapping'
import { useConfigResolution } from '../useConfigResolution'
import { ValidationPanel } from '../validation/ValidationPanel'
import { ValidationReport } from '../validation/ValidationReport'
import {
  canEnterStep,
  hasConfigConflict,
  hasPendingConfig,
  isUploadCurrent,
  type WizardAction,
  type WizardCsv,
  type WizardState,
} from '../wizardReducer'

interface StepProps {
  state: WizardState
  dispatch: Dispatch<WizardAction>
}

/** Âncora de uma seção: recebe o foco da subnavegação e do "Alterar" da revisão. */
function Anchor({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div
      id={id}
      tabIndex={-1}
      className="scroll-mt-28 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {children}
    </div>
  )
}

function MappingForm({
  csv,
  campaignId,
  state,
  dispatch,
  templates,
  validationError,
  onValidationError,
}: StepProps & {
  csv: WizardCsv
  campaignId: number
  templates: Parameters<typeof resolveFileTemplates>[2]
  validationError: Error | null
  onValidationError: (error: Error | null) => void
}) {
  const { mapping } = state
  const update = (changes: Partial<WizardState['mapping']>) =>
    dispatch({ type: 'UPDATE_MAPPING', mapping: changes })

  const fileTemplates = useMemo(
    () => resolveFileTemplates(csv, mapping, templates),
    [csv, mapping, templates],
  )
  const used = fileTemplates.templates
  const slots = useMemo(() => buildButtonSlots(used), [used])
  const gaps = mappingGaps(mapping, used)
  const { header } = mapping

  // null = templates não identificados com segurança: nenhum desfecho é removido.
  const replyable = useMemo(() => replyableIndices(csv, mapping, templates), [csv, mapping, templates])

  useEffect(() => {
    const synced = syncMapping(mapping, used, csv.headers, replyable)
    if (JSON.stringify(synced) !== JSON.stringify(mapping)) {
      dispatch({ type: 'UPDATE_MAPPING', mapping: synced })
    }
  }, [mapping, used, csv.headers, replyable, dispatch])

  // Já com as sugestões do sync: sem isso, a 1ª prévia sairia com as variáveis vazias.
  const previewMapping = useMemo(
    () => syncMapping(mapping, used, csv.headers, replyable),
    [mapping, used, csv.headers, replyable],
  )
  // O que está gravado na campanha e sai no próximo PATCH: o aviso some quando o servidor confirmar.
  const savedOutcomes = state.savedOutcomes ?? state.server?.outcomes ?? {}
  const adjusted = inertOutcomeKeys(savedOutcomes, replyable)
    .filter((key) => !(key in mapping.outcomes))
    .map((key) => ({ index: Number(key), external: slots.find((slot) => slot.index === Number(key))?.external ?? [] }))
  // Uma linha por vez: só a selecionada vai para a API de preview.
  const [rowIndex, setRowIndex] = useState(0)
  const rowCount = csv.allRows.length
  const selectedRow = Math.min(rowIndex, Math.max(rowCount - 1, 0))
  const cell = (column: string | null) =>
    column === null ? null : (csv.allRows[selectedRow]?.[csv.headers.indexOf(column)] ?? '').trim() || null
  const report = state.lastUpload !== null && isUploadCurrent(state) ? state.lastUpload.result : null

  const variableKeys = Object.keys(mapping.variables)
  const variablesDone = Object.values(mapping.variables).every((source) =>
    source.source === 'column' ? source.column !== null : source.value.trim() !== '',
  )
  // Os textos de mappingGaps sobre o cabeçalho são os únicos que citam "cabeçalho".
  const headerGap = gaps.some((gap) => gap.includes('cabeçalho'))
  // Concluída só com a resposta da API em mãos, atual e com elegíveis: a mesma condição que abre a revisão.
  const validated = canEnterStep(state, 3)
  const nav: MappingNavItem[] = [
    {
      id: SECTION_IDS.message,
      label: 'Mensagem',
      done: mapping.template.mode === 'fixed' ? mapping.template.templateId !== null : mapping.template.column !== null,
    },
    { id: SECTION_IDS.contacts, label: 'Contatos', done: mapping.phone !== null },
    ...(used.length > 0 && variableKeys.length > 0
      ? [{ id: SECTION_IDS.variables, label: 'Variáveis', done: variablesDone }]
      : []),
    ...(header.source !== 'none'
      ? [{ id: SECTION_IDS.header, label: 'Cabeçalho', done: !headerGap }]
      : []),
    ...(slots.length > 0 || adjusted.length > 0 ? [{ id: SECTION_IDS.buttons, label: 'Botões', done: true }] : []),
    { id: SECTION_IDS.validation, label: 'Validar', done: validated },
  ]

  return (
    <div className="space-y-4">
      <MappingNav items={nav} />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          <Anchor id={SECTION_IDS.message}>
            <TemplateSection
              headers={csv.headers}
              template={mapping.template}
              templates={templates}
              fileTemplates={fileTemplates}
              mixedFormats={mixesParameterFormats(used)}
              onChange={(template) => update({ template })}
            />
          </Anchor>
          <Anchor id={SECTION_IDS.contacts}>
            <ColumnsSection headers={csv.headers} mapping={mapping} onChange={update} />
          </Anchor>
          {used.length > 0 && (
            <Anchor id={SECTION_IDS.variables}>
              <VariablesSection
                variables={mapping.variables}
                headers={csv.headers}
                onChange={(variables) => update({ variables })}
              />
            </Anchor>
          )}
          {header.source !== 'none' && (
            <Anchor id={SECTION_IDS.header}>
              <HeaderSection
                header={header}
                media={used.some(isMediaHeader)}
                headers={csv.headers}
                onChange={(next) => update({ header: next })}
              />
            </Anchor>
          )}
          {(slots.length > 0 || adjusted.length > 0) && (
            <Anchor id={SECTION_IDS.buttons}>
              <ButtonsSection
                slots={slots}
                outcomes={mapping.outcomes}
                adjusted={adjusted}
                onChange={(outcomes) => update({ outcomes })}
              />
            </Anchor>
          )}
          <Anchor id={SECTION_IDS.validation}>
            <ValidationPanel
              campaignId={campaignId}
              state={state}
              csv={csv}
              gaps={gaps}
              blocked={gaps.length > 0 || (hasConfigConflict(state) && hasPendingConfig(state))}
              dispatch={dispatch}
              error={validationError}
              onError={onValidationError}
            />
          </Anchor>
        </div>

        <aside className="space-y-4 lg:sticky lg:top-28">
          <LivePreview
            preview={rowPreview(csv, previewMapping, templates, selectedRow)}
            index={selectedRow}
            total={rowCount}
            onIndexChange={setRowIndex}
            identity={{ name: cell(mapping.name), phone: cell(mapping.phone) }}
            eligibility={rowEligibility(csv, mapping.phone, selectedRow, report)}
            outcomes={mapping.outcomes}
          />
          <OptInSample csv={csv} column={mapping.optIn} />
        </aside>
      </div>
    </div>
  )
}

/** Por que a Tela 3 ainda não abre. */
function continueBlock(state: WizardState): string | null {
  const { lastUpload, uploading } = state
  if (uploading) return 'Aguarde o fim da validação em andamento.'
  if (!lastUpload) return 'Valide os destinatários para continuar.'
  if (lastUpload.retryFailed) return 'A última validação falhou. Valide de novo para continuar.'
  if (!isUploadCurrent(state)) return 'Valide de novo para continuar.'
  if (lastUpload.result.valid === 0) {
    return 'Nenhum destinatário válido: corrija o arquivo ou o mapeamento e valide de novo.'
  }
  return null
}

export function MappingStep({
  state,
  dispatch,
  focusTarget = null,
  onFocused = () => undefined,
}: StepProps & { focusTarget?: string | null; onFocused?: () => void }) {
  const campaign = useCampaign(state.campaignId)
  const approved = useApprovedTemplates(campaign.data?.wa_provider)
  const details = useTemplateDetails(approved.data ?? [])
  const templates = useMemo(
    () => selectableTemplates(approved.data ?? [], details.details),
    [approved.data, details.details],
  )
  const failure = campaign.error ?? approved.error
  const loading = campaign.isPending || approved.isPending || details.isPending
  const { campaignId, csv, lastUpload, uploading } = state
  const blockReason = continueBlock(state)
  const resolution = useConfigResolution(state, dispatch)
  const [validationError, setValidationError] = useState<Error | null>(null)
  useFocusTarget(focusTarget, !loading || failure !== null, onFocused)

  return (
    <section aria-label="Mapeamento e validação" className="space-y-4">
      {failure && (
        <ListError
          error={failure}
          onRetry={() => {
            void campaign.refetch()
            void approved.refetch()
          }}
        />
      )}
      {!failure && loading && <ListSkeleton />}
      {!csv && (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertTitle>Escolha o arquivo de novo</AlertTitle>
          <AlertDescription>
            <p>O arquivo não fica salvo. Para mudar o mapeamento, escolha-o na primeira etapa.</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2"
              onClick={() => dispatch({ type: 'GO_TO', step: 1 })}
            >
              Escolher arquivo
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {hasConfigConflict(state) && !uploading && (
        <ConfigConflict
          state={state}
          resolution={resolution}
          onUseServer={resolution.discard}
          onKeep={() => void resolution.keep()}
        />
      )}
      {!failure && !loading && csv && campaignId !== null && (
        <MappingForm
          csv={csv}
          campaignId={campaignId}
          state={state}
          dispatch={dispatch}
          templates={templates}
          validationError={validationError}
          onValidationError={setValidationError}
        />
      )}
      {lastUpload && campaignId !== null && (
        <Anchor id={SECTION_IDS.report}>
          <ValidationReport
            campaignId={campaignId}
            result={lastUpload.result}
            stale={!isUploadCurrent(state)}
            retryFailed={lastUpload.retryFailed === true}
          />
        </Anchor>
      )}
      {details.isError && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>
            Não foi possível conferir todos os templates. Os que falharam não aparecem na lista.
          </AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button variant="outline" onClick={() => dispatch({ type: 'GO_TO', step: 1 })}>
          <ArrowLeft aria-hidden />
          Voltar
        </Button>
        <div className="flex flex-wrap items-center justify-end gap-3">
          {blockReason && <p className="text-sm text-muted-foreground">{blockReason}</p>}
          <Button
            disabled={!canEnterStep(state, 3)}
            onClick={() => dispatch({ type: 'GO_TO', step: 3 })}
          >
            Continuar para a revisão
            <ArrowRight aria-hidden />
          </Button>
        </div>
      </div>
    </section>
  )
}
