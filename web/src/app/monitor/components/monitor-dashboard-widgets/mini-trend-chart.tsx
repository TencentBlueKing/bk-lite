'use client';

import React from 'react';
import { useECharts } from '@/app/monitor/components/monitor-dashboard-widgets/useECharts';
import type { ChartData } from '@/app/monitor/components/monitor-dashboard-widgets/types';
import { useMiniTrendOption } from '@/app/monitor/utils/useMiniTrendOption';

export interface MiniTrendChartStyles {
  miniTrendPlaceholder?: string;
}

const miniTrendStyle = { lineWidth: 2, startAlpha: '3d', endAlpha: '05' };

export const MiniTrendChart = ({
  data,
  color,
  styles,
}: {
  data: ChartData[];
  color: string;
  styles: MiniTrendChartStyles;
}) => {
  const option = useMiniTrendOption(data, color, miniTrendStyle);

  const { containerRef } = useECharts(option);

  if (!option) {
    return <div className={styles.miniTrendPlaceholder} />;
  }

  return <div ref={containerRef} style={{ width: '100%', height: '100%' }} />;
};
