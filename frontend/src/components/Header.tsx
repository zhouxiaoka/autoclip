import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React from 'react'
import LanguageSelect from './LanguageSelect'
import { Layout, Button } from 'antd'
import { SettingOutlined, BulbOutlined, MoonOutlined } from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useTheme } from '../context/ThemeContext'
import { UpdateToast, useAppUpdate } from '../desktop/UpdatePrompt'
import { Icon } from '../ui'
import { useKeepAwakeHeld } from '../features/studio/KeepAwakeGuard'
import { shouldShowStylesNavCount, useTemplateCatalog } from '../features/studio/templateCatalogClient'
import './Header.css'

const { Header: AntHeader } = Layout

// Calm Premium header — see DESIGN.md
const Header: React.FC = () => {
  useTranslation()
  const navigate = useNavigate()
  const location = useLocation()
  const isSettings = location.pathname === '/settings'
  const isCalendar = location.pathname === '/calendar'
  const isStyles = location.pathname === '/styles'
  const isProjects = !isSettings && !isCalendar && !isStyles
  const { items: styleCatalogItems, loaded: styleCatalogLoaded } = useTemplateCatalog()
  const showStyleNavCount = shouldShowStylesNavCount(styleCatalogItems, styleCatalogLoaded)
  const { theme, toggleTheme } = useTheme()
  const appUpdate = useAppUpdate()
  const updatePending = appUpdate.phase === 'downloading' || appUpdate.phase === 'ready' || appUpdate.phase === 'failed' || appUpdate.phase === 'restarting'
  const keepAwakeHeld = useKeepAwakeHeld()

  return (
    <AntHeader className="ac-header">
      {/* Wordmark */}
      <div className="ac-header-brand" onClick={() => navigate('/')}>
        <span className="ac-header-wordmark">
          Auto<em style={{ fontStyle: 'italic' }}>Clip</em>
        </span>
      </div>

      {/* Primary navigation — never wraps characters vertically; drops to row 2 on <= 720px */}
      <nav aria-label="Primary" className="ac-header-nav">
        <button
          type="button"
          className={`ac-header-nav-btn${isProjects ? ' is-active' : ''}`}
          onClick={() => navigate('/')}
          aria-current={isProjects ? 'page' : undefined}
        >
          {t('项目')}
        </button>
        <button
          type="button"
          className={`ac-header-nav-btn${isStyles ? ' is-active' : ''}`}
          onClick={() => navigate('/styles')}
          aria-current={isStyles ? 'page' : undefined}
          data-testid="nav-styles-tab"
        >
          <span>{t('styles_lib.nav_title')}</span>
          {showStyleNavCount && (
            <span className="ac-header-nav-count" data-testid="nav-styles-count">
              {styleCatalogItems.length}
            </span>
          )}
        </button>
        <button
          type="button"
          className={`ac-header-nav-btn${isCalendar ? ' is-active' : ''}`}
          onClick={() => navigate('/calendar')}
          aria-current={isCalendar ? 'page' : undefined}
        >
          {t('publish.calendar.title')}
        </button>
      </nav>

      {/* Right side tools */}
      <div className="ac-header-actions">
        {keepAwakeHeld && (
          <span
            className="ac-keep-awake-pill"
            title={t('制作中，已阻止休眠')}
            aria-label={t('制作中，已阻止休眠')}
            style={{
              fontSize: '12px',
              color: 'var(--ac-sub)',
              border: '1px solid var(--ac-line)',
              borderRadius: '999px',
              padding: '4px 10px',
              background: 'var(--ac-card)',
              whiteSpace: 'nowrap',
              maxWidth: '42vw',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >{t('制作中，已阻止休眠')}</span>
        )}
        {updatePending && (
          <div className="ac-update-anchor">
            <button
              type="button"
              className="ac-update-icon"
              aria-expanded={appUpdate.toastVisible}
              aria-label={t('有新版本可用')}
              onClick={() => appUpdate.toastVisible ? appUpdate.snooze() : appUpdate.openUpdate()}
            >
              <Icon.Up size={16} />
            </button>
            <UpdateToast />
          </div>
        )}
        <div className="ac-header-permanent">
          <LanguageSelect />
          {/* 返回入口由各页面页头承担（见 DESIGN.md App Layer），顶栏只留全局动作 */}
          <Button
            type="text"
            icon={theme === 'dark' ? <BulbOutlined /> : <MoonOutlined />}
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? t('切换到亮色模式') : t('切换到暗色模式')}
            title={theme === 'dark' ? t('切换到亮色模式') : t('切换到暗色模式')}
            style={{
              color: 'var(--ac-sub)',
              border: '1px solid var(--ac-line)',
              borderRadius: '999px',
              width: '36px',
              height: '36px',
              padding: 0,
              background: 'var(--ac-card)',
              flexShrink: 0,
            }}
          />
          <Button
            type="text"
            className="ac-header-settings-btn"
            icon={<SettingOutlined />}
            onClick={() => navigate('/settings')}
            aria-current={isSettings ? 'page' : undefined}
            aria-label={t('设置')}
            style={{
              color: isSettings ? 'var(--ac-ink)' : 'var(--ac-sub)',
              border: '1px solid var(--ac-line)',
              borderRadius: '999px',
              height: '36px',
              padding: '0 16px',
              background: isSettings ? 'var(--ac-line-2)' : 'var(--ac-card)',
              whiteSpace: 'nowrap',
              flexShrink: 0,
            }}
          >
            <span className="ac-header-settings-label">{t('设置')}</span>
          </Button>
        </div>
      </div>
    </AntHeader>
  )
}

export default Header
