import { lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

import { ProtectedRoute, RequireRole } from '@/auth/guards'
import { AppLayout } from '@/layout/AppLayout'
import { LoginPage } from '@/pages/LoginPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { CampaignDetailPage } from '@/pages/campaigns/CampaignDetailPage'
import { CampaignsPage } from '@/pages/campaigns/CampaignsPage'
import { InboxPage } from '@/pages/inbox/InboxPage'
import { SettingsPage } from '@/pages/placeholders'
import { TemplatesPage } from '@/pages/templates/TemplatesPage'

import { CAMPAIGN_CREATORS, SETTINGS_ROLES } from './navigation'

// Fora do bundle principal: as duas telas que carregam o Papaparse.
const ContactsPage = lazy(() =>
  import('@/pages/contacts/ContactsPage').then((module) => ({ default: module.ContactsPage })),
)
const NewCampaignPage = lazy(() =>
  import('@/pages/campaigns/new/NewCampaignPage').then((module) => ({
    default: module.NewCampaignPage,
  })),
)

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route index element={<Navigate to="/campanhas" replace />} />
          <Route path="/campanhas" element={<CampaignsPage />} />
          <Route element={<RequireRole roles={CAMPAIGN_CREATORS} />}>
            <Route path="/campanhas/nova" element={<NewCampaignPage />} />
          </Route>
          <Route path="/campanhas/:id" element={<CampaignDetailPage />} />
          <Route path="/templates" element={<TemplatesPage />} />
          <Route path="/contatos" element={<ContactsPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route element={<RequireRole roles={SETTINGS_ROLES} />}>
            <Route path="/configuracoes" element={<SettingsPage />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  )
}
