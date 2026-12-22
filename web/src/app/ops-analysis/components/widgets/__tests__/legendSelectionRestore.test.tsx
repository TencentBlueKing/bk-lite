import { cleanup, fireEvent, render } from '@testing-library/react';
import * as echarts from 'echarts';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ComBar from '@/app/ops-analysis/components/widgets/comBar';
import ComLine from '@/app/ops-analysis/components/widgets/comLine';
import ComposedLineBar from '@/app/ops-analysis/components/widgets/composedLineBar';
import OpsAnalysisBar from '@/app/ops-analysis/components/ops-analysis-widgets/bar';
import OpsAnalysisLine from '@/app/ops-analysis/components/ops-analysis-widgets/line';
import { toComposedValueConfig } from '@/app/ops-analysis/composedLineBar/config';

interface ChartUpdate {
  option: echarts.EChartsOption;
  notMerge?: boolean;
  replaceMerge?: string[];
}

const updates: ChartUpdate[] = [];

vi.mock('echarts-for-react', () => ({
  default: ({
    option,
    notMerge,
    replaceMerge,
  }: ChartUpdate) => {
    updates.push({ option, notMerge, replaceMerge });
    return <div data-testid="chart" />;
  },
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const rawData = {
  cpu: [
    ['2026-09-04 09:11', 1],
    ['2026-09-04 09:12', 2],
  ],
  mem: [
    ['2026-09-04 09:11', 3],
    ['2026-09-04 09:12', 4],
  ],
};

const charts = [
  ['comLine', ComLine],
  ['comBar', ComBar],
  ['ops-analysis line', OpsAnalysisLine],
  ['ops-analysis bar', OpsAnalysisBar],
] as const;

const legendSelected = (option: echarts.EChartsOption) => {
  const legend = Array.isArray(option.legend) ? option.legend[0] : option.legend;
  return legend?.selected;
};

const isSeriesSelected = (chart: echarts.ECharts, name: string) => {
  const legend = chart.getModel().getComponent('legend', 0) as { isSelected: (seriesName: string) => boolean };
  return legend.isSelected(name);
};

afterEach(() => {
  cleanup();
  updates.length = 0;
});

describe('dashboard axis and zoom defaults', () => {
  it.each([
    ['line', ComLine, [1, 0], 'dashed', 'line'],
    ['bar', ComBar, [0, 0], 'solid', 'shadow'],
  ] as const)('%s preserves its behavior for metrics of different scales', (kind, Chart, indexes, split, pointer) => {
    render(<Chart rawData={{ ...rawData, mem: [['2026-09-04 09:11', 1000]] }} />);
    const option = updates.at(-1)!.option;
    expect(Array.isArray(option.yAxis)).toBe(kind === 'line');
    const left = Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis;
    expect(left).toMatchObject({ splitLine: { lineStyle: { type: split } } });
    expect(option.series).toMatchObject(indexes.map((yAxisIndex) => ({ type: kind, yAxisIndex })));
    expect(option.tooltip).toMatchObject({ axisPointer: { type: pointer } });
    expect(Boolean(option.dataZoom)).toBe(kind === 'line');
  });
});

describe('line and bar legend restore', () => {
  it.each(charts)('%s selects every series again after legend selection returns to empty', (_name, Chart) => {
    const view = render(<Chart rawData={rawData} loading={false} />);
    const cpu = view.getByText('cpu');

    fireEvent.click(cpu);
    fireEvent.click(cpu);

    const hidden = updates.at(-2);
    const restored = updates.at(-1);
    expect(legendSelected(hidden?.option ?? {})).toMatchObject({ mem: false });
    expect(legendSelected(restored?.option ?? {})).toEqual({});
    expect(restored?.notMerge).toBe(false);
    expect(restored?.replaceMerge).toEqual(['series', 'xAxis', 'yAxis', 'legend']);

    const host = document.createElement('div');
    host.style.width = '400px';
    host.style.height = '300px';
    document.body.appendChild(host);
    const chart = echarts.init(host, undefined, { renderer: 'svg', width: 400, height: 300 });
    try {
      updates.forEach((update) => {
        chart.setOption(update.option, {
          notMerge: update.notMerge,
          replaceMerge: update.replaceMerge,
        });
      });
      expect(isSeriesSelected(chart, 'cpu')).toBe(true);
      expect(isSeriesSelected(chart, 'mem')).toBe(true);
    } finally {
      chart.dispose();
      host.remove();
    }
  });
});

const point = (name: string, at: string, value: number) => ({ [name]: [[at, value]] });

describe('composed line bar legend restore', () => {
  it('selects every series again after legend selection returns to empty', () => {
    const saved = toComposedValueConfig({
      sources: [
        {
          chartType: 'line',
          mergeTitle: '新建',
          x: 0,
          y: 0,
          w: 8,
          h: 4,
          groupId: null,
        },
        {
          chartType: 'bar',
          mergeTitle: '闭环',
          x: 8,
          y: 0,
          w: 8,
          h: 4,
          groupId: null,
        },
      ],
    });
    if (!saved.ok) throw new Error('composed fixture');
    const at = '2026-09-04 09:11';
    const view = render(
      <ComposedLineBar
        rawData={{
          payloads: [
            { rows: { ...point('cpu', at, 1), ...point('mem', at, 3) } },
            { rows: point('closed', at, 2) },
          ],
        }}
        loading={false}
        config={saved.valueConfig}
      />,
    );
    fireEvent.click(view.getByText('cpu'));
    fireEvent.click(view.getByText('cpu'));

    const hidden = updates.at(-2);
    const restored = updates.at(-1);
    expect(legendSelected(hidden?.option ?? {})).toMatchObject({ mem: false, closed: false });
    expect(legendSelected(restored?.option ?? {})).toEqual({});
    expect(restored?.notMerge).toBe(false);
    expect(restored?.replaceMerge).toEqual(['series', 'xAxis', 'yAxis', 'legend']);
  });
});
