import { zodResolver } from '@hookform/resolvers/zod'
import { useQueryClient } from '@tanstack/react-query'
import { CircleAlert, Download, FileCheck, LoaderCircle } from 'lucide-react'
import { type Dispatch, useEffect, useId, useRef, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'

import {
  type Campaign,
  fetchCampaignNow,
  type OutcomeType,
  useCreateCampaign,
  usePatchCampaign,
} from '@/api/campaigns'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { CsvDropzone } from '@/components/csv/CsvDropzone'
import { CsvPreviewTable } from '@/components/csv/CsvPreviewTable'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import { Input } from '@/components/ui/input'
import { readCsvContents } from '@/lib/csv'
import { newUuid } from '@/lib/uuid'

import {
  campaignDetailsSchema,
  campaignPatch,
  configPatch,
  differingDetails,
  nameFromFile,
  rebaseDetails,
  toCampaignBody,
  toServerCampaign,
} from '../campaignDetails'
import { mappedColumns } from '../recipientMapping'
import { ConfigConflict } from '../review/ConfigConflict'
import { SECTION_IDS, useFocusTarget } from '../sectionFocus'
import { useConfigResolution } from '../useConfigResolution'
import {
  type CampaignDetails,
  hasConfigConflict,
  type WizardAction,
  type WizardState,
} from '../wizardReducer'
import { conflictingCampaignId, isConfigConflict } from '../wizardRecovery'
import { saveWizard } from '../wizardStorage'

const SYSTEM_DEFAULT = 'Padrão do sistema'

interface StepProps {
  state: WizardState
  dispatch: Dispatch<WizardAction>
  userId: number
  onDiscardCreation: () => void
  /** Campo pedido pelo "Alterar" da revisão. */
  focusTarget?: string | null
  onFocused?: () => void
}

function TextField({
  form,
  name,
  label,
  description,
  ...input
}: {
  form: ReturnType<typeof useForm<CampaignDetails>>
  name: keyof CampaignDetails
  label: string
  description?: string
} & Omit<React.ComponentProps<typeof Input>, 'form' | 'name'>) {
  return (
    <FormField
      control={form.control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <Input {...input} {...field} />
          </FormControl>
          {description && <FormDescription>{description}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

export function CampaignFileStep({
  state,
  dispatch,
  userId,
  onDiscardCreation,
  focusTarget = null,
  onFocused = () => undefined,
}: StepProps) {
  const { campaignId, creationKey, csv, savedDetails, server, baseConfigVersion, lastUpload } = state
  const form = useForm<CampaignDetails>({
    resolver: zodResolver(campaignDetailsSchema),
    defaultValues: state.details,
  })
  const values = useWatch({ control: form.control })
  const queryClient = useQueryClient()
  const create = useCreateCampaign()
  const patch = usePatchCampaign()
  const resolution = useConfigResolution(state, dispatch)
  const submitting = useRef(false)
  const [fileMissing, setFileMissing] = useState(false)
  const [lostColumns, setLostColumns] = useState<string[]>([])
  const [recovering, setRecovering] = useState(false)
  const [creationIssue, setCreationIssue] = useState<string | null>(null)
  const [confirmingDiscard, setConfirmingDiscard] = useState(false)
  const error = creationIssue ? null : (create.error ?? patch.error)
  const pending = create.isPending || patch.isPending || recovering
  const noWindow = !values.windowStart && !values.windowEnd
  // O PATCH em andamento também muda o servidor antes de `savedDetails`: isso não é conflito.
  const conflict = hasConfigConflict(state) && !pending
  const windowHelpId = useId()
  useFocusTarget(focusTarget, true, onFocused)

  useEffect(() => {
    dispatch({ type: 'SET_DETAILS', details: { ...state.details, ...values } })
    // Só o que foi digitado importa: state.details vem daqui mesmo.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values, dispatch])

  const handleFile = async (file: File) => {
    const contents = await readCsvContents(file)
    setLostColumns(
      mappedColumns(state.mapping).filter((column) => !contents.headers.includes(column)),
    )
    setFileMissing(false)
    dispatch({ type: 'SET_CSV', csv: { ...contents, file } })
    if (!form.getValues('name').trim()) {
      form.setValue('name', nameFromFile(file.name), { shouldValidate: true })
    }
  }

  const advance = (
    savedId: number,
    details: CampaignDetails,
    config?: { configVersion: number; outcomes: Record<string, OutcomeType> },
  ) => {
    dispatch({ type: 'CAMPAIGN_SAVED', campaignId: savedId, details, config })
    dispatch({ type: 'GO_TO', step: 2 })
  }

  const adopt = (campaign: Campaign, details: CampaignDetails, conflict: boolean) => {
    const adopted = toServerCampaign(campaign)
    dispatch({ type: 'CAMPAIGN_ADOPTED', campaign: adopted, details, conflict })
    const confirmed = differingDetails(adopted.details, details).length === 0
    if (!conflict && confirmed && adopted.status === 'draft') dispatch({ type: 'GO_TO', step: 2 })
  }

  /** O 409 só informa o id: a decisão é tomada sobre o estado lido agora, nunca sobre uma suposição. */
  const recoverOriginal = async (id: number, details: CampaignDetails) => {
    setRecovering(true)
    try {
      adopt(await fetchCampaignNow(queryClient, id), details, true)
    } catch {
      setCreationIssue(
        `A campanha #${id} já existe, mas não foi possível lê-la agora. Clique em Continuar para tentar de novo.`,
      )
    } finally {
      setRecovering(false)
    }
  }

  const createCampaign = async (details: CampaignDetails, key: string) => {
    try {
      adopt(await create.mutateAsync({ body: toCampaignBody(details), key }), details, false)
    } catch (cause) {
      const original = conflictingCampaignId(cause)
      if (original !== null) await recoverOriginal(original, details)
    } finally {
      submitting.current = false
    }
  }

  const useServerValues = () => {
    if (!server) return
    resolution.discard()
    form.reset(rebaseDetails(savedDetails ?? server.details, form.getValues(), server.details))
  }

  const keepLocalValues = async () => {
    const local = form.getValues()
    const saved = await resolution.keep()
    if (!saved) return
    const { details } = toServerCampaign(saved)
    form.reset(rebaseDetails(savedDetails ?? details, local, details))
  }

  const handleSubmit = (details: CampaignDetails) => {
    if (conflict) return
    if (!csv) {
      setFileMissing(true)
      return
    }
    // Dois cliques no mesmo instante chegam aqui antes de `pending` desabilitar o botão.
    if (submitting.current) return
    submitting.current = true
    const release = () => {
      submitting.current = false
    }

    if (campaignId === null) {
      setCreationIssue(null)
      const key = creationKey ?? newUuid()
      // Antes do POST e sem esperar um render: se a resposta se perder, o F5 precisa achar esta chave.
      try {
        saveWizard(userId, { ...state, details, creationKey: key })
      } catch {
        setCreationIssue(
          'Não foi possível guardar os dados neste navegador, então a campanha não foi criada. Libere espaço ou saia do modo restrito e tente de novo.',
        )
        release()
        return
      }
      dispatch({ type: 'CREATION_STARTED', key })
      void createCampaign(details, key)
      return
    }
    const changes = savedDetails ? campaignPatch(savedDetails, details) : toCampaignBody(details)
    if (Object.keys(changes).length === 0) {
      release()
      advance(campaignId, details)
      return
    }
    const protectedPatch =
      !savedDetails || Object.keys(configPatch(savedDetails, details)).length > 0
    if (protectedPatch && baseConfigVersion === null) {
      release()
      return
    }
    patch.mutate(
      {
        campaignId,
        body: protectedPatch
          ? { ...changes, expected_config_version: baseConfigVersion as number }
          : changes,
      },
      {
        onSuccess: (campaign) => {
          const { configVersion, outcomes } = toServerCampaign(campaign)
          advance(campaignId, details, protectedPatch ? { configVersion, outcomes } : undefined)
        },
        onError: (cause) => void resolution.handleConflict(cause),
        onSettled: release,
      },
    )
  }

  return (
    <section aria-label="Campanha e arquivo">
      <Form {...form}>
        <form noValidate onSubmit={form.handleSubmit(handleSubmit)} className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="space-y-4 rounded-lg border bg-card p-4">
              <h2 className="font-medium">Dados da campanha</h2>
              <TextField form={form} name="name" label="Nome" maxLength={200} />
              <TextField form={form} name="description" label="Descrição" />
              <div className="grid gap-4 sm:grid-cols-2">
                <div id={SECTION_IDS.rate} className="scroll-mt-20">
                  <TextField
                    form={form}
                    name="ratePerSecond"
                    label="Ritmo (mensagens por segundo)"
                    inputMode="decimal"
                    placeholder={SYSTEM_DEFAULT}
                    description="Até 20 por segundo. O ritmo nunca passa do limite global do número."
                  />
                </div>
                <div id={SECTION_IDS.budget} className="scroll-mt-20">
                  <TextField
                    form={form}
                    name="budgetCapUsd"
                    label="Teto de orçamento (US$)"
                    inputMode="decimal"
                    placeholder="Sem teto"
                    description="Conta pela tabela de preços do sistema, não pela fatura. Se o custo estimado for passar do teto, a campanha pausa."
                  />
                </div>
              </div>
              <fieldset id={SECTION_IDS.window} className="scroll-mt-20 space-y-3" aria-describedby={windowHelpId}>
                <legend className="text-sm font-medium">Horário permitido para envio</legend>
                <p id={windowHelpId} className="text-xs text-muted-foreground">
                  Faixa diária, no horário de São Paulo, em que as mensagens pendentes podem sair, nos dias
                  de envio do sistema. Não define o início da campanha (escolhido na revisão) e não faz a
                  campanha se repetir.
                </p>
                <div className="grid gap-4 sm:grid-cols-2">
                  <TextField
                    form={form}
                    name="windowStart"
                    label="Enviar a partir de"
                    type="time"
                    description={noWindow ? SYSTEM_DEFAULT : undefined}
                  />
                  <TextField form={form} name="windowEnd" label="Enviar até" type="time" />
                </div>
              </fieldset>
            </div>

            <div className="min-w-0 space-y-3 rounded-lg border bg-card p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-medium">Arquivo de destinatários</h2>
                <Button asChild variant="outline" size="sm">
                  <a href="/modelo_campanha.csv" download>
                    <Download aria-hidden />
                    Baixar modelo de CSV
                  </a>
                </Button>
              </div>
              {campaignId !== null && !csv && (
                <Alert>
                  <FileCheck aria-hidden />
                  <AlertDescription>
                    {lastUpload?.retryFailed ? (
                      <>
                        <p>
                          O arquivo não fica salvo. Escolha-o de novo para continuar; o mapeamento é
                          reaproveitado.
                        </p>
                        <p>
                          A última validação não terminou com sucesso: depois de escolher o arquivo, valide os
                          destinatários de novo para chegar à revisão.
                        </p>
                      </>
                    ) : (
                      'O arquivo não fica salvo. Escolha-o de novo para continuar; o mapeamento é reaproveitado.'
                    )}
                  </AlertDescription>
                </Alert>
              )}
              {campaignId === null && creationKey !== null && !csv && (
                <Alert>
                  <FileCheck aria-hidden />
                  <AlertDescription>
                    Seus dados voltaram, mas o arquivo não fica salvo: escolha-o de novo. Se esta
                    campanha já tiver sido criada, Continuar recupera a mesma, sem duplicar.
                  </AlertDescription>
                </Alert>
              )}
              <CsvDropzone onFile={handleFile} selectedName={csv?.file.name ?? null} />
              {fileMissing && (
                <p role="alert" className="text-sm text-destructive">
                  Escolha o arquivo CSV para continuar.
                </p>
              )}
            </div>
          </div>

          {csv && (
            <div className="min-w-0 space-y-2">
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">{csv.file.name}</span>:{' '}
                {csv.allRows.length.toLocaleString('pt-BR')}{' '}
                {csv.allRows.length === 1 ? 'linha' : 'linhas'} no total. Mostrando as primeiras{' '}
                {csv.rows.length}.
              </p>
              <CsvPreviewTable preview={csv} />
            </div>
          )}

          {lostColumns.length > 0 && (
            <Alert>
              <CircleAlert aria-hidden />
              <AlertTitle>Colunas que não existem no novo arquivo</AlertTitle>
              <AlertDescription>
                {lostColumns.join(', ')}. Revise o mapeamento na próxima etapa.
              </AlertDescription>
            </Alert>
          )}

          {conflict && (
            <ConfigConflict
              state={state}
              resolution={resolution}
              onUseServer={useServerValues}
              onKeep={form.handleSubmit(keepLocalValues)}
            />
          )}

          {creationIssue && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{creationIssue}</AlertDescription>
            </Alert>
          )}

          {error && !isConfigConflict(error) && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{error.message}</AlertDescription>
            </Alert>
          )}

          <div className="flex justify-end gap-2">
            {campaignId === null && creationKey !== null && (
              <Button
                type="button"
                variant="outline"
                disabled={pending}
                onClick={() => setConfirmingDiscard(true)}
              >
                Descartar tentativa
              </Button>
            )}
            <Button type="submit" disabled={pending || conflict}>
              {pending && <LoaderCircle className="animate-spin" aria-hidden />}
              Continuar
            </Button>
          </div>
        </form>
      </Form>
      <ConfirmDialog
        open={confirmingDiscard}
        onOpenChange={setConfirmingDiscard}
        title="Descartar esta tentativa de criação?"
        description="Os dados preenchidos são apagados deste navegador e a próxima campanha será uma criação nova. A resposta do servidor não foi confirmada, então um rascunho pode já existir: ele não é cancelado aqui e continua em Campanhas, onde você pode conferi-lo ou cancelá-lo. Rascunho não envia mensagens."
        cancelLabel="Manter tentativa"
        confirmLabel="Descartar tentativa"
        onConfirm={onDiscardCreation}
      />
    </section>
  )
}
