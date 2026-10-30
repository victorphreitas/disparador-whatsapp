import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { components } from './schema'

export type Campaign = components['schemas']['CampaignOut']
export type CampaignCreateBody = components['schemas']['CampaignCreate']
export type CampaignPatchBody = components['schemas']['CampaignPatch']
export type CampaignPreview = components['schemas']['CampaignPreviewOut']
export type Estimate = components['schemas']['EstimateOut']
export type OutcomeType = components['schemas']['OutcomeType']
export type UploadResult = components['schemas']['UploadOut']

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

export function useCreateCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CampaignCreateBody) => api.post('/campaigns', { body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    meta: { silent: true },
  })
}

export function usePatchCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, body }: { campaignId: number; body: CampaignPatchBody }) =>
      api.patch('/campaigns/{campaign_id}', { path: { campaign_id: campaignId }, body }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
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

export function useCampaignEstimate(campaignId: number | null) {
  return useQuery({
    queryKey: [...CAMPAIGNS_KEY, campaignId, 'estimate'],
    queryFn: ({ signal }) =>
      api.get('/campaigns/{campaign_id}/estimate', {
        path: { campaign_id: campaignId ?? 0 },
        signal,
      }),
    enabled: campaignId !== null,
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
  /** ISO com offset (`saoPauloLocalToIso`). Ausente = começar agora, sem corpo na requisição. */
  scheduledAt?: string
}

/** Nunca repete sozinho: uma falha de rede pode ter acontecido depois do start ser aceito. */
export function useStartCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ campaignId, scheduledAt }: StartInput) =>
      api.post('/campaigns/{campaign_id}/start', {
        path: { campaign_id: campaignId },
        body: scheduledAt ? { scheduled_at: scheduledAt } : undefined,
      }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
    retry: false,
    meta: { silent: true },
  })
}

export function useCancelCampaign() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (campaignId: number) =>
      api.post('/campaigns/{campaign_id}/cancel', { path: { campaign_id: campaignId } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CAMPAIGNS_KEY }),
  })
}

export function downloadInvalidRecipients(campaignId: number): Promise<Blob> {
  return api.download('/campaigns/{campaign_id}/recipients/export.csv', {
    path: { campaign_id: campaignId },
  })
}
