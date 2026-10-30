import { CircleAlert, Download, LoaderCircle } from 'lucide-react'
import { useState } from 'react'

import { type ImportIssue, type ImportResult, useImportContacts } from '@/api/contacts'
import { ColumnSelect } from '@/components/csv/ColumnSelect'
import { CsvDropzone } from '@/components/csv/CsvDropzone'
import { CsvPreviewTable } from '@/components/csv/CsvPreviewTable'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { downloadBlob } from '@/lib/download'

import {
  assignColumn,
  type ColumnMapping,
  type CsvPreview,
  invalidRowsCsv,
  PREVIEW_ROWS,
  readCsvPreview,
  suggestMapping,
  toggleAttribute,
  toImportMapping,
} from './csvImport'

const MAX_REPORT_ROWS = 100

function MappingStep({
  file,
  preview,
  onBack,
  onImported,
}: {
  preview: CsvPreview
  file: File
  onBack: () => void
  onImported: (result: ImportResult) => void
}) {
  const [mapping, setMapping] = useState<ColumnMapping>(() => suggestMapping(preview.headers))
  const importContacts = useImportContacts()

  const single = [mapping.phone, mapping.name, mapping.optIn]
  const attributeOptions = preview.headers.filter((header) => !single.includes(header))
  const body = toImportMapping(mapping)

  return (
    <div className="min-w-0 space-y-4">
      <div>
        <p className="mb-2 text-sm text-muted-foreground">
          {file.name}: primeiras {Math.min(preview.rows.length, PREVIEW_ROWS)} linhas
        </p>
        <CsvPreviewTable preview={preview} />
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <ColumnSelect
          label="Telefone"
          value={mapping.phone}
          headers={preview.headers}
          onChange={(column) => setMapping(assignColumn(mapping, 'phone', column))}
        />
        <ColumnSelect
          label="Nome"
          optional
          value={mapping.name}
          headers={preview.headers}
          onChange={(column) => setMapping(assignColumn(mapping, 'name', column))}
        />
        <ColumnSelect
          label="Opt-in"
          optional
          value={mapping.optIn}
          headers={preview.headers}
          onChange={(column) => setMapping(assignColumn(mapping, 'optIn', column))}
        />
      </div>

      {!mapping.optIn && (
        <p className="text-sm text-muted-foreground">
          Sem coluna de opt-in, contatos novos entram como “Sem opt-in”.
        </p>
      )}

      {attributeOptions.length > 0 && (
        <fieldset>
          <legend className="text-sm font-medium">Atributos</legend>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
            {attributeOptions.map((header) => (
              <label key={header} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={mapping.attributes.includes(header)}
                  onChange={() => setMapping(toggleAttribute(mapping, header))}
                />
                {header}
              </label>
            ))}
          </div>
        </fieldset>
      )}

      {importContacts.isError && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{importContacts.error.message}</AlertDescription>
        </Alert>
      )}

      <DialogFooter>
        <Button variant="outline" onClick={onBack}>
          Trocar arquivo
        </Button>
        <Button
          disabled={!body || importContacts.isPending}
          onClick={() =>
            body && importContacts.mutate({ file, mapping: body }, { onSuccess: onImported })
          }
        >
          {importContacts.isPending && <LoaderCircle className="animate-spin" aria-hidden />}
          Importar
        </Button>
      </DialogFooter>
    </div>
  )
}

function downloadInvalid(invalid: ImportIssue[]) {
  downloadBlob(
    new Blob([invalidRowsCsv(invalid)], { type: 'text/csv;charset=utf-8' }),
    'contatos_invalidos.csv',
  )
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg border bg-card p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1 font-display text-2xl font-semibold tabular-nums">
        {value.toLocaleString('pt-BR')}
      </dd>
    </div>
  )
}

function ReportStep({ result, onClose }: { result: ImportResult; onClose: () => void }) {
  const { created, updated, skipped, invalid, warnings } = result

  return (
    <div className="min-w-0 space-y-4">
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Criados" value={created} />
        <Stat label="Atualizados" value={updated} />
        <Stat label="Repetidos no arquivo" value={skipped} />
        <Stat label="Inválidos" value={invalid.length} />
      </dl>

      {result.opt_out_preserved > 0 && (
        <p className="text-sm text-muted-foreground">
          {result.opt_out_preserved.toLocaleString('pt-BR')} contato(s) tinham opt-in no arquivo, mas
          já fizeram opt-out: o opt-out foi mantido.
        </p>
      )}

      {invalid.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-medium">Linhas inválidas</h3>
            <Button variant="outline" size="sm" onClick={() => downloadInvalid(invalid)}>
              <Download aria-hidden />
              Baixar inválidos
            </Button>
          </div>
          <div className="max-h-52 overflow-auto rounded-lg border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Linha</TableHead>
                  <TableHead>Telefone</TableHead>
                  <TableHead>Motivo</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {invalid.slice(0, MAX_REPORT_ROWS).map((issue) => (
                  <TableRow key={issue.row}>
                    <TableCell className="tabular-nums">{issue.row}</TableCell>
                    <TableCell className="font-mono text-xs">{issue.phone || '—'}</TableCell>
                    <TableCell className="whitespace-normal">{issue.reason}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          {invalid.length > MAX_REPORT_ROWS && (
            <p className="text-xs text-muted-foreground">
              Mostrando {MAX_REPORT_ROWS} de {invalid.length.toLocaleString('pt-BR')}. Baixe o arquivo
              para ver todos.
            </p>
          )}
        </div>
      )}

      {warnings.length > 0 && (
        <div className="space-y-1">
          <h3 className="text-sm font-medium">Avisos</h3>
          <ul className="max-h-32 space-y-1 overflow-auto text-sm text-muted-foreground">
            {warnings.slice(0, MAX_REPORT_ROWS).map((warning) => (
              <li key={warning.row}>
                Linha {warning.row}: {warning.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      <DialogFooter>
        <Button onClick={onClose}>Concluir</Button>
      </DialogFooter>
    </div>
  )
}

type ImportStep =
  | { name: 'upload' }
  | { name: 'mapping'; file: File; preview: CsvPreview }
  | { name: 'report'; result: ImportResult }

const STEP_TEXTS: Record<ImportStep['name'], string> = {
  upload: 'Envie a lista de contatos.',
  mapping: 'Confira o arquivo e diga o que é cada coluna.',
  report: 'Resultado da importação.',
}

export function ImportFlow({ onClose }: { onClose: () => void }) {
  const [step, setStep] = useState<ImportStep>({ name: 'upload' })

  return (
    <>
      <DialogHeader>
        <DialogTitle>Importar contatos</DialogTitle>
        <DialogDescription>{STEP_TEXTS[step.name]}</DialogDescription>
      </DialogHeader>
      {step.name === 'upload' && (
        <CsvDropzone
          onFile={async (file) => {
            setStep({ name: 'mapping', file, preview: await readCsvPreview(file) })
          }}
        />
      )}
      {step.name === 'mapping' && (
        <MappingStep
          file={step.file}
          preview={step.preview}
          onBack={() => setStep({ name: 'upload' })}
          onImported={(result) => setStep({ name: 'report', result })}
        />
      )}
      {step.name === 'report' && <ReportStep result={step.result} onClose={onClose} />}
    </>
  )
}

export function ImportContactsDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-3xl">
        <ImportFlow onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}
