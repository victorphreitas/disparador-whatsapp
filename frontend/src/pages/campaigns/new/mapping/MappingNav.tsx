import { cn } from 'cn'
import { Check } from 'lucide-react'

import { focusSection } from '../sectionFocus'

export interface MappingNavItem {
  id: string
  label: string
  done: boolean
}

/** Atalhos para as seções da Tela 2. Fica visível na rolagem, logo abaixo do cabeçalho fixo. */
export function MappingNav({ items }: { items: readonly MappingNavItem[] }) {
  return (
    <nav
      aria-label="Seções desta etapa"
      className="sticky top-14 z-[5] rounded-lg border bg-background/95 p-1 backdrop-blur"
    >
      <ol className="flex flex-wrap gap-1">
        {items.map((item, index) => (
          <li key={item.id}>
            <a
              href={`#${item.id}`}
              onClick={(event) => {
                event.preventDefault()
                focusSection(item.id)
              }}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm transition-colors',
                'outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring',
              )}
            >
              <span
                aria-hidden
                className={cn(
                  'grid size-5 place-items-center rounded-full bg-muted font-mono text-[10px]',
                  item.done && 'bg-primary text-primary-foreground',
                )}
              >
                {item.done ? <Check className="size-3" /> : index + 1}
              </span>
              {item.label}
              <span className="sr-only">{item.done ? ', concluída' : ', pendente'}</span>
            </a>
          </li>
        ))}
      </ol>
    </nav>
  )
}
