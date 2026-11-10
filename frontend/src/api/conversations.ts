import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { api } from './client'
import type { components, operations } from './schema'

export type Conversation = components['schemas']['ConversationOut']
export type InboxMessage = components['schemas']['MessageOut']

type ConversationFilters = NonNullable<
  operations['list_conversations_conversations_get']['parameters']['query']
>

const CONVERSATIONS_KEY = ['conversations']
/** Só leitura: a Inbox atualiza sozinha, sem nenhuma mutação. */
const REFRESH_MS = 15_000

export function useConversations(filters: ConversationFilters) {
  return useQuery({
    queryKey: [...CONVERSATIONS_KEY, filters],
    queryFn: ({ signal }) => api.get('/conversations', { query: filters, signal }),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  })
}

export function useConversationMessages(conversationId: number | null, page = 1) {
  return useQuery({
    queryKey: [...CONVERSATIONS_KEY, conversationId, 'messages', page],
    queryFn: ({ signal }) =>
      api.get('/conversations/{conversation_id}/messages', {
        path: { conversation_id: conversationId as number },
        query: { page, page_size: 50 },
        signal,
      }),
    enabled: conversationId !== null,
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  })
}
