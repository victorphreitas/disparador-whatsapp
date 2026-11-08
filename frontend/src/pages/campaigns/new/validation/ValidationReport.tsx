import { CircleAlert, Download, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { downloadInvalidRecipients, type UploadResult } from '@/api/campaigns'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { downloadBlob } from '@/lib/download'
import { maskPhone } from '@/lib/format'

import { isWarningCode, reasonHelp, reasonLabel } from '../reasons'
import {
  groupExclusions,
  hasMultipleReasons,
  maskPhonesIn,
  type ReasonCount,
  splitReasons,
} from './report'

const formatCount = (value: number) => value.toLocaleString('pt-BR')

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-display text-2xl tabular-nums">{formatCount(value)}</dd>
    </div>
  )
}

function ReasonBars({ reasons }: { reasons: readonly ReasonCount[] }) {
  const largest = Math.max(...reasons.map(({ count }) => count))
  return (
    <ul className="space-y-3">
      {reasons.map(({ code, label, count }) => {
        const help = reasonHelp(code)
        return (
          <li key={code} className="text-sm">
            <div className="flex items-baseline justify-between gap-3">
              <span className="font-medium">{label}</span>
              <span className="tabular-nums">{formatCount(count)}</span>
            </div>
            <div className="mt-1 h-1.5 rounded-full bg-muted" aria-hidden>
              <div
                className="h-full rounded-full bg-primary"
                style={{ width: `${(count / largest) * 100}%` }}
              />
            </div>
            {help && <p className="mt-1 text-xs text-muted-foreground">{help}</p>}
          </li>
        )
      })}
    </ul>
  )
}

function ExclusionGroup({
  title,
  description,
  reasons,
}: {
  title: string
  description: string
  reasons: readonly ReasonCount[]
}) {
  return (
    <div className="space-y-2 rounded-md border p-3">
      <div>
        <h3 className="text-sm font-medium">{title}</h3>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      <ReasonBars reasons={reasons} />
    </div>
  )
}

