import type { VideoHighlight } from "@/types";

export function sortHighlightsByStartSec(items: VideoHighlight[]): VideoHighlight[] {
  return [...items].sort((a, b) => a.startSec - b.startSec);
}

export function getSelectedHighlights(items: VideoHighlight[]): VideoHighlight[] {
  return sortHighlightsByStartSec(items.filter((item) => item.selected));
}

export function computeHighlightTotalDuration(items: VideoHighlight[]): number {
  const total = items.reduce((sum, item) => sum + Math.max(0, item.endSec - item.startSec), 0);
  return Number(total.toFixed(2));
}
