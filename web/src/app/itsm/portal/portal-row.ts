/** 按 12 栏把组件分成同一行。半宽两个一行，整行独占。窄屏由样式再折行。 */
export function groupPortalRows<T extends { width: number }>(widgets: T[]): T[][] {
  const rows: T[][] = [];
  let row: T[] = [];
  let span = 0;
  widgets.forEach(item => {
    const width = item.width === 12 ? 12 : 6;
    if (span + width > 12) {
      rows.push(row);
      row = [];
      span = 0;
    }
    row.push(item);
    span += width;
    if (span === 12) {
      rows.push(row);
      row = [];
      span = 0;
    }
  });
  if (row.length) rows.push(row);
  return rows;
}
