import { describe, expect, it, vi } from 'vitest';

import * as chartDisplay from '@/app/ops-analysis/utils/chartDisplay';
import { isReferenceGuideSeriesId } from '@/app/ops-analysis/utils/barLineGuides';
import { formatVisibleChartValue } from '@/app/ops-analysis/utils/chartValueFormat';
import {
  getWidgetComponent,
} from '@/app/ops-analysis/components/widgetRegistry';
import { isChartTypeSupportedOnSurface } from '@/app/ops-analysis/utils/chartTypeSurface';
import { getChartTypeList } from '@/app/ops-analysis/constants/common';

import {
  composeLineBarOption,
  buildComposedLineBarCsv,
  type ComposeLineBarOptionInput,
} from '@/app/ops-analysis/composedLineBar/option';
import {
  COMPOSED_LINE_BAR_CHART_TYPE,
  toComposedValueConfig,
} from '@/app/ops-analysis/composedLineBar/config';

const palette = ['#5470C6', '#91CC75', '#FAC858', '#EE6666'];

const saved = toComposedValueConfig({
  sources: [
    {
      chartType: 'bar',
      dimensionField: 'day',
      valueFields: ['cpu', 'mem'],
      stackBars: true,
      unit: 'ms',
      referenceLines: [{ name: '警戒', value: 10, color: '#dc2626' }],
      mergeTitle: '延迟',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      groupId: null,
    },
    {
      chartType: 'line',
      dimensionField: 'day',
      valueFields: ['cpu', 'disk'],
      unit: '次',
      referenceLines: [{ name: '警戒', value: 4, color: '#2563eb' }],
      mergeTitle: '流量',
      x: 8,
      y: 0,
      w: 8,
      h: 4,
      groupId: null,
    },
  ],
});

if (!saved.ok) {
  throw new Error('fixture config did not save');
}

const config = saved.valueConfig;

const input = (patch?: Partial<ComposeLineBarOptionInput>): ComposeLineBarOptionInput => ({
  config,
  palette,
  singleSeriesName: '值',
  otherName: '其他',
  payloads: [
    {
      rows: [
        { day: 'a', cpu: 2, mem: 3 },
        { day: 'b', cpu: 4, mem: 1 },
      ],
    },
    {
      rows: [
        { day: 'b', cpu: 5, disk: 0 },
        { day: 'c', cpu: 1, disk: 2 },
      ],
    },
  ],
  ...patch,
});

const guideLabel = (series: { id?: string; markLine?: unknown } | undefined) => {
  const markLine = series?.markLine as { data?: Array<{ label?: { formatter?: string; color?: string } }> } | undefined;
  return markLine?.data?.[0];
};

