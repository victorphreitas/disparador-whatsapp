import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'

import { env } from '@/lib/env'

import { api } from './client'
import type { components, operations } from './schema'

export type Campaign = components['schemas']['CampaignOut']
export type CampaignCreateBody = components['schemas']['CampaignCreate']
export type CampaignPatchBody = components['schemas']['CampaignPatch']
export type CampaignPreview = components['schemas']['CampaignPreviewOut']
export type Estimate = components['schemas']['EstimateOut']
export type OutcomeType = components['schemas']['OutcomeType']
export type UploadResult = components['schemas']['UploadOut']
export type CampaignStatus = components['schemas']['CampaignStatus']
export type Recipient = components['schemas']['RecipientOut']
export type RecipientStatus = components['schemas']['RecipientStatus']
export type FailureGroup = components['schemas']['FailureGroupOut']
export type Funnel = components['schemas']['FunnelOut']

type CampaignFilters = NonNullable<operations['list_campaigns_campaigns_get']['parameters']['query']>
type RecipientFilters = NonNullable<
  operations['list_recipients_campaigns__campaign_id__recipients_get']['parameters']['query']
>
export type RecipientReportFilters = Pick<RecipientFilters, 'status' | 'q'>

/** Vai como JSON dentro do multipart, por isso não aparece no schema gerado. */
export interface RecipientMappingBody {
  phone_col: string
  name_col: string | null
  opt_in_col: string | null
  attribute_cols: string[]
  template:
    | { mode: 'fixed'; template_id: number }
    | { mode: 'column'; column: string; language_column: string | null; template_id: number | null }
  params:
    | { mode: 'positional'; columns: string[] }
    | { mode: 'named'; map: Record<string, string> }
    | null
  fixed_params: Record<string, string>
  header_media_col: string | null
  header_media_fixed: string | null
}

const CAMPAIGNS_KEY = ['campaigns']

export const campaignKey = (campaignId: number) => [...CAMPAIGNS_KEY, campaignId]

export function useCampaign(campaignId: number | null) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}', { path: { campaign_id: campaignId ?? 0 }, signal }),
    enabled: campaignId !== null,
    staleTime: 0,
  })
}

/**
 * Lê o estado de agora, ignorando o cache. Uma resposta perdida não diz o que aconteceu no servidor. O GET
 * em andamento é cancelado: ele pode ter saído antes do pedido que se quer conferir.
 */
export async function fetchCampaignNow(
  queryClient: QueryClient,
  campaignId: number,
): Promise<Campaign> {
  await queryClient.cancelQueries({ queryKey: campaignKey(campaignId), exact: true })
  return queryClient.fetchQuery({
    queryKey: campaignKey(campaignId),
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}', { path: { campaign_id: campaignId }, signal }),
    staleTime: 0,
    retry: false,
  })
}

/** Só estas mudam sozinhas no servidor; as demais dependem de uma ação do usuário. */
export function isLiveStatus(status: CampaignStatus | undefined): boolean {
  return status === 'running' || status === 'scheduled'
}

/** Mesma chave de `useCampaign`, com polling enquanto a campanha estiver viva. */
export function useLiveCampaign(campaignId: number) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}', { path: { campaign_id: campaignId }, signal }),
    staleTime: 0,
    refetchInterval: (query) =>
      isLiveStatus(query.state.data?.status) ? env.pollIntervalMs : false,
  })
}

export function useCampaigns(filters: CampaignFilters) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, 'list', filters],
    queryFn: ({ signal }) => api.get('/campaigns', { query: filters, signal }),
    placeholderData: keepPreviousData,
  })
}

export function useRecipients(campaignId: number, filters: RecipientFilters, live: boolean) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'recipients', filters],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/recipients', {
        path: { campaign_id: campaignId },
        query: filters,
        signal,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: live ? env.pollIntervalMs : false,
  })
}

export function useCampaignFailures(campaignId: number, live: boolean) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'failures'],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/failures', { path: { campaign_id: campaignId }, signal }),
    refetchInterval: live ? env.pollIntervalMs : false,
  })
}

/** Funil real (M3): o servidor calcula tudo; a tela só mostra, com os denominadores que ele informa. */
export function useCampaignFunnel(campaignId: number, live: boolean) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'funnel'],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/funnel', { path: { campaign_id: campaignId }, signal }),
    refetchInterval: live ? env.pollIntervalMs : false,
  })
}

/** `silent`: a tela trata o erro (sem o toast global). */
export interface CampaignActionOptions {
  silent?: boolean
}

/** A resposta da transição é o estado real: entra no cache antes do GET, para a tela não mostrar ação velha. */
function storeCampaign(queryClient: QueryClient, campaign: Campaign): void {
  queryClient.setQueryData(campaignKey(campaign.id), campaign)
  void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY })
}

export function usePauseCampaign({ silent = false }: CampaignActionOptions = {}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (campaignId: number) =>
      api.post('/campaigns/{campaign_id}/pause', { path: { campaign_id: campaignId } }),
    onSuccess: (campaign) => storeCampaign(queryClient, campaign),
    meta: { silent },
  })
}

