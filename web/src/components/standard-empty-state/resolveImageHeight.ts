export const STANDARD_EMPTY_IMAGE_MIN = 48;
export const STANDARD_EMPTY_IMAGE_MAX = 117;
export const STANDARD_EMPTY_IMAGE_DEFAULT = 100;

export function resolveStandardEmptyImageHeight(width: number, height: number): number {
  const usableWidth = Number.isFinite(width) && width > 0 ? width : 0;
  const usableHeight = Number.isFinite(height) && height > 0 ? height : 0;
  if (!usableWidth && !usableHeight) {
    return STANDARD_EMPTY_IMAGE_DEFAULT;
  }

  const shorter = Math.min(
    usableWidth || usableHeight,
    usableHeight || usableWidth,
  );
  const scaled = Math.round(shorter * 0.22);
  return Math.min(
    STANDARD_EMPTY_IMAGE_MAX,
    Math.max(STANDARD_EMPTY_IMAGE_MIN, scaled),
  );
}
