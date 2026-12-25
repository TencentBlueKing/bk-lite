import { describe, expect, it, vi } from 'vitest';

import {
  buildFiltersFromDashboardLayout,
  syncDashboardLayoutFilterBindings,
} from '@/app/ops-analysis/(pages)/view/dashBoard/hooks/useDashboardLayoutSync';
import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import { toComposedValueConfig } from '@/app/ops-analysis/composedLineBar/config';
import {
  applyQuerySourcePatch,
  composedRenderStatus,
  loadGroupedQuerySources,
  readWidgetQuerySources,
} from '@/app/ops-analysis/composedLineBar/querySources';

const param = (name: string): ParamItem => ({
  name,
  alias_name: name,
  type: 'string',
  filterType: 'filter',
  value: null,
});

const composed = toComposedValueConfig({
  sources: [
    {
      chartType: 'line',
      dataSource: 11,
      dataSourceParams: [param('organization')],
      filterBindings: { organization__string: true },
      dimensionField: 'day',
      valueField: 'cpu',
      mergeTitle: '延迟',
      x: 0,
      y: 0,
      w: 6,
      h: 4,
      groupId: null,
    },
    {
      chartType: 'bar',
      dataSource: 12,
      dataSourceParams: [param('region')],
      filterBindings: { region__string: true },
      dimensionField: 'day',
      valueField: 'n',
      mergeTitle: '流量',
      x: 6,
      y: 0,
      w: 6,
      h: 4,
      groupId: null,
    },
  ],
});

describe('readWidgetQuerySources', () => {
  it('keeps a stored line on the single top-level source', () => {
    expect(readWidgetQuerySources({
      chartType: 'line',
      dataSource: 3,
      dataSourceParams: [param('organization')],
      filterBindings: { organization__string: true },
      dimensionField: 'day',
      valueField: 'cpu',
    })).toEqual([{
      slot: 'only',
      chartType: 'line',
      dataSource: 3,
      dataSourceParams: [param('organization')],
      filterBindings: { organization__string: true },
    }]);
  });

  it('reads both composed sources and skips a malformed composed value', () => {
    expect(composed.ok).toBe(true);
    if (!composed.ok) return;
    expect(readWidgetQuerySources(composed.valueConfig).map((source) => source.dataSource))
      .toEqual([11, 12]);
    expect(readWidgetQuerySources({
      chartType: 'composedLineBar',
      dataSource: 9,
      dimensionField: 'day',
      valueField: 'cpu',
    })).toEqual([]);
  });
});

describe('composedRenderStatus', () => {
  it('does not fail the widget when only one source failed', () => {
    expect(composedRenderStatus('card', [
      { settled: true, failed: true, hasData: false },
      { settled: true, failed: false, hasData: true },
    ])).toEqual({ widgetId: 'card', status: 'ready' });
    expect(composedRenderStatus('card', [
      { settled: true, failed: true, hasData: false },
      { settled: true, failed: false, hasData: false },
    ])).toEqual({ widgetId: 'card', status: 'empty' });
    expect(composedRenderStatus('card', [
      { settled: true, failed: true, hasData: false },
      { settled: true, failed: true, hasData: false },
    ]).status).toBe('failed');
    expect(composedRenderStatus('card', [
      { settled: false, failed: false, hasData: false },
      { settled: true, failed: false, hasData: true },
    ]).status).toBe('loading');
  });
});

describe('loadGroupedQuerySources', () => {
  it('shares one request for the same signature and keeps a one-sided failure drawable', async () => {
    const load = vi.fn(async (source: { dataSource?: string | number }) => {
      if (source.dataSource === 12) throw new Error('down');
      return [{ day: 'a' }];
    });
    const shared = await loadGroupedQuerySources([
      { source: { slot: 0, dataSource: 11 }, requestSignature: 'same' },
      { source: { slot: 1, dataSource: 11 }, requestSignature: 'same' },
    ], load);
    expect(load).toHaveBeenCalledTimes(1);
    expect(shared.bySlot.get(0)?.data).toEqual([{ day: 'a' }]);
    expect(shared.bySlot.get(1)?.data).toEqual([{ day: 'a' }]);
    expect(composedRenderStatus('card', shared.groups).status).toBe('ready');

    const split = await loadGroupedQuerySources([
      { source: { slot: 0, dataSource: 11 }, requestSignature: 'a' },
      { source: { slot: 1, dataSource: 12 }, requestSignature: 'b' },
    ], load);
    expect(split.bySlot.get(0)?.failed).toBe(false);
    expect(split.bySlot.get(1)?.failed).toBe(true);
    expect(composedRenderStatus('card', split.groups).status).toBe('ready');
  });
});

describe('dashboard filter scan', () => {
  it('sees both composed sources', () => {
    expect(composed.ok).toBe(true);
    if (!composed.ok) return;
    const filters = buildFiltersFromDashboardLayout({
      layout: [{
        i: 'card',
        x: 0,
        y: 0,
        w: 8,
        h: 6,
        name: '合成',
        valueConfig: composed.valueConfig,
      }],
      previousDefinitions: [],
      dataSources: [],
    });
    expect(filters.map((item) => item.key).sort()).toEqual(['organization', 'region']);
  });

  it('再次发现筛选时只保留仍跟随的组合图数据源', () => {
    expect(composed.ok).toBe(true);
    if (!composed.ok) return;
    const valueConfig = applyQuerySourcePatch(composed.valueConfig, [
      { slot: 0, filterBindings: { organization__string: true, stale__string: true } },
      { slot: 1, filterBindings: { region__string: false } },
    ]);
    const layout = [{ i: 'card', x: 0, y: 0, w: 8, h: 6, name: '组合图', valueConfig }];
    const filters = buildFiltersFromDashboardLayout({ layout, previousDefinitions: [], dataSources: [] });
    expect(filters.map((entry) => entry.key)).toEqual(['organization']);

    const synced = syncDashboardLayoutFilterBindings(layout, filters, []);
    const card = synced[0];
    const sources = readWidgetQuerySources('valueConfig' in card ? card.valueConfig : undefined);
    expect(sources.map((source) => source.filterBindings)).toEqual([
      { organization__string: true },
      { region__string: false },
    ]);
    expect(buildFiltersFromDashboardLayout({
      layout: synced,
      previousDefinitions: filters,
      dataSources: [],
    })).toEqual(filters);
  });

  it('writes a filter patch back onto the matching source', () => {
    expect(composed.ok).toBe(true);
    if (!composed.ok) return;
    const next = applyQuerySourcePatch(composed.valueConfig, [
      { slot: 1, filterBindings: { region__string: false } },
    ]);
    const sources = readWidgetQuerySources(next);
    expect(sources[0]?.filterBindings).toEqual({ organization__string: true });
    expect(sources[1]?.filterBindings).toEqual({ region__string: false });
    expect(next).not.toHaveProperty('dataSource');
  });
});
