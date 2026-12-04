/** 同一行门户卡片对齐到内容高度，最高不超过这一行的上限。超过上限才在卡片内部滚动。 */
export function alignPortalRow(naturals: number[], cap: number) {
  const finite = naturals.filter(height => Number.isFinite(height) && height > 0);
  const row = Math.min(cap, Math.max(0, ...finite));
  return naturals.map(natural => ({
    height: row,
    scroll: natural > cap,
  }));
}
