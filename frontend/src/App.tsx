import { Suspense, lazy, useEffect } from 'react'
import { Routes, Route, useLocation } from 'react-router-dom'
import { Layout } from 'antd'
import { SkeletonGrid } from './ui'
import './styles/motion-pages.css'
import HomePage from './pages/HomePage'
import SettingsReturnListener from './features/studio/SettingsReturnListener'
import DeepLinkHost from './features/studio/DeepLinkHost'
import KeyGuidePrompt from './features/settings/KeyGuidePrompt'
import QuitGuard from './features/studio/quitGuard'
import KeepAwakeGuard from './features/studio/KeepAwakeGuard'
import BackendCrashBanner from './desktop/BackendCrashBanner'
import { startKeyGuideWatch } from './features/settings/keyGuideWatch'
import { startShareDeepLinkWatch } from './features/share/deepLinkShareWatch'
import { refreshSponsorPromo, startSponsorPromoWatch } from './features/settings/sponsorPromoWatch'
import Header from './components/Header'
import { UpdateProvider } from './desktop/UpdatePrompt'
import { ToastHost } from './ui/ToastHost'
import { trackPageview } from './analytics/posthog'
import { startWorkflowObserver } from './analytics/observer'

const ProjectDetailPage = lazy(() => import('./pages/ProjectDetailPage'))
const StylesLibraryPage = lazy(() => import('./pages/StylesLibraryPage'))
const PublishClipPage = lazy(() => import('./pages/PublishClipPage'))
const PublishCalendarPage = lazy(() => import('./pages/PublishCalendarPage'))
const PublishListPage = lazy(() => import('./pages/PublishListPage'))
const PublishWeekPage = lazy(() => import('./pages/PublishWeekPage'))
const ImportReview = lazy(() => import('./features/studio/ImportReview'))
const StudioEditor = lazy(() => import('./features/studio/StudioEditor'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

const { Content } = Layout

function RouteFallback() {
  return (
    <div className="ac-page" style={{ paddingTop: 40 }}>
      <SkeletonGrid count={3} variant="project" />
    </div>
  )
}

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
  useEffect(() => startShareDeepLinkWatch(), [])
  const inStudioWorkbench = /^\/project\/[^/]+\/studio(\/[^/]+)?$/.test(location.pathname) && !new URLSearchParams(location.search).get('publish')

  return (
    <UpdateProvider>
      <Layout>
        {!inStudioWorkbench && <Header />}
        <SponsorPromoHost />
        <SettingsReturnListener />
        <DeepLinkHost />
        <KeyGuidePrompt />
        <QuitGuard />
        <KeepAwakeGuard />
        <BackendCrashBanner />
        <ToastHost />
        <Content>
          <Suspense fallback={<RouteFallback />}>
            <div key={location.pathname} className="ac-route-stage">
              <Routes>
                <Route path="/" element={<HomePage />} />
                <Route path="/styles" element={<StylesLibraryPage />} />
                <Route path="/import/:id" element={<ImportReview />} />
                <Route path="/project/:id/studio" element={<StudioEditor />} />
                <Route path="/project/:id/studio/:draftId" element={<StudioEditor />} />
                <Route path="/calendar" element={<PublishCalendarPage />} />
                <Route path="/project/:id/publish/week" element={<PublishWeekPage />} />
                <Route path="/project/:id/publish/:clipId" element={<PublishClipPage />} />
                <Route path="/project/:id/publish" element={<PublishListPage />} />
                <Route path="/project/:id" element={<ProjectDetailPage />} />
                <Route path="/settings" element={<SettingsPage />} />
              </Routes>
            </div>
          </Suspense>
        </Content>
      </Layout>
    </UpdateProvider>
  )
}

export default App
