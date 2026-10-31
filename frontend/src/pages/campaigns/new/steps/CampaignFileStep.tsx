import { zodResolver } from '@hookform/resolvers/zod'
import { CircleAlert, Download, FileCheck, LoaderCircle } from 'lucide-react'
import { type Dispatch, useEffect, useRef, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'

import { type OutcomeType, useCreateCampaign, usePatchCampaign } from '@/api/campaigns'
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

import {
  campaignDetailsSchema,
  campaignPatch,
  configPatch,
  nameFromFile,
  rebaseDetails,
  toCampaignBody,
  toServerCampaign,
} from '../campaignDetails'
import { mappedColumns } from '../recipientMapping'
import { ConfigConflict } from '../review/ConfigConflict'
import { useConfigResolution } from '../useConfigResolution'
import {
  type CampaignDetails,
  hasConfigConflict,
  type WizardAction,
  type WizardState,
} from '../wizardReducer'
import { isConfigConflict } from '../wizardRecovery'

const SYSTEM_DEFAULT = 'Padrão do sistema'

interface StepProps {
  state: WizardState
  dispatch: Dispatch<WizardAction>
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

export function CampaignFileStep({ state, dispatch }: StepProps) {
  const { campaignId, csv, savedDetails, server, baseConfigVersion } = state
  const form = useForm<CampaignDetails>({
    resolver: zodResolver(campaignDetailsSchema),
    defaultValues: state.details,
  })
  const values = useWatch({ control: form.control })
  const create = useCreateCampaign()
  const patch = usePatchCampaign()
  const resolution = useConfigResolution(state, dispatch)
  const submitting = useRef(false)
  const [fileMissing, setFileMissing] = useState(false)
  const [lostColumns, setLostColumns] = useState<string[]>([])
  const error = create.error ?? patch.error
  const pending = create.isPending || patch.isPending
  const noWindow = !values.windowStart && !values.windowEnd
  // O PATCH em andamento também muda o servidor antes de `savedDetails`: isso não é conflito.
  const conflict = hasConfigConflict(state) && !pending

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
      create.mutate(toCampaignBody(details), {
        onSuccess: (campaign) => {
          const { configVersion, outcomes } = toServerCampaign(campaign)
          advance(campaign.id, details, { configVersion, outcomes })
        },
        onSettled: release,
      })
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
                <TextField
                  form={form}
                  name="ratePerSecond"
                  label="Ritmo (mensagens por segundo)"
                  inputMode="decimal"
                  placeholder={SYSTEM_DEFAULT}
                  description="O ritmo nunca passa do limite global."
                />
                <TextField
                  form={form}
                  name="budgetCapUsd"
                  label="Teto de orçamento (US$)"
                  inputMode="decimal"
                  placeholder="Sem teto"
                />
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <TextField
                  form={form}
                  name="windowStart"
                  label="Início da janela de envio"
                  type="time"
                  description={noWindow ? SYSTEM_DEFAULT : undefined}
                />
                <TextField form={form} name="windowEnd" label="Fim da janela de envio" type="time" />
              </div>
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
                    O arquivo não fica salvo. Escolha-o de novo para continuar; o mapeamento é
                    reaproveitado.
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

          {error && !isConfigConflict(error) && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{error.message}</AlertDescription>
            </Alert>
          )}

          <div className="flex justify-end">
            <Button type="submit" disabled={pending || conflict}>
              {pending && <LoaderCircle className="animate-spin" aria-hidden />}
              Continuar
            </Button>
          </div>
        </form>
      </Form>
    </section>
  )
}
