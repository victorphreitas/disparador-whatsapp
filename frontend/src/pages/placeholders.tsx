import { PageHeader } from '@/components/PageHeader'

function EmptyPage({ title, description }: { title: string; description: string }) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <div
        className="rise mt-8 grid h-56 place-items-center rounded-lg border border-dashed border-input text-sm text-muted-foreground"
        style={{ animationDelay: '80ms' }}
      >
        Esta tela ainda está em construção.
      </div>
    </>
  )
}

export function InboxPage() {
  return <EmptyPage title="Inbox" description="Respostas dos clientes e janela de 24 horas." />
}

export function SettingsPage() {
  return <EmptyPage title="Configurações" description="Provedor, saúde do sistema e usuários." />
}