describe('composeLineBarOption', () => {
  it('shares one category axis, keeps every series, and suffixes the partner name', () => {
    const presentBar = vi.spyOn(chartDisplay, 'presentBar');
    const draw = composeLineBarOption(input());
    expect(presentBar).not.toHaveBeenCalled();
    presentBar.mockRestore();
    expect(draw.kind).toBe('chart');
    if (draw.kind !== 'chart' || !draw.option) return;
    expect(draw.option.xAxis.data).toEqual(['a', 'b', 'c']);
    expect(draw.option.legend.show).toBe(false);
    expect(draw.option.grid).toMatchObject({ containLabel: true, right: 40 });
    expect(Array.isArray(draw.option.yAxis)).toBe(true);
    const axes = draw.option.yAxis as Array<{ minInterval?: number; splitLine?: { show?: boolean } }>;
    expect(axes[0]?.minInterval).toBe(1);
    expect(axes[1]?.splitLine?.show).toBe(false);
    const drawn = draw.option.series.filter((series) => !isReferenceGuideSeriesId(series.id));
    expect(drawn.map((series) => series.name)).toEqual(['cpu', 'mem', 'cpu (流量)', 'disk']);
    expect(drawn.map((series) => series.type)).toEqual(['bar', 'bar', 'line', 'line']);
    expect(drawn[0]?.stack).toBe('composed-stack-0');
    expect(drawn[2]?.stack).toBeUndefined();
    expect(drawn[3]?.stack).toBeUndefined();
    expect(drawn[0]?.yAxisIndex).toBe(0);
    expect(drawn[2]?.yAxisIndex).toBe(1);
    expect(drawn[2]?.data).toEqual([null, 5, 1]);
    expect(drawn[3]?.data).toEqual([null, 0, 2]);
    expect(draw.legend).toEqual([
      { name: 'cpu' },
      { name: 'mem' },
      { name: 'cpu (流量)', mark: 'line' },
      { name: 'disk', mark: 'line' },
    ]);
    expect(draw.colors[0]).toBe('#5470C6');
    expect(draw.colors[1]).toBe('#91CC75');
    expect(draw.colors[2]).toBe('#FAC858');
    expect(draw.colors[3]).toBe('#EE6666');
    expect(drawn[0]?.symbol).toBeUndefined();
    expect(drawn[2]).toMatchObject({
      symbol: 'emptyCircle',
      showSymbol: true,
      showAllSymbol: true,
    });
    expect(drawn[3]).toMatchObject({ symbol: 'emptyCircle', showSymbol: true });
    expect(drawn[2]?.lineStyle).toMatchObject({ type: 'solid' });
    expect(drawn[3]?.lineStyle).toMatchObject({ type: 'solid' });
    expect(drawn[2]?.lineStyle?.type).not.toBe('dashed');
    expect(drawn[2]?.symbolSize).toBe(8);
    const text = draw.option.tooltip.formatter([
      { seriesName: 'cpu', seriesIndex: 0, value: 2, axisValueLabel: 'a' },
      { seriesName: 'cpu (流量)', seriesIndex: 1, value: null, axisValueLabel: 'a' },
      { seriesName: 'disk', seriesIndex: 2, value: 0, axisValueLabel: 'a' },
      { seriesName: '', seriesId: 'ops-reference-guide', seriesIndex: 3, value: 10, axisValueLabel: 'a' },
    ]);
    expect(text).toContain(`cpu: ${formatVisibleChartValue(2, { unit: 'ms' })}`);
    expect(text).toContain(`disk: ${formatVisibleChartValue(0, { unit: '次' })}`);
    expect(text).not.toContain('cpu (流量)');
    expect(text).not.toContain('ops-reference-guide');
    const left = draw.option.series.find((series) => series.id === 'ops-reference-guide');
    const right = draw.option.series.find((series) => series.id === 'ops-reference-guide:1');
    expect(guideLabel(left)?.label?.formatter).toBe('警戒 (延迟)');
    expect(guideLabel(left)?.label?.color).toBe('#dc2626');
    expect(guideLabel(right)?.label?.formatter).toBe('警戒 (流量)');
    expect(guideLabel(right)?.label?.color).toBe('#2563eb');
  });

  it('shrinks hollow circles for a narrower plot and hides them when they would cover the line', () => {
    const wide = composeLineBarOption(input({ plotWidth: 640 }));
    const narrow = composeLineBarOption(input({ plotWidth: 280 }));
    const crowded = composeLineBarOption(input({ plotWidth: 80 }));
    const lineOf = (draw: ReturnType<typeof composeLineBarOption>) => (
      draw.option?.series.find((series) => series.type === 'line' && !isReferenceGuideSeriesId(series.id))
    );
    const wideLine = lineOf(wide);
    const narrowLine = lineOf(narrow);
    const crowdedLine = lineOf(crowded);
    expect(wideLine).toMatchObject({ showSymbol: true, symbol: 'emptyCircle', symbolSize: 8 });
    expect(narrowLine?.showSymbol).toBe(true);
    expect(narrowLine?.symbol).toBe('emptyCircle');
    expect(narrowLine?.symbolSize).toBeLessThan(wideLine?.symbolSize ?? 0);
    expect(narrowLine?.lineStyle).toMatchObject({ type: 'solid' });
    expect(crowdedLine).toMatchObject({
      showSymbol: false,
      showAllSymbol: false,
      symbol: 'emptyCircle',
      symbolSize: 8,
    });
    expect(crowdedLine?.lineStyle).toMatchObject({ type: 'solid' });
  });

  it('draws the successful bar when the other source failed', () => {
    const presentBar = vi.spyOn(chartDisplay, 'presentBar');
    const draw = composeLineBarOption(input({
      payloads: [
        { rows: [{ day: 'a', cpu: 2, mem: 3 }] },
        { failed: true },
      ],
    }));
    expect(presentBar).toHaveBeenCalledTimes(1);
    presentBar.mockRestore();
    expect(draw.kind).toBe('chart');
    expect(draw.sourceErrors).toEqual([{ slot: 1, name: '流量' }]);
    const drawn = draw.option?.series.filter((series) => !isReferenceGuideSeriesId(series.id)) ?? [];
    expect(drawn.map((series) => series.type)).toEqual(['bar', 'bar']);
    expect(drawn.map((series) => series.name)).toEqual(['cpu', 'mem']);
  });

  it('refuses an axis when the categories do not overlap', () => {
    const draw = composeLineBarOption(input({
      payloads: [
        { rows: [{ day: 'a', cpu: 1, mem: 1 }] },
        { rows: [{ day: 'z', cpu: 1, disk: 1 }] },
      ],
    }));
    expect(draw.kind).toBe('no-overlap');
    expect(draw.option).toBeUndefined();
  });

  it('uses each source schema title for series and export names', () => {
    const schemas = [
      [
        { key: 'cpu', title: '处理器', value_type: 'number' as const },
        { key: 'mem', title: '内存', value_type: 'number' as const },
      ],
      [
        { key: 'cpu', title: '处理器', value_type: 'number' as const },
        { key: 'disk', title: '磁盘', value_type: 'number' as const },
      ],
    ] as const;
    const draw = composeLineBarOption(input({ schemas: [schemas[0], schemas[1]] }));
    expect(draw.kind).toBe('chart');
    if (draw.kind !== 'chart' || !draw.option) return;
    const drawn = draw.option.series.filter((series) => !isReferenceGuideSeriesId(series.id));
    expect(drawn.map((series) => series.name)).toEqual(['处理器', '内存', '处理器 (流量)', '磁盘']);
    expect(buildComposedLineBarCsv({
      ...input({ schemas: [schemas[0], schemas[1]] }),
      labels: { dimension: '分类', time: '时间' },
    })?.headers).toEqual(['分类', '处理器', '内存', '处理器 (流量)', '磁盘']);
  });
});

