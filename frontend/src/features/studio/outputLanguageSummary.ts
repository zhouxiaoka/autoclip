import { PLATFORM_BY_ID } from './platformRegistry'

export type LauncherOutputLanguageResolution =
  | { mode: 'explicit'; code: string }
  | { mode: 'platform_zh'; code: 'zh' }
  | { mode: 'mixed'; code: 'source' }
  | { mode: 'source'; code: 'source' }

/**
 * Mirrors backend `resolve_output_language` policy for pre-run Home launcher transparency:
 * 1. Explicit `requestedLanguage` (anything other than `'source'`) ALWAYS wins across all platforms.
 * 2. When `'source'`:
 *    - If all selected platforms target Chinese domestic audiences (`audience_language === 'zh'`),
 *      output defaults to Chinese (`zh`).
 *    - If selected platforms mix Chinese domestic and international platforms, domestic copies default
 *      to Chinese while international copies follow the source video (`mixed`).
 *    - Otherwise (all international / original platforms), output strictly follows the source video (`source`).
 */
export function resolveLauncherOutputLanguage(
  requestedLanguage: string | null | undefined,
  platforms: readonly string[],
): LauncherOutputLanguageResolution {
  const req = String(requestedLanguage || 'source').trim()
  if (req && req !== 'source') {
    return { mode: 'explicit', code: req }
  }
  const selected = platforms.filter(Boolean)
  if (!selected.length) {
    return { mode: 'source', code: 'source' }
  }
  let zhCount = 0
  let globalCount = 0
  for (const id of selected) {
    const entry = PLATFORM_BY_ID[id]
    if (entry?.audience_language === 'zh') zhCount += 1
    else globalCount += 1
  }
  if (zhCount > 0 && globalCount === 0) {
    return { mode: 'platform_zh', code: 'zh' }
  }
  if (zhCount > 0 && globalCount > 0) {
    return { mode: 'mixed', code: 'source' }
  }
  return { mode: 'source', code: 'source' }
}
