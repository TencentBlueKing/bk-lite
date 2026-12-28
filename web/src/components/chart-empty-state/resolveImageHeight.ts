export const CHART_EMPTY_IMAGE_MAX = 117;
export const CHART_EMPTY_IMAGE_MIN = 20;
export const CHART_EMPTY_TEXT_RESERVE = 28;
export const CHART_EMPTY_IMAGE_DEFAULT = 48;

export function resolveChartEmptyImageHeight(width: number, height: number): number {
  const usableWidth = Number.isFinite(width) && width > 0 ? width : 0;
  const usableHeight = Number.isFinite(height) && height > 0 ? height : 0;
  if (!usableWidth && !usableHeight) {
    return CHART_EMPTY_IMAGE_DEFAULT;
  }

  const basis = usableHeight || usableWidth;
  const available = usableHeight
    ? usableHeight - CHART_EMPTY_TEXT_RESERVE
    : basis;
  if (available < CHART_EMPTY_IMAGE_MIN) {
    return 0;
  }

  const scaled = Math.round(basis * 0.4);
  return Math.min(
    CHART_EMPTY_IMAGE_MAX,
    available,
    Math.max(CHART_EMPTY_IMAGE_MIN, scaled),
  );
}
