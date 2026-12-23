import { vividPalette } from './metric-config';
import type { SimpleMetricConfig } from './simple-dashboard-core';

export const probePalette = { ...vividPalette, crimson: '#E11D48', ruby: '#991B1B' } as const;

export function probeResultRates(source: string) {
  return (
    code: number,
    name: string,
    display_name: string,
    color: string,
    description = `result_code=${code} 的探测占比。`
  ): SimpleMetricConfig => ({
    name,
    display_name,
    description,
    unit: 'percent',
    query: `avg(${source}{__$labels__} == bool ${code}) * 100`,
    color
  });
}
