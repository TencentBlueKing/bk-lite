'use client';

import { useMemo } from 'react';
import { useECharts } from '../../../shared/widgets/useECharts';
import { buildEsLineOption, type EsLineInput } from './line-option';

export default function EsPlot({ input }: { input: EsLineInput }) {
  const option = useMemo(() => buildEsLineOption(input), [input]);
  const { containerRef } = useECharts(option);
  return <div ref={containerRef} className="h-full w-full" />;
}
