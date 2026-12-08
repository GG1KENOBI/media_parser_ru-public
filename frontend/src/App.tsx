import { Routes, Route } from 'react-router-dom'
import AppShell from '@/components/layout/AppShell'
import Feed from '@/pages/Feed'
import Dashboard from '@/pages/Dashboard'
import Summary from '@/pages/Summary'
import Reports from '@/pages/Reports'
import FocusPage from '@/pages/Focus'
import Delivery from '@/pages/Delivery'
import Telegram from '@/pages/Telegram'
import TgPosts from '@/pages/TgPosts'
import Parsers from '@/pages/Parsers'
import Classify from '@/pages/Classify'
import Pipeline from '@/pages/Pipeline'
import Knowledge from '@/pages/Knowledge'
import Archive from '@/pages/Archive'
import Settings from '@/pages/Settings'
import Admin from '@/pages/Admin'
import Help from '@/pages/Help'
import Placeholder from '@/pages/Placeholder'
import { TooltipProvider } from '@/components/ui/tooltip'
import { Toaster } from '@/components/ui/sonner'

export default function App() {
  return (
    <TooltipProvider>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Dashboard />} />
          <Route path="overview" element={<Dashboard />} />
          <Route path="feed" element={<Feed />} />
          <Route path="summary" element={<Summary />} />
          <Route path="reports" element={<Reports />} />
          <Route path="focus" element={<FocusPage />} />
          <Route path="delivery" element={<Delivery />} />
          <Route path="telegram" element={<Telegram />} />
          <Route path="tg-posts" element={<TgPosts />} />
          <Route path="parsers" element={<Parsers />} />
          <Route path="classify" element={<Classify />} />
          <Route path="pipeline" element={<Pipeline />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="archive" element={<Archive />} />
          <Route path="settings" element={<Settings />} />
          <Route path="admin" element={<Admin />} />
          <Route path="help" element={<Help />} />
          <Route path="*" element={<Placeholder title="Страница не найдена" />} />
        </Route>
      </Routes>
      <Toaster position="bottom-right" />
    </TooltipProvider>
  )
}
