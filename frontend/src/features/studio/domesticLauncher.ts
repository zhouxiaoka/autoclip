import { creatorUploadUrl } from './platformRegistry'

export interface DomesticLaunchResult {
  copied: boolean
  savedPath: string
  revealed: boolean
  openedUrl: string
  mode: 'native' | 'browser'
}

/**
 * Zero-risk domestic publish launcher:
 * 1. Copies the complete post caption (title + description + hashtags).
 * 2. Saves (or reuses cached local path) and reveals the rendered MP4 in Finder/Explorer on desktop,
 *    or triggers a browser download on web.
 * 3. Opens the platform's official Creator Studio upload page.
 *
 * Uses zero headless-browser automation or scraped cookies, avoiding account risk controls.
 */
export async function launchDomesticPublish(input: {
  strategyId: string
  caption: string
  desktop: boolean
  cachedVideoPath?: string
  copyCaption: (text: string) => Promise<boolean>
  saveVideo: () => Promise<string>
  revealVideo: (localPath: string) => Promise<void>
  downloadInBrowser: () => void
  openCreatorPage: (url: string) => Promise<void> | void
}): Promise<DomesticLaunchResult> {
  const url = creatorUploadUrl(input.strategyId)
  if (!url) {
    throw new Error(`No creator upload URL for strategy: ${input.strategyId}`)
  }

  const copied = input.caption ? await input.copyCaption(input.caption) : false
  let savedPath = input.cachedVideoPath || ''
  let revealed = false

  if (input.desktop) {
    if (savedPath) {
      try {
        await input.revealVideo(savedPath)
        revealed = true
      } catch {
        savedPath = ''
      }
    }
    if (!savedPath) {
      savedPath = await input.saveVideo()
      if (savedPath) {
        await input.revealVideo(savedPath)
        revealed = true
      }
    }
  } else {
    input.downloadInBrowser()
  }

  await input.openCreatorPage(url)
  return {
    copied,
    savedPath,
    revealed,
    openedUrl: url,
    mode: input.desktop ? 'native' : 'browser',
  }
}
