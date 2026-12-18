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
import { useTemplateCatalog } from '../features/studio/templateCatalogClient'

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
  const { items: styleCatalogItems } = useTemplateCatalog()
  const { theme, toggleTheme } = useTheme()
  const appUpdate = useAppUpdate()
  const updatePending = appUpdate.phase === 'downloading' || appUpdate.phase === 'ready' || appUpdate.phase === 'failed' || appUpdate.phase === 'restarting'
  const keepAwakeHeld = useKeepAwakeHeld()

  return (
    <AntHeader
      style={{
        padding: '0 clamp(12px, 4vw, 56px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        height: '64px',
        lineHeight: 'normal',
        overflow: 'visible',
        position: 'sticky',
        top: 0,
        zIndex: 1000,
        backdropFilter: 'blur(10px)',
        background: 'color-mix(in srgb, var(--ac-bg) 78%, transparent)',
        borderBottom: '1px solid var(--ac-line-2)',
      }}
    >
      {/* Wordmark + calm top navigation */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '20px' }}>
        <div
          style={{ display: 'flex', alignItems: 'center', cursor: 'pointer' }}
          onClick={() => navigate('/')}
        >
          <span
            style={{
              fontFamily: 'var(--ac-font-serif)',
              fontSize: '26px',
              color: 'var(--ac-ink)',
              letterSpacing: '0.3px',
            }}
          >
            Auto<em style={{ fontStyle: 'italic' }}>Clip</em>
          </span>
        </div>
        <nav
          aria-label="Primary"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '4px',
            background: 'var(--ac-sel, #EFEDE9)',
            padding: '3px',
            borderRadius: '10px',
          }}
        >
          <button
            type="button"
            onClick={() => navigate('/')}
            aria-current={isProjects ? 'page' : undefined}
            style={{
              border: 0,
              background: isProjects ? 'var(--ac-card)' : 'transparent',
              color: isProjects ? 'var(--ac-ink)' : 'var(--ac-sub)',
              boxShadow: isProjects ? '0 1px 2px rgba(0, 0, 0, 0.06)' : 'none',
              fontSize: '13px',
              fontWeight: 500,
              padding: '6px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              transition: 'all 140ms ease',
            }}
          >
            {t('项目')}
          </button>
          <button
            type="button"
            onClick={() => navigate('/styles')}
            aria-current={isStyles ? 'page' : undefined}
            data-testid="nav-styles-tab"
            style={{
              border: 0,
              background: isStyles ? 'var(--ac-card)' : 'transparent',
              color: isStyles ? 'var(--ac-ink)' : 'var(--ac-sub)',
              boxShadow: isStyles ? '0 1px 2px rgba(0, 0, 0, 0.06)' : 'none',
              fontSize: '13px',
              fontWeight: 500,
              padding: '6px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              transition: 'all 140ms ease',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
            }}
          >
            <span>{t('styles_lib.nav_title')}</span>
            {styleCatalogItems.length > 0 && (
              <span
                data-testid="nav-styles-count"
                style={{
                  fontSize: '11px',
                  fontWeight: 600,
                  padding: '1px 6px',
                  borderRadius: '999px',
                  background: isStyles
                    ? 'color-mix(in srgb, var(--ac-ink) 10%, transparent)'
                    : 'color-mix(in srgb, var(--ac-ink) 7%, transparent)',
                  color: isStyles ? 'var(--ac-ink)' : 'var(--ac-muted)',
                  lineHeight: 1.3,
                }}
              >
                {styleCatalogItems.length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => navigate('/calendar')}
            aria-current={isCalendar ? 'page' : undefined}
            style={{
              border: 0,
              background: isCalendar ? 'var(--ac-card)' : 'transparent',
              color: isCalendar ? 'var(--ac-ink)' : 'var(--ac-sub)',
              boxShadow: isCalendar ? '0 1px 2px rgba(0, 0, 0, 0.06)' : 'none',
              fontSize: '13px',
              fontWeight: 500,
              padding: '6px 14px',
              borderRadius: '8px',
              cursor: 'pointer',
              transition: 'all 140ms ease',
            }}
          >
            {t('publish.calendar.title')}
          </button>
        </nav>
      </div>

      {/* Right side */}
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
          aria-label={theme === 'dark' ? t("切换到亮色模式") : t("切换到暗色模式")}
          title={theme === 'dark' ? t("切换到亮色模式") : t("切换到暗色模式")}
          style={{
            color: 'var(--ac-sub)',
            border: '1px solid var(--ac-line)',
            borderRadius: '999px',
            width: '36px',
            height: '36px',
            padding: 0,
            background: 'var(--ac-card)',
          }}
        />
        <Button
          type="text"
          icon={<SettingOutlined />}
          onClick={() => navigate('/settings')}
          aria-current={isSettings ? 'page' : undefined}
          style={{
            color: isSettings ? 'var(--ac-ink)' : 'var(--ac-sub)',
            border: '1px solid var(--ac-line)',
            borderRadius: '999px',
            height: '36px',
            padding: '0 16px',
            background: isSettings ? 'var(--ac-line-2)' : 'var(--ac-card)',
          }}
        >{t("设置")}</Button>
        </div>
      </div>
    </AntHeader>
  )
}

export default Header
