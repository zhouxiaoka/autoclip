import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React from 'react'
import { acToast } from '../ui/toast'

/**
 * 外部链接处理工具
 * 在Tauri环境中安全地打开外部链接
 */

// 检测是否在Tauri环境中
const isTauri = () => {
  return typeof window !== 'undefined' && Boolean((window as unknown as Record<string, unknown>).__TAURI__ || (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__)
}

/**
 * 复制文本到系统剪贴板（Tauri 优先走原生 clipboard-manager，再降级 navigator.clipboard）
 */
export const copyTextToClipboard = async (text: string): Promise<boolean> => {
  if (isTauri()) {
    try {
      const { writeText } = await import('@tauri-apps/plugin-clipboard-manager')
      if (typeof writeText === 'function') {
        await writeText(text)
        return true
      }
    } catch (error) {
      console.warn('Tauri clipboard-manager writeText 失败，尝试 navigator.clipboard:', error)
    }
  }
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch (error) {
    console.warn('navigator.clipboard.writeText 失败:', error)
  }
  return false
}

const fallbackCopyAndNotify = async (url: string): Promise<void> => {
  const copied = await copyTextToClipboard(url)
  const msg = copied
    ? t('链接已复制到剪贴板:{{value1}}', { value1: url })
    : t('请手动访问:{{value1}}', { value1: url })
  if (copied && typeof acToast?.info === 'function') {
    acToast.info(msg, 6)
    return
  }
  if (!copied && typeof acToast?.warning === 'function') {
    acToast.warning(msg, 8)
    return
  }
  if (typeof alert === 'function') {
    alert(msg)
  }
}

/**
 * 打开外部链接
 * - Tauri 桌面端：先走 plugin-shell `open(url)`；失败则走原生 Rust 命令 `open_external_url`；
 *   两者都失败时绝不靠 WebView2 静默返回 `null` 的 `window.open()` 吞错，直接复制链接到剪贴板并给出清晰提示。
 * - Web 端：检查 `window.open()` 返回值，若被拦截返回 `null` 也走剪贴板降级提示。
 * @param url 要打开的URL
 * @returns 是否成功拉起外部浏览器
 */
export const openExternalLink = async (url: string): Promise<boolean> => {
  if (isTauri()) {
    try {
      const { open } = await import('@tauri-apps/plugin-shell')
      await open(url)
      return true
    } catch (shellError) {
      console.warn('Tauri plugin-shell open 失败，尝试原生 open_external_url 兜底:', shellError)
    }

    try {
      const { invoke } = await import('@tauri-apps/api/core')
      await invoke('open_external_url', { url })
      return true
    } catch (nativeError) {
      console.warn('原生 open_external_url 兜底也失败，降级为剪贴板复制:', nativeError)
      await fallbackCopyAndNotify(url)
      return false
    }
  }

  try {
    const opened = typeof window !== 'undefined' && typeof window.open === 'function'
      ? window.open(url, '_blank', 'noopener,noreferrer')
      : null
    if (opened) {
      return true
    }
  } catch (error) {
    console.warn('Web window.open 打开外部链接失败:', error)
  }

  await fallbackCopyAndNotify(url)
  return false
}

/**
 * 创建一个可点击的外部链接组件
 * @param url 链接地址
 * @param text 显示文本
 * @param className CSS类名
 */
export const ExternalLink: React.FC<{
  url: string
  text: string
  className?: string
}> = ({ url, text, className }) => {
  useTranslation()
  const handleClick = (e: React.MouseEvent) => {
    e.preventDefault()
    openExternalLink(url)
  }

  return (
    <a
      href={url}
      onClick={handleClick}
      className={className}
      style={{ 
        color: '#1890ff',
        cursor: 'pointer',
        textDecoration: 'underline'
      }}
    >
      {text}
    </a>
  )
}
