/**
 * Lightweight module-level cache for the latest confirmed `setupNeeded` status.
 *
 * Prevents HomePage remounts (e.g. navigating `/` -> `/styles` -> `/`) from
 * resetting `setupNeeded` back to `null` and flashing a broken intermediate
 * workbench / "我的项目 0" state while model settings reload in the background.
 */

let cachedSetupNeeded: boolean | null = null

export function readCachedSetupNeeded(): boolean | null {
  return cachedSetupNeeded
}

export function writeCachedSetupNeeded(needed: boolean): void {
  cachedSetupNeeded = needed
}

export function resetCachedSetupNeededForTests(): void {
  cachedSetupNeeded = null
}
