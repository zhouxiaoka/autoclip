export const STYLES_LIBRARY_BATCH_SIZE = 60

export function nextProgressiveCount(
  currentCount: number,
  totalCount: number,
  batchSize: number = STYLES_LIBRARY_BATCH_SIZE,
): number {
  const safeBatch = Math.max(1, Math.floor(batchSize))
  const safeTotal = Math.max(0, Math.floor(totalCount))
  const safeCurrent = Math.max(safeBatch, Math.floor(currentCount))
  return Math.min(safeTotal, safeCurrent + safeBatch)
}

export function sliceProgressiveItems<T>(
  items: readonly T[],
  visibleCount: number,
  batchSize: number = STYLES_LIBRARY_BATCH_SIZE,
): { visibleItems: T[]; remainingCount: number; hasMore: boolean } {
  const safeBatch = Math.max(1, Math.floor(batchSize))
  const effectiveCount = Math.min(items.length, Math.max(safeBatch, Math.floor(visibleCount)))
  const visibleItems = items.slice(0, effectiveCount)
  const remainingCount = Math.max(0, items.length - visibleItems.length)
  return {
    visibleItems,
    remainingCount,
    hasMore: remainingCount > 0,
  }
}
