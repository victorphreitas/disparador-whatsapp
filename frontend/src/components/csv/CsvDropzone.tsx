import { CircleAlert, FileUp, LoaderCircle } from 'lucide-react'
import { type ChangeEvent, type DragEvent, useId, useState } from 'react'

import { Alert, AlertDescription } from '@/components/ui/alert'

export function CsvDropzone({ onFile }: { onFile: (file: File) => Promise<void> }) {
  const inputId = useId()
  const [error, setError] = useState<string | null>(null)
  const [reading, setReading] = useState(false)

  const accept = async (file: File | undefined) => {
    if (!file) return
    setError(null)
    setReading(true)
    try {
      await onFile(file)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Não foi possível ler o arquivo.')
    } finally {
      setReading(false)
    }
  }

  return (
    <div className="space-y-3">
      <label
        htmlFor={inputId}
        onDragOver={(event: DragEvent) => event.preventDefault()}
        onDrop={(event: DragEvent) => {
          event.preventDefault()
          void accept(event.dataTransfer.files[0])
        }}
        className="grid cursor-pointer place-items-center rounded-lg border border-dashed border-input px-6 py-12 text-center transition-colors hover:bg-accent/50"
      >
        {reading ? (
          <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
        ) : (
          <FileUp className="size-6 text-muted-foreground" aria-hidden />
        )}
        <span className="mt-3 font-medium">Escolha ou arraste um arquivo CSV</span>
        <span className="mt-1 text-sm text-muted-foreground">
          Separado por vírgula, ponto e vírgula ou TAB. Até 5 MB e 20.000 linhas.
        </span>
      </label>
      <input
        id={inputId}
        type="file"
        accept=".csv,.txt,text/csv"
        aria-label="Arquivo CSV"
        className="sr-only"
        onChange={(event: ChangeEvent<HTMLInputElement>) => {
          void accept(event.target.files?.[0])
          event.target.value = ''
        }}
      />
      {error && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </div>
  )
}
