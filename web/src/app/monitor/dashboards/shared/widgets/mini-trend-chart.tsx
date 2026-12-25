'use client';

import React from 'react';
import { useECharts } from './useECharts';
import { ChartData } from '@/app/monitor/types';
import { useMiniTrendOption } from '@/app/monitor/utils/useMiniTrendOption';

export interface MiniTrendChartStyles {
  miniTrendPlaceholder?: string;
}

const miniTrendStyle = { lineWidth: 2.2, startAlpha: '40', endAlpha: '00' };

export const MiniTrendChart = ({
  data,
  color,
  styles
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
