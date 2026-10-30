import { cn } from 'cn'
import { FileText, ImageIcon, type LucideIcon, Video } from 'lucide-react'
import { useState } from 'react'

import { formatTime } from '@/lib/format'
import { parseWhatsAppText } from '@/lib/whatsappText'

export interface WhatsAppBubbleProps {
  header?: { type: string; value: string | null } | null
  body: string
  footer?: string | null
  buttons?: string[]
  /** Sem isso, mostra o horário atual. */
  time?: string
  className?: string
}

const MEDIA_ICONS: Record<string, LucideIcon> = {
  IMAGE: ImageIcon,
  VIDEO: Video,
  DOCUMENT: FileText,
}

const MEDIA_LABELS: Record<string, string> = {
  IMAGE: 'Imagem',
  VIDEO: 'Vídeo',
  DOCUMENT: 'Documento',
}

function FormattedText({ text }: { text: string }) {
  return parseWhatsAppText(text).map((segment, index) => {
    const content =
      segment.kind === 'variable' ? (
        <span className="rounded-sm bg-black/8 px-1 font-mono text-[0.85em] text-wa-meta">
          {segment.text}
        </span>
      ) : (
        segment.text
      )
    return segment.bold ? (
      <strong key={index} className="font-semibold">
        {content}
      </strong>
    ) : (
      <span key={index}>{content}</span>
    )
  })
}

function MediaPlaceholder({ type }: { type: string }) {
  const Icon = MEDIA_ICONS[type] ?? FileText
  return (
    <div className="grid h-36 place-items-center rounded-md bg-black/6 text-wa-meta">
      <div className="flex flex-col items-center gap-1.5 text-xs">
        <Icon className="size-7" aria-hidden />
        {MEDIA_LABELS[type] ?? type}
      </div>
    </div>
  )
}

function HeaderImage({ url }: { url: string }) {
  const [failed, setFailed] = useState(false)

  if (failed) return <MediaPlaceholder type="IMAGE" />
  return (
    <img
      src={url}
      alt="Imagem do cabeçalho"
      referrerPolicy="no-referrer"
      className="max-h-56 w-full rounded-md object-cover"
      onError={() => setFailed(true)}
    />
  )
}

function BubbleHeader({ header }: { header: NonNullable<WhatsAppBubbleProps['header']> }) {
  if (header.type === 'TEXT') {
    return (
      <p className="px-1.5 pt-1 text-[15px] leading-snug font-bold">
        <FormattedText text={header.value ?? ''} />
      </p>
    )
  }
  // A key troca o componente junto com a URL: uma falha anterior não vale para a nova imagem.
  if (header.type === 'IMAGE' && header.value?.startsWith('https://')) {
    return <HeaderImage key={header.value} url={header.value} />
  }
  return <MediaPlaceholder type={header.type} />
}

export function WhatsAppBubble({
  header,
  body,
  footer,
  buttons = [],
  time,
  className,
}: WhatsAppBubbleProps) {
  const [openedAt] = useState(() => new Date())

  return (
    <div className={cn('w-full max-w-[20rem] font-sans text-wa-ink', className)}>
      <div className="relative rounded-lg rounded-tr-none bg-wa-bubble p-1 shadow-[0_1px_0.5px_rgb(11_20_26/0.13)]">
        <svg
          viewBox="0 0 8 13"
          aria-hidden
          className="absolute top-0 -right-2 h-[13px] w-2 fill-wa-bubble"
        >
          <path d="M0 0h8L0 13z" />
        </svg>
        {header && <BubbleHeader header={header} />}
        <p className="px-1.5 pt-1 text-sm leading-[1.35] wrap-anywhere whitespace-pre-wrap">
          <FormattedText text={body} />
        </p>
        {footer && <p className="px-1.5 pt-1 text-xs text-wa-meta">{footer}</p>}
        <p className="px-1.5 pb-0.5 text-right text-[11px] leading-4 text-wa-meta">
          {time ?? formatTime(openedAt)}
        </p>
      </div>

      {buttons.length > 0 && (
        <ul className="mt-1 flex flex-col gap-1">
          {buttons.map((button) => (
            <li
              key={button}
              className="rounded-lg bg-white px-3 py-2 text-center text-sm font-medium text-wa-action shadow-[0_1px_0.5px_rgb(11_20_26/0.13)]"
            >
              {button}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
