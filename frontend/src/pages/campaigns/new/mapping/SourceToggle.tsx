import { Button } from '@/components/ui/button'

type Source = 'column' | 'fixed'

const OPTIONS: readonly { value: Source; label: string }[] = [
  { value: 'column', label: 'Coluna' },
  { value: 'fixed', label: 'Valor fixo' },
]

export function SourceToggle({
  label,
  value,
  onChange,
}: {
  label: string
  value: Source
  onChange: (source: Source) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex gap-1">
      {OPTIONS.map((option) => (
        <Button
          key={option.value}
          type="button"
          size="sm"
          variant={value === option.value ? 'default' : 'outline'}
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </div>
  )
}
