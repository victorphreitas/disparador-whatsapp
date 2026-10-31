import { ArrowLeft, ArrowRight, CircleAlert } from 'lucide-react'
import { type Dispatch, useEffect, useMemo } from 'react'

import { useCampaign } from '@/api/campaigns'
import { useApprovedTemplates, useTemplateDetails } from '@/api/templates'
import { ListError, ListSkeleton } from '@/components/ListStates'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { ButtonsSection } from '../mapping/ButtonsSection'
import { ColumnsSection } from '../mapping/ColumnsSection'
import { HeaderSection } from '../mapping/HeaderSection'
import { LivePreview } from '../mapping/LivePreview'
import { OptInSample } from '../mapping/OptInSample'
import { TemplateSection } from '../mapping/TemplateSection'
import { VariablesSection } from '../mapping/VariablesSection'
import { ConfigConflict } from '../review/ConfigConflict'
import { buildButtonSlots } from '../suggestions'
import {
  firstRowPreview,
  isMediaHeader,
  mappingGaps,
  mixesParameterFormats,
  resolveFileTemplates,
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

function MappingForm({
  csv,
  campaignId,
  state,
  dispatch,
  templates,
}: StepProps & {
  csv: WizardCsv
  campaignId: number
  templates: Parameters<typeof resolveFileTemplates>[2]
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

  useEffect(() => {
    const synced = syncMapping(mapping, used, csv.headers)
    if (JSON.stringify(synced) !== JSON.stringify(mapping)) {
      dispatch({ type: 'UPDATE_MAPPING', mapping: synced })
    }
  }, [mapping, used, csv.headers, dispatch])

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0 space-y-4">
        <ColumnsSection headers={csv.headers} mapping={mapping} onChange={update} />
        <TemplateSection
          headers={csv.headers}
          template={mapping.template}
          templates={templates}
          fileTemplates={fileTemplates}
          mixedFormats={mixesParameterFormats(used)}
          onChange={(template) => update({ template })}
        />
        {used.length > 0 && (
          <VariablesSection
            variables={mapping.variables}
            headers={csv.headers}
            onChange={(variables) => update({ variables })}
          />
        )}
        {header.source !== 'none' && (
          <HeaderSection
            header={header}
            media={used.some(isMediaHeader)}
            headers={csv.headers}
            onChange={(next) => update({ header: next })}
          />
        )}
        {slots.length > 0 && (
          <ButtonsSection
            slots={slots}
            outcomes={mapping.outcomes}
            onChange={(outcomes) => update({ outcomes })}
          />
        )}
        <ValidationPanel
          campaignId={campaignId}
          state={state}
          csv={csv}
          blocked={gaps.length > 0 || (hasConfigConflict(state) && hasPendingConfig(state))}
          dispatch={dispatch}
        />
      </div>

      <aside className="space-y-4 lg:sticky lg:top-4">
        <LivePreview input={firstRowPreview(csv, mapping, templates)} />
        <OptInSample csv={csv} column={mapping.optIn} />
        {gaps.length > 0 && (
          <Alert>
            <CircleAlert aria-hidden />
            <AlertTitle>Falta para validar</AlertTitle>
            <AlertDescription>
              <ul className="list-disc pl-4">
                {gaps.map((gap) => (
                  <li key={gap}>{gap}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}
      </aside>
    </div>
  )
}

/** Por que a Tela 3 ainda não abre. */
function continueBlock(state: WizardState): string | null {
  const { lastUpload, uploading } = state
  if (uploading) return 'Aguarde o fim da validação em andamento.'
  if (!lastUpload) return 'Valide os destinatários para continuar.'
  if (!isUploadCurrent(state)) return 'Valide de novo para continuar.'
  if (lastUpload.result.valid === 0) {
    return 'Nenhum destinatário válido: corrija o arquivo ou o mapeamento e valide de novo.'
  }
  return null
}

export function MappingStep({ state, dispatch }: StepProps) {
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
        />
      )}
      {lastUpload && campaignId !== null && (
        <ValidationReport
          campaignId={campaignId}
          result={lastUpload.result}
          stale={!isUploadCurrent(state)}
        />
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
