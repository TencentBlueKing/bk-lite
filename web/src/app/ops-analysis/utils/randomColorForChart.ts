import { buildChartPalette } from '@/utils/chartPalette';
import { OpsChartThemeName, resolveOpsChartThemeName } from './chartTheme';

const legendColorCache = new Map<OpsChartThemeName, string[]>()

export const randomColorForLegend = (themeName?: OpsChartThemeName) => {
  const resolvedThemeName = themeName ?? resolveOpsChartThemeName()
  const cached = legendColorCache.get(resolvedThemeName)
  if (cached) return cached
  const colors = buildChartPalette(resolvedThemeName === 'dark'
    ? [1, 0.92, 0.84, 0.76]
    : [1, 0.8, 0.6, 0.4])
  legendColorCache.set(resolvedThemeName, colors)
  return colors
}
