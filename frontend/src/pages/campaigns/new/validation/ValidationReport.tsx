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

import { isWarningCode, reasonLabel } from '../reasons'
import { hasMultipleReasons, maskPhonesIn, type ReasonCount, splitReasons } from './report'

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
    <ul className="space-y-2">
      {reasons.map(({ code, label, count }) => (
        <li key={code} className="text-sm">
          <div className="flex items-baseline justify-between gap-3">
            <span>{label}</span>
            <span className="tabular-nums">{formatCount(count)}</span>
          </div>
          <div className="mt-1 h-1.5 rounded-full bg-muted" aria-hidden>
            <div
              className="h-full rounded-full bg-primary"
              style={{ width: `${(count / largest) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  )
}

function InvalidSample({ result }: { result: UploadResult }) {
  const { sample_invalid: sample, skipped } = result
  if (sample.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Os detalhes por linha não ficam salvos neste navegador. Baixe os inválidos para vê-los.
      </p>
    )
  }
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-medium">
        {sample.length < skipped
          ? `Primeiras ${formatCount(sample.length)} de ${formatCount(skipped)} linhas ignoradas`
          : 'Linhas ignoradas'}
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
}: {
  campaignId: number
  result: UploadResult
  stale: boolean
}) {
  const [downloading, setDownloading] = useState(false)
  const { errors, warnings } = splitReasons(result.by_reason)

  const handleDownload = async () => {
    setDownloading(true)
    try {
      downloadBlob(await downloadInvalidRecipients(campaignId), `campanha_${campaignId}_invalidos.csv`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Não foi possível baixar os inválidos.')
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

      {stale && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertTitle>Relatório desatualizado</AlertTitle>
          <AlertDescription>
            O arquivo, o mapeamento ou a lista da campanha mudou. Valide de novo para continuar.
          </AlertDescription>
        </Alert>
      )}

      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Linhas" value={result.total} />
        <Stat label="Válidos" value={result.valid} />
        <Stat label="Ignorados" value={result.skipped} />
        <Stat label="Removidos da lista anterior" value={result.removed} />
      </dl>
      <p className="text-sm text-muted-foreground">
        A lista da campanha foi substituída por este arquivo.{' '}
        {result.removed > 0
          ? `${formatCount(result.removed)} linha(s) da validação anterior saíram da campanha.`
          : 'Nenhuma linha da validação anterior saiu da campanha.'}
      </p>

      <div>
        <h3 className="text-sm font-medium">Consentimento e supressão</h3>
        <dl className="mt-2 grid grid-cols-2 gap-3">
          <Stat label={reasonLabel('NO_OPT_IN')} value={result.by_reason.NO_OPT_IN ?? 0} />
          <Stat label={reasonLabel('SUPPRESSED')} value={result.by_reason.SUPPRESSED ?? 0} />
        </dl>
        <p className="mt-2 text-xs text-muted-foreground">
          "Sem opt-in" reúne negativa no arquivo, valor desconhecido, opt-out e falta de opt-in no
          cadastro. Negativa no arquivo e supressão não alteram o consentimento do contato.
        </p>
      </div>

      {errors.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-medium">Motivos de exclusão</h3>
          <ReasonBars reasons={errors} />
          {hasMultipleReasons(result) && (
            <p className="text-xs text-muted-foreground">
              Uma linha pode ter mais de um motivo, por isso a soma passa do total de ignorados.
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
            Baixar inválidos
          </Button>
        </>
      )}
    </section>
  )
}
