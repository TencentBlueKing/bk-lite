import { useMemo } from 'react';
import { useThemeMode, useThemeTokens } from '@/theme';

export interface ChartColors {
  axisLine: string;
  splitLine: string;
  axisLabel: string;
  background: string;
  tooltipBg: string;
  tooltipBorder: string;
  textPrimary: string;
  textSecondary: string;
  textTertiary: string;
  /** 主色系列 */
  primary: string;
  success: string;
  warning: string;
  danger: string;
  /** 图表系列色 */
  series: string[];
  /** 渐变辅助 */
  gradientAlpha: [number, number];
}

const lightColors: ChartColors = {
  axisLine: '#e8e8e8',
  splitLine: '#f0f0f0',
  axisLabel: '#7f92a7',
  background: '#ffffff',
  tooltipBg: '#ffffff',
  tooltipBorder: '#e8e8e8',
  textPrimary: '#1d2b3a',
  textSecondary: '#5a6d7f',
  textTertiary: '#7f92a7',
  primary: '#155AEF',
  success: '#52c41a',
  warning: '#faad14',
  danger: '#f5222d',
  series: ['#155AEF', '#36BFFA', '#15B77E', '#F97316', '#EF4444', '#8B5CF6', '#EC4899', '#F59E0B'],
  gradientAlpha: [0.25, 0.02],
};

const darkColors: ChartColors = {
  axisLine: '#2A3441',
  splitLine: '#1C232D',
  axisLabel: '#98A2B3',
  background: '#161B22',
  tooltipBg: '#1C232D',
  tooltipBorder: '#2A3441',
  textPrimary: '#F2F4F7',
  textSecondary: '#D0D5DD',
  textTertiary: '#98A2B3',
  primary: '#4C82F5',
  success: '#32D583',
  warning: '#FDB022',
  danger: '#F97066',
  series: ['#4C82F5', '#36BFFA', '#32D583', '#FB923C', '#F97066', '#A78BFA', '#F472B6', '#FBBF24'],
  gradientAlpha: [0.3, 0.02],
};

const useChartColors = (): ChartColors => {
  const { mode } = useThemeMode();
  const tokens = useThemeTokens();
  return useMemo(() => {
    const modeColors = mode === 'dark' ? darkColors : lightColors;
    return {
      ...modeColors,
      axisLine: tokens.chartAxisLine,
      splitLine: tokens.chartSplitLine,
      axisLabel: tokens.chartAxisLabel,
      background: tokens.chartBackground,
      tooltipBg: tokens.chartTooltipBackground,
      tooltipBorder: tokens.chartTooltipBorder,
      textPrimary: tokens.chartTextPrimary,
      textSecondary: tokens.chartTextSecondary,
      textTertiary: tokens.chartTextTertiary,
      primary: tokens.chartPrimary,
      success: tokens.chartSuccess,
      warning: tokens.chartWarning,
      danger: tokens.chartError,
      series: [tokens.chartPrimary, ...modeColors.series.slice(1)],
    };
  }, [mode, tokens]);
};

export default useChartColors;
