import { describe, expect, it, vi } from 'vitest';

import {
  buildWidgetSubmitConfig,
  dashboardWidgetValueConfigPatch,
  mergeSanitizedWidgetValueConfig,
} from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import { getChartTypeList } from '@/app/ops-analysis/constants/common';
import type { ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import { chartDisplayControls } from '@/app/ops-analysis/utils/chartDisplay';
import {
  planLineBarMapping,
  type LineBarFieldMappingInput,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import * as lineBarFieldMapping from '@/app/ops-analysis/utils/lineBarFieldMapping';

import {
  COMPOSED_LINE_BAR_CHART_TYPE,
  parseComposedLineBarConfig,
  readComposedTitleLinks,
  toComposedValueConfig,
} from '@/app/ops-analysis/composedLineBar/config';

const lineSource = {
  chartType: 'line' as const,
  dataSource: 11,
  dataSourceParams: [{ name: 'org', alias_name: '组织', value: 'a' }],
  filterBindings: { time__timeRange: true },
  dimensionField: 'day',
  valueFields: ['cpu', 'mem'],
  unit: 'ms',
  unitId: 'ms',
  conversionFactor: 1,
  decimalPlaces: 2,
  displayLimit: 3,
  sortByValue: true,
  stackBars: true,
  referenceLines: [{ name: '警戒', value: 80, color: '#dc2626' }],
  thresholdColors: [{ value: '90', color: '#aa0000' }],
  mergeTitle: '延迟',
  mergeDescription: '发起侧说明',
  x: 0,
  y: 1,
  w: 8,
  h: 6,
  groupId: 'group-a',
  rawData: [{ day: 'd1' }],
};

const barSource = {
  chartType: 'bar' as const,
  dataSource: 'traffic',
  dataSourceParams: [{ name: 'region', alias_name: '区域', value: 'cn' }],
  filterBindings: { organization__string: false },
  dimensionField: 'day',
  valueField: 'n',
  seriesField: 'kind',
  displayLimit: 4,
  sortByValue: true,
  stackBars: true,
  referenceLines: [{ name: '基线', value: 0 }],
  thresholdColors: [{ value: '10', color: '#00aa00' }],
  mergeTitle: '流量',
  mergeDescription: '合并时的说明',
  interaction: {
    kind: 'data' as const,
    name: '下钻',
    url: 'https://example.com/traffic',
    openMode: 'newTab' as const,
  },
  x: 8,
  y: 2,
  w: 10,
  h: 5,
  groupId: null,
};

const draft = {
  interaction: {
    kind: 'title' as const,
    name: '打开',
    url: 'https://example.com/latency',
    openMode: 'sameTab' as const,
  },
  sources: [lineSource, barSource],
};

describe('composed line/bar config', () => {
  it('keeps a stored line, bar, or pie out of the composed pair', () => {
    expect(parseComposedLineBarConfig({
      chartType: 'line',
      dataSource: 1,
      dimensionField: 'day',
      valueField: 'cpu',
      sources: draft.sources,
    })).toBeNull();
    expect(parseComposedLineBarConfig({
      chartType: 'bar',
      dataSource: 1,
      dimensionField: 'day',
      valueField: 'cpu',
      stackBars: true,
    })).toBeNull();
    expect(parseComposedLineBarConfig({
      chartType: 'pie',
      dimensionField: 'name',
      valueField: 'value',
    })).toBeNull();
    expect(parseComposedLineBarConfig(null)).toBeNull();
    expect(getChartTypeList().some((item) => item.value === COMPOSED_LINE_BAR_CHART_TYPE)).toBe(false);
    expect(chartDisplayControls(COMPOSED_LINE_BAR_CHART_TYPE)).toEqual({
      limit: false,
      sort: false,
      stackBars: false,
      referenceLines: false,
      autoScroll: false,
    });
  });

  it('round-trips two sources and drops line-only display fields', () => {
    const saved = toComposedValueConfig(draft);
    expect(saved.ok).toBe(true);
    if (!saved.ok) return;

    expect(saved.valueConfig.chartType).toBe(COMPOSED_LINE_BAR_CHART_TYPE);
    expect(saved.valueConfig).not.toHaveProperty('dataSource');
    expect(saved.valueConfig).not.toHaveProperty('dimensionField');
    expect(saved.valueConfig).not.toHaveProperty('valueField');
    expect(saved.valueConfig).not.toHaveProperty('valueFields');
    expect(saved.valueConfig).not.toHaveProperty('seriesField');
    expect(saved.valueConfig).not.toHaveProperty('interaction');
    expect(saved.valueConfig).not.toHaveProperty('seriesVisibility');
    expect(saved.valueConfig.sources[0].interaction).toEqual(draft.interaction);

    const [initiator, partner] = saved.valueConfig.sources;
    expect(initiator.chartType).toBe('line');
    expect(initiator.valueFields).toEqual(['cpu', 'mem']);
    expect(initiator).not.toHaveProperty('seriesField');
    expect(initiator).not.toHaveProperty('displayLimit');
    expect(initiator).not.toHaveProperty('sortByValue');
    expect(initiator).not.toHaveProperty('stackBars');
    expect(initiator).not.toHaveProperty('rawData');
    expect(initiator.referenceLines).toEqual([{ name: '警戒', value: 80, color: '#dc2626' }]);
    expect(initiator.thresholdColors).toEqual([{ value: '90', color: '#aa0000' }]);
    expect(initiator.dataSource).toBe(11);
    expect(initiator.dataSourceParams).toEqual(lineSource.dataSourceParams);
    expect(initiator.filterBindings).toEqual({ time__timeRange: true });
    expect(initiator.unit).toBe('ms');
    expect(initiator.unitId).toBe('ms');
    expect(initiator.conversionFactor).toBe(1);
    expect(initiator.decimalPlaces).toBe(2);
    expect(initiator.mergeTitle).toBe('延迟');
    expect(initiator.mergeDescription).toBe('发起侧说明');
    expect(initiator.interaction).toEqual(draft.interaction);
    expect(initiator).toMatchObject({ x: 0, y: 1, w: 8, h: 6, groupId: 'group-a' });

    expect(partner.chartType).toBe('bar');
    expect(partner.valueField).toBe('n');
    expect(partner.seriesField).toBe('kind');
    expect(partner).not.toHaveProperty('valueFields');
    expect(partner.displayLimit).toBe(4);
    expect(partner.sortByValue).toBe(true);
    expect(partner.stackBars).toBe(true);
    expect(partner.referenceLines).toEqual([{ name: '基线', value: 0 }]);
    expect(partner.thresholdColors).toEqual([{ value: '10', color: '#00aa00' }]);
    expect(partner.mergeTitle).toBe('流量');
    expect(partner.mergeDescription).toBe('合并时的说明');
    expect(partner.interaction).toEqual(barSource.interaction);
    expect(partner.groupId).toBeNull();
    expect(partner.filterBindings).toEqual({ organization__string: false });

    expect(parseComposedLineBarConfig(saved.valueConfig)).toEqual(saved.valueConfig);
    expect(parseComposedLineBarConfig(JSON.parse(JSON.stringify(saved.valueConfig)))).toEqual(
      saved.valueConfig,
    );
  });

  it('plans each source as its own mapping input', () => {
    const spy = vi.spyOn(lineBarFieldMapping, 'planLineBarMapping');
    const saved = toComposedValueConfig(draft);
    const inputs = spy.mock.calls.map((call) => call[0]);
    spy.mockRestore();

    expect(saved.ok).toBe(true);
    expect(inputs).toEqual([
      { dimensionField: 'day', valueFields: ['cpu', 'mem'] },
      { dimensionField: 'day', valueField: 'n', seriesField: 'kind' },
    ] satisfies LineBarFieldMappingInput[]);

    const combined = planLineBarMapping({
      dimensionField: 'day',
      valueFields: ['cpu', 'mem'],
      valueField: 'n',
      seriesField: 'kind',
    });
    expect(combined.kind).toBe('conflict');
    if (!saved.ok) return;
    expect(planLineBarMapping(saved.valueConfig.sources[0]).kind).toBe('wide');
    expect(planLineBarMapping(saved.valueConfig.sources[1]).kind).toBe('long');
  });

  it('rejects a malformed pair and an incomplete source', () => {
    expect(parseComposedLineBarConfig({
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      sources: [lineSource],
    })).toBeNull();
    expect(parseComposedLineBarConfig({
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      sources: [{ ...lineSource, chartType: 'pie' }, barSource],
    })).toBeNull();
    expect(parseComposedLineBarConfig({
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      sources: [lineSource, barSource],
      seriesVisibility: { hidden: [{ slot: 2, seriesKey: 'cpu' }] },
    })?.chartType).toBe(COMPOSED_LINE_BAR_CHART_TYPE);
    expect(toComposedValueConfig({
      sources: [
        { ...lineSource, dimensionField: 'day', valueFields: undefined, valueField: undefined },
        barSource,
      ],
    })).toEqual({ ok: false, error: 'incomplete', slot: 0 });
    expect(toComposedValueConfig({
      sources: [
        lineSource,
        { ...barSource, valueFields: ['a', 'b'], seriesField: 'kind' },
      ],
    })).toEqual({ ok: false, error: 'conflict', slot: 1 });
  });

  it('omits composed keys when a line or bar save merges over a previous pair', () => {
    const existing = {
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      sources: [lineSource, barSource],
      seriesVisibility: { hidden: [{ slot: 0, seriesKey: 'cpu' }] },
      dataSource: 1,
      dimensionField: 'day',
      valueFields: ['cpu', 'mem'],
      seriesField: 'kind',
    } as ValueConfig;

    const asLine = mergeSanitizedWidgetValueConfig(
      existing,
      dashboardWidgetValueConfigPatch({
        name: '延迟',
        chartType: 'line',
        dataSource: 9,
        dimensionField: 'day',
        valueField: 'cpu',
      }),
      'line',
    );
    expect(asLine.chartType).toBe('line');
    expect(asLine).not.toHaveProperty('sources');
    expect(asLine).not.toHaveProperty('seriesVisibility');
    expect(asLine.dataSource).toBe(9);
    expect(planLineBarMapping(asLine).kind).toBe('legacy');

    const asBar = mergeSanitizedWidgetValueConfig(
      existing,
      dashboardWidgetValueConfigPatch({
        name: '流量',
        chartType: 'bar',
        dataSource: 4,
        dimensionField: 'day',
        valueFields: ['in', 'out'],
        stackBars: true,
      }),
      'bar',
    );
    expect(asBar).not.toHaveProperty('sources');
    expect(asBar).not.toHaveProperty('seriesVisibility');
    expect(planLineBarMapping(asBar).kind).toBe('wide');
    expect(asBar.stackBars).toBe(true);
  });

  it('keeps both sources when the composed form is submitted', () => {
    const submitted = buildWidgetSubmitConfig({
      values: {
        name: '合成',
        chartType: COMPOSED_LINE_BAR_CHART_TYPE,
        sources: [lineSource, barSource],
      },
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      showChartThemeMode: false,
      showTableFilterFields: false,
      selectedFields: [],
      thresholdColors: [],
      filterBindings: {},
      displayColumns: [],
      filterFields: [],
    });
    expect(submitted.error).toBeUndefined();
    const saved = toComposedValueConfig(submitted.config || {});
    expect(saved.ok).toBe(true);
    if (!saved.ok) return;
    expect(saved.valueConfig.sources[0]).toMatchObject({
      dataSource: 11,
      x: 0,
      y: 1,
      w: 8,
      h: 6,
    });
    expect(saved.valueConfig.sources[1]).toMatchObject({
      chartType: 'bar',
      x: 8,
      y: 2,
      w: 10,
      h: 5,
    });
    expect(saved.valueConfig).not.toHaveProperty('seriesVisibility');
  });

  it('rejects a composed confirm that lost source geometry instead of saving a partial draft', () => {
    const withoutCell = Object.fromEntries(
      Object.entries(lineSource).filter(([key]) => key !== 'x' && key !== 'y' && key !== 'w' && key !== 'h'),
    );
    const submitted = buildWidgetSubmitConfig({
      values: {
        name: '合成',
        chartType: COMPOSED_LINE_BAR_CHART_TYPE,
        sources: [withoutCell, barSource],
      },
      chartType: COMPOSED_LINE_BAR_CHART_TYPE,
      showChartThemeMode: false,
      showTableFilterFields: false,
      selectedFields: [],
      thresholdColors: [],
      filterBindings: {},
      displayColumns: [],
      filterFields: [],
    });
    expect(submitted.error).toBe('composedLineBarInvalid');
    expect(submitted.config).toBeUndefined();
  });

  it('shows one title link when both sources share it, and both when they differ', () => {
    const shared = {
      kind: 'title' as const,
      name: '详情',
      url: 'https://example.com/detail',
      openMode: 'sameTab' as const,
    };
    const same = toComposedValueConfig({
      sources: [
        { ...lineSource, interaction: shared },
        { ...barSource, interaction: shared },
      ],
    });
    expect(same.ok).toBe(true);
    if (!same.ok) return;
    expect(readComposedTitleLinks(same.valueConfig)).toEqual([shared]);

    const other = {
      kind: 'title' as const,
      name: '',
      url: 'https://example.com/other',
      openMode: 'newTab' as const,
    };
    const different = toComposedValueConfig({
      sources: [
        { ...lineSource, interaction: shared },
        { ...barSource, interaction: other },
      ],
    });
    expect(different.ok).toBe(true);
    if (!different.ok) return;
    expect(readComposedTitleLinks(different.valueConfig)).toEqual([
      shared,
      { ...other, name: barSource.mergeTitle },
    ]);
  });
});