function InvalidSample({ result }: { result: UploadResult }) {
  const { sample_invalid: sample, skipped } = result
  if (sample.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Os detalhes por linha não ficam salvos neste navegador. Baixe as linhas excluídas para vê-las.
      </p>
    )
  }
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-medium">
        {sample.length < skipped
          ? `Primeiras ${formatCount(sample.length)} de ${formatCount(skipped)} linhas que não serão enviadas`
          : 'Linhas que não serão enviadas'}
      </h4>
      <div className="max-h-80 overflow-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Linha</TableHead>
              <TableHead>Telefone</TableHead>
              <TableHead>Motivos</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sample.map(({ row, phone, errors }) => (
              <TableRow key={row}>
                <TableCell className="align-top tabular-nums">{row}</TableCell>
                <TableCell className="align-top font-mono text-xs">{maskPhone(phone)}</TableCell>
                <TableCell className="whitespace-normal">
                  <ul className="space-y-1">
                    {errors.map(({ code, message }) => (
                      <li key={`${code}-${message}`} className="text-xs">
                        <span className="font-medium">{reasonLabel(code)}</span>
                        {isWarningCode(code) && (
                          <Badge variant="outline" className="ml-1">
                            Aviso
                          </Badge>
                        )}
                        <span className="block text-muted-foreground">{maskPhonesIn(message)}</span>
                      </li>
                    ))}
                  </ul>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}

export function ValidationReport({
  campaignId,
  result,
  stale,
  retryFailed = false,
}: {
  campaignId: number
  result: UploadResult
  stale: boolean
  /** Uma validação posterior falhou: este resultado é anterior e fica só para consulta. */
  retryFailed?: boolean
}) {
  const [downloading, setDownloading] = useState(false)
  const { warnings } = splitReasons(result.by_reason)
  const exclusions = groupExclusions(result.by_reason)

  const handleDownload = async () => {
    setDownloading(true)
    try {
      downloadBlob(await downloadInvalidRecipients(campaignId), `campanha_${campaignId}_excluidos.csv`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Não foi possível baixar as linhas excluídas.')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <section aria-label="Resultado da validação" className="space-y-4 rounded-lg border bg-card p-4">
      <div>
        <h2 className="font-medium">Resultado da validação</h2>
        <p className="text-sm text-muted-foreground">
          Resultado oficial da API para o último arquivo validado.
        </p>
      </div>

      {retryFailed && (
        // O erro já é anunciado junto do botão; aqui só se explica, sem segundo alerta.
        <Alert role="note">
          <CircleAlert aria-hidden />
          <AlertTitle>Validação anterior, só para consulta</AlertTitle>
          <AlertDescription>
            Uma nova validação não terminou com sucesso. Estes números são da validação anterior e não liberam
            a revisão: valide de novo para continuar.
          </AlertDescription>
        </Alert>
      )}

      {stale && !retryFailed && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertTitle>Relatório desatualizado</AlertTitle>
          <AlertDescription>
            O arquivo, o mapeamento ou a lista da campanha mudou. Valide de novo para continuar.
          </AlertDescription>
        </Alert>
      )}

      <p className="text-sm">
        <span className="font-display text-lg tabular-nums">{formatCount(result.valid)}</span> de{' '}
        {formatCount(result.total)} {result.total === 1 ? 'linha' : 'linhas'}{' '}
        {result.valid === 1 ? 'está pronta' : 'estão prontas'} para envio.
      </p>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Linhas no arquivo" value={result.total} />
        <Stat label="Prontos para envio" value={result.valid} />
        <Stat label="Não serão enviados" value={result.skipped} />
        <Stat label="Removidos da lista anterior" value={result.removed} />
      </dl>
      <p className="text-sm text-muted-foreground">
        A lista da campanha foi substituída por este arquivo.{' '}
        {result.removed > 0
          ? `${formatCount(result.removed)} linha(s) da validação anterior saíram da campanha.`
          : 'Nenhuma linha da validação anterior saiu da campanha.'}
      </p>

      {(exclusions.file.length > 0 || exclusions.protection.length > 0) && (
        <div className="space-y-3">
          <h3 className="text-sm font-medium">Por que algumas linhas não serão enviadas</h3>
          <div className="grid gap-3 lg:grid-cols-2">
            {exclusions.file.length > 0 && (
              <ExclusionGroup
                title="Problemas no arquivo ou no mapeamento"
                description="Corrija o arquivo ou o mapeamento e valide de novo para incluir estas linhas."
                reasons={exclusions.file}
              />
            )}
            {exclusions.protection.length > 0 && (
              <ExclusionGroup
                title="Proteções de contato (não é erro do arquivo)"
                description="Regras que valem para todas as campanhas e dependem do cadastro e de envios anteriores, inclusive de testes. Corrigir o arquivo não muda estas linhas."
                reasons={exclusions.protection}
              />
            )}
          </div>
          {hasMultipleReasons(result) && (
            <p className="text-xs text-muted-foreground">
              Uma linha pode ter mais de um motivo, por isso a soma passa do total que não será enviado.
            </p>
          )}
        </div>
      )}

      {warnings.length > 0 && (
        <div className="space-y-1">
          <h3 className="text-sm font-medium">Avisos (não impedem o envio)</h3>
          <ul className="text-sm">
            {warnings.map(({ code, label, count }) => (
              <li key={code} className="flex items-baseline justify-between gap-3">
                <span>{label}</span>
                <span className="tabular-nums">{formatCount(count)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.skipped > 0 && (
        <>
          <InvalidSample result={result} />
          <Button variant="outline" disabled={downloading} onClick={() => void handleDownload()}>
            {downloading ? <LoaderCircle className="animate-spin" aria-hidden /> : <Download aria-hidden />}
            Baixar linhas excluídas, com o motivo
          </Button>
        </>
      )}
    </section>
  )
}