export function useResumeCampaign({ silent = false }: CampaignActionOptions = {}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (campaignId: number) =>
      api.post('/campaigns/{campaign_id}/resume', { path: { campaign_id: campaignId } }),
    onSuccess: (campaign) => storeCampaign(queryClient, campaign),
    meta: { silent },
  })
}

export function useCreateCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ body, key }: { body: CampaignCreateBody; key: string }) =>
      api.post('/campaigns', { body, header: { 'Idempotency-Key': key } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    meta: { silent: true },
  })
}

export function usePatchCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, body }: { campaignId: number; body: CampaignPatchBody }) =>
      api.patch('/campaigns/{campaign_id}', { path: { campaign_id: campaignId }, body }),
    // Sem esperar o GET: quem chamou registra a nova versão antes de ela chegar pela query.
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    meta: { silent: true },
  })
}

interface UploadInput {
  campaignId: number
  file: File
  mapping: RecipientMappingBody
}

export function useUploadRecipients() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, file, mapping }: UploadInput) => {
      const form = new FormData()
      form.append('file', file)
      form.append('mapping', JSON.stringify(mapping))
      // O arquivo é a lista inteira: quem saiu dele não pode continuar na fila de envio.
      form.append('replace', 'true')
      return api.post('/campaigns/{campaign_id}/recipients', {
        path: { campaign_id: campaignId },
        form,
      })
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    meta: { silent: true },
  })
}

/**
 * A resposta não diz a que versões se refere, então elas entram na chave: mudou a lista ou a configuração,
 * a estimativa anterior sai de cena e uma resposta atrasada não tem como ocupar o lugar da nova.
 */
export function useCampaignEstimate(
  campaignId: number | null,
  versions: { recipients: number; config: number } | null,
) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'estimate', versions],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/estimate', {
        path: { campaign_id: campaignId ?? 0 },
        signal,
      }),
    enabled: campaignId !== null && versions !== null,
    staleTime: 0,
    refetchOnMount: 'always',
  })
}

export function useRecipientPreview(campaignId: number | null, index: number) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'preview', index],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/preview', {
        path: { campaign_id: campaignId ?? 0 },
        query: { index },
        signal,
      }),
    enabled: campaignId !== null,
  })
}

interface StartInput {
  campaignId: number
  /** A versão da lista apresentada na revisão: sem ela, o backend recusa o início. */
  expectedRecipientsVersion: number
  expectedConfigVersion: number
  /** ISO com offset explícito. Ausente = começar agora. */
  scheduledAt?: string
}

/** Nunca repete sozinho: uma falha de rede pode ter acontecido depois do start ser aceito. */
export function useStartCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      campaignId,
      expectedRecipientsVersion,
      expectedConfigVersion,
      scheduledAt,
    }: StartInput) =>
      api.post('/campaigns/{campaign_id}/start', {
        path: { campaign_id: campaignId },
        body: {
          expected_recipients_version: expectedRecipientsVersion,
          expected_config_version: expectedConfigVersion,
          ...(scheduledAt ? { scheduled_at: scheduledAt } : {}),
        },
      }),
    // Sem esperar o GET: quem chamou conclui o início antes de a campanha aparecer fora de rascunho.
    onSettled: () => void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    retry: false,
    meta: { silent: true },
  })
}

export function useCancelCampaign({ silent = false }: CampaignActionOptions = {}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (campaignId: number) =>
      api.post('/campaigns/{campaign_id}/cancel', { path: { campaign_id: campaignId } }),
    // Sem esperar o GET: quem chamou sai da tela antes de a campanha aparecer cancelada nela.
    onSuccess: (campaign) => storeCampaign(queryClient, campaign),
    meta: { silent },
  })
}

export function downloadRecipientsReport(
  campaignId: number,
  filters: RecipientReportFilters,
): Promise<Blob> {
  return api.download('/campaigns/{campaign_id}/recipients/report.csv', {
    path: { campaign_id: campaignId },
    query: filters,
  })
}

export function downloadInvalidRecipients(campaignId: number): Promise<Blob> {
  return api.download('/campaigns/{campaign_id}/recipients/export.csv', {
    path: { campaign_id: campaignId },
  })
}

export type RateChangeBody = components['schemas']['RateChangeIn']
export type DeadlineBody = components['schemas']['DeadlineIn']

/** Só admin. Muda apenas o ritmo (até o teto aprovado); o worker aplica sem reiniciar. */
export function useChangeCampaignRate() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, body }: { campaignId: number; body: RateChangeBody }) =>
      api.post('/campaigns/{campaign_id}/rate', { path: { campaign_id: campaignId }, body }),
    onSuccess: (campaign) => storeCampaign(queryClient, campaign),
    meta: { silent: true },
  })
}

/** Só admin. Campanha iniciada: só definir ou antecipar o prazo final. */
export function useChangeCampaignDeadline() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, body }: { campaignId: number; body: DeadlineBody }) =>
      api.post('/campaigns/{campaign_id}/deadline', { path: { campaign_id: campaignId }, body }),
    onSuccess: (campaign) => storeCampaign(queryClient, campaign),
    meta: { silent: true },
  })
}
