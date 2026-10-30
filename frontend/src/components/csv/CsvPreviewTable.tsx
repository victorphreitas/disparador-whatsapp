import type { CsvPreview } from '@/lib/csv'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

interface CsvPreviewProps {
  preview: CsvPreview
}

export function CsvPreviewTable({ preview }: CsvPreviewProps) {
  return (
    <div className="max-h-52 overflow-auto rounded-lg border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            {preview.headers.map((header) => (
              <TableHead key={header}>{header}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {preview.rows.map((row, rowIndex) => (
            <TableRow key={rowIndex}>
              {row.map((cell, cellIndex) => (
                <TableCell key={cellIndex} className="max-w-44 truncate text-xs">
                  {cell}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