describe('buildComposedLineBarCsv', () => {
  it('exports the union, hidden series, and blank gaps', () => {
    const table = buildComposedLineBarCsv({
      ...input(),
      labels: { dimension: '分类', time: '时间' },
    });
    expect(table?.headers).toEqual(['分类', 'cpu', 'mem', 'cpu (流量)', 'disk']);
    expect(table?.rows).toEqual([
      ['a', formatVisibleChartValue(2, { unit: 'ms' }), formatVisibleChartValue(3, { unit: 'ms' }), '', ''],
      ['b', formatVisibleChartValue(4, { unit: 'ms' }), formatVisibleChartValue(1, { unit: 'ms' }), formatVisibleChartValue(5, { unit: '次' }), formatVisibleChartValue(0, { unit: '次' })],
      ['c', '', '', formatVisibleChartValue(1, { unit: '次' }), formatVisibleChartValue(2, { unit: '次' })],
    ]);
    expect(JSON.stringify(table)).not.toContain('发起侧说明');
  });

  it('returns null when the categories do not overlap', () => {
    expect(buildComposedLineBarCsv({
      ...input({
        payloads: [
          { rows: [{ day: 'a', cpu: 1, mem: 1 }] },
          { rows: [{ day: 'z', cpu: 1, disk: 1 }] },
        ],
      }),
      labels: { dimension: '分类', time: '时间' },
    })).toBeNull();
  });
});

describe('composed line bar surface', () => {
  it('mounts only on the dashboard and stays out of the chart picker', () => {
    expect(getChartTypeList().some((item) => item.value === COMPOSED_LINE_BAR_CHART_TYPE)).toBe(false);
    expect(isChartTypeSupportedOnSurface(COMPOSED_LINE_BAR_CHART_TYPE, 'dashboard')).toBe(true);
    expect(isChartTypeSupportedOnSurface(COMPOSED_LINE_BAR_CHART_TYPE, 'screen')).toBe(false);
    expect(isChartTypeSupportedOnSurface(COMPOSED_LINE_BAR_CHART_TYPE, 'report')).toBe(false);
    expect(getWidgetComponent(COMPOSED_LINE_BAR_CHART_TYPE, 'dashboard')).not.toBeNull();
    expect(getWidgetComponent(COMPOSED_LINE_BAR_CHART_TYPE, 'screen')).toBeNull();
    expect(getWidgetComponent(COMPOSED_LINE_BAR_CHART_TYPE, 'report')).toBeNull();
    expect(getWidgetComponent('not-a-chart')).toBeNull();
  });
});
