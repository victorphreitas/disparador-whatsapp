import { Ban, Pause, Play } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import {
  type Campaign,
  useCancelCampaign,
  usePauseCampaign,
  useResumeCampaign,
} from '@/api/campaigns'
import { ANALYST_ROLES } from '@/auth/roles'
import { useHasRole } from '@/auth/useAuth'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Button } from '@/components/ui/button'

type Action = 'pause' | 'resume' | 'cancel'

const CONFIRMATIONS: Record<Action, { title: string; description: string; label: string; done: string }> = {
  pause: {
    title: 'Pausar a campanha?',
    description: 'Nenhuma mensagem nova sai até você retomar. O que já foi enviado não muda.',
    label: 'Pausar',
    done: 'Campanha pausada.',
  },
  resume: {
    title: 'Retomar a campanha?',
    description: 'O envio volta de onde parou, respeitando a janela e o ritmo.',
    label: 'Retomar',
    done: 'Campanha retomada.',
  },
  cancel: {
    title: 'Cancelar a campanha?',
    description:
      'Quem ainda está na fila não receberá a mensagem. Uma campanha cancelada não pode ser retomada.',
    label: 'Cancelar campanha',
    done: 'Campanha cancelada.',
  },
}

const AVAILABLE: Record<Campaign['status'], readonly Action[]> = {
  draft: ['cancel'],
  scheduled: ['pause', 'cancel'],
  running: ['pause', 'cancel'],
  paused: ['resume', 'cancel'],
  completed: [],
  cancelled: [],
}

export function CampaignActions({ campaign }: { campaign: Campaign }) {
  const canAct = useHasRole(ANALYST_ROLES)
  const [confirming, setConfirming] = useState<Action | null>(null)
  const pause = usePauseCampaign()
  const resume = useResumeCampaign()
  const cancel = useCancelCampaign()
  const mutations = { pause, resume, cancel }

  if (!canAct) return null
  const available = AVAILABLE[campaign.status]
  const text = confirming ? CONFIRMATIONS[confirming] : null

  const handleConfirm = () => {
    if (!confirming) return
    mutations[confirming].mutate(campaign.id, {
      onSuccess: () => {
        toast.success(CONFIRMATIONS[confirming].done)
        setConfirming(null)
      },
      onError: () => setConfirming(null),
    })
  }

  return (
    <div className="flex gap-2">
      {available.includes('pause') && (
        <Button variant="outline" onClick={() => setConfirming('pause')}>
          <Pause aria-hidden />
          Pausar
        </Button>
      )}
      {available.includes('resume') && (
        <Button onClick={() => setConfirming('resume')}>
          <Play aria-hidden />
          Retomar
        </Button>
      )}
      {available.includes('cancel') && (
        <Button variant="outline" onClick={() => setConfirming('cancel')}>
          <Ban aria-hidden />
          Cancelar
        </Button>
      )}

      <ConfirmDialog
        open={confirming !== null}
        onOpenChange={(open) => !open && setConfirming(null)}
        title={text?.title ?? ''}
        description={text?.description ?? ''}
        confirmLabel={text?.label ?? ''}
        confirmVariant={confirming === 'resume' ? 'default' : 'destructive'}
        pending={confirming !== null && mutations[confirming].isPending}
        onConfirm={handleConfirm}
      />
    </div>
  )
}
