import { CircleAlert, LoaderCircle } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { mergeServerDetails } from '../campaignDetails'
import type { ConfigResolution } from '../useConfigResolution'
import { hasPendingConfig, type WizardState } from '../wizardReducer'
import { isConfigConflict } from '../wizardRecovery'
import { ConfigValues } from './ConfigReview'

/** A configuração passou da versão-base. Cada escolha é um clique: nada se resolve sozinho. */
export function ConfigConflict({
  state,
  resolution,
  onKeep,
  onUseServer,
}: {
  state: WizardState
  resolution: ConfigResolution
  onKeep: () => void
  onUseServer: () => void
}) {
  const { server, details, savedDetails, mapping } = state
  if (!server) return null
  // O resultado de manter: só o que foi alterado aqui passa por cima do que outra aba gravou.
  const kept = mergeServerDetails(savedDetails ?? server.details, details, server.details)
  const pending = hasPendingConfig(state)
  const { keeping, error } = resolution
  return (
    <Alert>
      <CircleAlert aria-hidden />
      <AlertTitle>A configuração da campanha mudou fora desta tela</AlertTitle>
      <AlertDescription>
        {pending ? (
          <p>Sua alteração ainda não foi gravada. Escolha qual configuração deve valer.</p>
        ) : (
          <p>Estes são os valores atuais. Você não tem alteração pendente.</p>
        )}
        <div className="mt-2 grid w-full gap-4 lg:grid-cols-2">
          <div className="space-y-1" role="group" aria-label="Valores atuais">
            <p className="text-xs font-medium">Valores atuais</p>
            <ConfigValues details={server.details} outcomes={server.outcomes} />
          </div>
          {pending && (
            <div className="space-y-1" role="group" aria-label="Sua alteração">
              <p className="text-xs font-medium">Sua alteração</p>
              <ConfigValues details={kept} outcomes={mapping.outcomes} />
            </div>
          )}
        </div>
        {error && !isConfigConflict(error) && <p>{error.message}</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          <Button type="button" variant="outline" size="sm" disabled={keeping} onClick={onUseServer}>
            Usar os valores atuais
          </Button>
          {pending && (
            <Button type="button" size="sm" disabled={keeping} onClick={onKeep}>
              {keeping && <LoaderCircle className="animate-spin" aria-hidden />}
              Manter minha alteração
            </Button>
          )}
        </div>
      </AlertDescription>
    </Alert>
  )
}
