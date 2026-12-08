import { describe, expect, it } from 'vitest';

import { toComposedValueConfig } from '@/app/ops-analysis/composedLineBar/config';
import {
  buildDataFetchSignature,
  completeComposedDraft,
  rewriteComposedSourceParams,
} from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
import { buildWidgetSubmitConfig } from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';

const storedLine = {
  chartType: 'line',
  dataSource: 11,
  dataSourceParams: [{ name: 'org', value: 'old' }],
  dimensionField: 'day',
  valueFields: ['cpu'],
  mergeTitle: '延迟',
  x: 2,
  y: 3,
  w: 8,
  h: 6,
  groupId: null,
  params: { org: 'old' },
};

const validatedLine = {
  chartType: 'line',
  dataSource: 11,
  dimensionField: 'day',
  valueFields: ['mem'],
  params: { org: 'new' },
};

const partner = {
  chartType: 'bar',
  dataSource: 12,
  dimensionField: 'day',
  valueFields: ['n', 'm'],
  mergeTitle: '流量',
  x: 10,
  y: 0,
  w: 6,
  h: 4,
  groupId: null,
};

const submitInput = {
  chartType: 'composedLineBar',
  showChartThemeMode: false,
  showTableFilterFields: false,
  selectedFields: [],
  thresholdColors: [],
  filterBindings: {},
  displayColumns: [],
  filterFields: [],
};

describe('completeComposedDraft', () => {
  it('keeps unregistered geometry and converts params before confirm', () => {
    const merged = completeComposedDraft({
      name: '合成',
      chartType: '',
      sources: [validatedLine, partner],
    }, 'composedLineBar', {
      sources: [storedLine, partner],
    });
    expect(merged.chartType).toBe('composedLineBar');
    expect(merged).not.toHaveProperty('seriesVisibility');
    merged.sources = (merged.sources || []).map((source) => rewriteComposedSourceParams(
      source,
      (_dataSource, formParams) => Object.entries(formParams).map(([name, value]) => ({ name, value })),
    ));
    const submitted = buildWidgetSubmitConfig({
      ...submitInput,
      values: merged,
    });
    expect(submitted.error).toBeUndefined();
    const saved = toComposedValueConfig(submitted.config || {});
    expect(saved.ok).toBe(true);
    if (!saved.ok) return;
    expect(saved.valueConfig.sources[0]).toMatchObject({
      valueFields: ['mem'],
      x: 2,
      y: 3,
      w: 8,
      h: 6,
      dataSourceParams: [{ name: 'org', value: 'new' }],
    });
    expect(saved.valueConfig.sources[1]).toMatchObject({ x: 10, y: 0, w: 6, h: 4 });
    expect(saved.valueConfig).not.toHaveProperty('seriesVisibility');
  });

  it('leaves an ordinary line draft unchanged', () => {
    const values = { name: '折线', chartType: 'line', dimensionField: 'day', valueField: 'cpu' };
    expect(completeComposedDraft(values, 'line')).toBe(values);
  });
});

describe('buildDataFetchSignature composed sources', () => {
  it('changes when a source param changes and does not need a top-level data source', () => {
    const first = buildDataFetchSignature({
      chartType: 'composedLineBar',
      dataSource: '',
      sources: [{ dataSource: 11, dataSourceParams: [{ name: 'org', value: 'a' }] }],
    });
    const second = buildDataFetchSignature({
      chartType: 'composedLineBar',
      dataSource: '',
      sources: [{ dataSource: 11, dataSourceParams: [{ name: 'org', value: 'b' }] }],
    });
    expect(first).not.toBe(second);
    expect(first).toContain('org');
    expect(buildDataFetchSignature({ chartType: 'line', dataSource: 11 })).not.toContain('sources');
  });
});
