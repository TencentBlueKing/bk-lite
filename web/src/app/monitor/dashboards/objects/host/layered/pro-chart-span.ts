/**
 * 专业盘栅格。半宽在 720 以下才折成整行，避免内容区一窄就把左右图叠成两行。
 * 新盘不要再各写一套 col-span 断点。
 */
export function proChartSpan(kind: 'quarter' | 'third' | 'half' | 'full', width: number): string {
  if (kind === 'half') {
    if (width > 0 && width < 720) return 'col-span-12';
    return 'col-span-6';
  }
  if (width > 0 && width < 1024) return 'col-span-12';
  if (width > 0 && width < 1280) {
    if (kind === 'quarter') return 'col-span-6';
    return 'col-span-12';
  }
  if (kind === 'quarter') return 'col-span-3';
  if (kind === 'third') return 'col-span-4';
  return 'col-span-12';
}
