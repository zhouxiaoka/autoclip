import { useEffect } from 'react'
import { Routes, Route, useLocation } from 'react-router-dom'
import { Layout } from 'antd'
import HomePage from './pages/HomePage'
import ProjectDetailPage from './pages/ProjectDetailPage'
import PublishClipPage from './pages/PublishClipPage'
import PublishListPage from './pages/PublishListPage'
import PublishWeekPage from './pages/PublishWeekPage'
import ImportReview from './features/studio/ImportReview'
import StudioEditor from './features/studio/StudioEditor'
import SettingsPage from './pages/SettingsPage'
import SettingsReturnListener from './features/studio/SettingsReturnListener'
import KeyGuidePrompt from './features/settings/KeyGuidePrompt'
import QuitGuard from './features/studio/quitGuard'
import KeepAwakeGuard from './features/studio/KeepAwakeGuard'
import BackendCrashBanner from './desktop/BackendCrashBanner'
import { startKeyGuideWatch } from './features/settings/keyGuideWatch'
import { refreshSponsorPromo, startSponsorPromoWatch } from './features/settings/sponsorPromoWatch'
import Header from './components/Header'
import { UpdateProvider } from './desktop/UpdatePrompt'
import { trackPageview } from './analytics/posthog'
import { startWorkflowObserver } from './analytics/observer'

const { Content } = Layout

// HashRouter 下手动上报 pageview（init 时已关闭自动 pageview）。桌面 webview 在 trackPageview 里跳过。
function usePageviewTracking() {
  const location = useLocation()
  useEffect(() => {
    trackPageview(location.pathname + location.search)
  }, [location.pathname, location.search])
}

function SponsorPromoHost() {
  const location = useLocation()
  useEffect(() => startSponsorPromoWatch(), [])
  useEffect(() => {
    if (location.pathname === '/settings') void refreshSponsorPromo('settings')
  }, [location.pathname])
  return null
}

function App() {
  console.log('🎬 App组件已加载');
  const location = useLocation()
  usePageviewTracking()
  useEffect(() => startWorkflowObserver(), [])
  useEffect(() => startKeyGuideWatch(), [])
  const inStudioWorkbench = /^\/project\/[^/]+\/studio(\/[^/]+)?$/.test(location.pathname) && !new URLSearchParams(location.search).get('publish')

  return (
    <UpdateProvider>
      <Layout>
        {!inStudioWorkbench && <Header />}
        <SponsorPromoHost />
        <SettingsReturnListener />
        <KeyGuidePrompt />
        <QuitGuard />
        <KeepAwakeGuard />
        <BackendCrashBanner />
        <Content>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/import/:id" element={<ImportReview />} />
            <Route path="/project/:id/studio" element={<StudioEditor />} />
            <Route path="/project/:id/studio/:draftId" element={<StudioEditor />} />
            <Route path="/project/:id/publish/week" element={<PublishWeekPage />} />
            <Route path="/project/:id/publish/:clipId" element={<PublishClipPage />} />
            <Route path="/project/:id/publish" element={<PublishListPage />} />
            <Route path="/project/:id" element={<ProjectDetailPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        </Content>
      </Layout>
    </UpdateProvider>
  )
}

export default App
