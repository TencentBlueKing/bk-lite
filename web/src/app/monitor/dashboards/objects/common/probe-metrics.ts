import type { SimpleMetricConfig } from './simple-dashboard-core';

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
