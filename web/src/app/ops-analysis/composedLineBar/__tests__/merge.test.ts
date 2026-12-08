import { describe, expect, it, vi } from 'vitest';

import type { DashboardLayoutItem } from '@/app/ops-analysis/types/dashBoard';

import { buildAnalysisWidgetMenuItems, buildDashboardWidgetMenuKeys } from '@/app/ops-analysis/utils/widgetCsvMenu';
import {
  assessMerge,
  commitMerge,
  commitRecordedMerge,
  listMergeCandidates,
  splitComposedChart,
} from '@/app/ops-analysis/composedLineBar/merge';

const line = (
  id: string,
  patch: Partial<DashboardLayoutItem> & { valueConfig?: Record<string, unknown> } = {},
): DashboardLayoutItem => ({
  i: id,
  x: 0,
  y: 0,
  w: 8,
  h: 4,
  name: id,
  description: `${id}-desc`,
  ...patch,
  valueConfig: {
    chartType: 'line',
    dataSource: 1,
    dimensionField: 'day',
    valueField: 'n',
    ...(patch.valueConfig ?? {}),
  },
});

const rows = (days: string[], field = 'n') => days.map((day, index) => ({ day, [field]: index }));

describe('merge menu', () => {
  it('offers merge on an editable dashboard line and split on a composed card', () => {
    const lineConfig = { chartType: 'line', dimensionField: 'day', valueField: 'n' };
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: true,
      chartType: 'line',
      valueConfig: lineConfig,
    })).toContain('merge');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: true,
      chartType: 'pie',
      valueConfig: { chartType: 'pie' },
    })).not.toContain('merge');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: false,
      chartType: 'line',
      valueConfig: lineConfig,
    })).not.toContain('merge');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'screen',
      isEditMode: true,
      chartType: 'line',
      valueConfig: lineConfig,
    })).not.toContain('merge');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: true,
      shareMode: true,
      chartType: 'line',
      valueConfig: lineConfig,
    })).not.toContain('merge');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: true,
      chartType: 'composedLineBar',
      valueConfig: { chartType: 'composedLineBar' },
    })).toContain('split');
    expect(buildDashboardWidgetMenuKeys({
      surface: 'dashboard',
      isEditMode: true,
      chartType: 'composedLineBar',
      valueConfig: { chartType: 'composedLineBar' },
    })).not.toContain('merge');
  });
});

describe('assessMerge', () => {
  it('does not ask to confirm when categories and units match', () => {
    const layout = [
      line('a', { name: '延迟', valueConfig: { unit: 'ms' } }),
      line('b', { name: '流量', x: 8, valueConfig: { unit: 'ms' } }),
    ];
    const assessment = assessMerge({
      layout,
      initiatorId: 'a',
      partnerId: 'b',
      payloads: {
        initiator: { rows: rows(['d1', 'd2']) },
        partner: { rows: rows(['d1', 'd2']) },
      },
    });
    expect(assessment.kind).toBe('ready');
  });

  it('refuses zero overlap and leaves both widgets when commit is not called', () => {
    const layout = [line('a'), line('b', { x: 8, name: '流量' })];
    const assessment = assessMerge({
      layout,
      initiatorId: 'a',
      partnerId: 'b',
      payloads: {
        initiator: { rows: rows(['d1']) },
        partner: { rows: rows(['z9']) },
      },
    });
    expect(assessment).toEqual({ kind: 'refuse', reason: 'no-overlap' });
    expect(layout.map((item) => item.i)).toEqual(['a', 'b']);
  });

  it('confirms a partial overlap and different units', () => {
    const assessment = assessMerge({
      layout: [
        line('a', { valueConfig: { unit: 'ms' } }),
        line('b', { valueConfig: { unit: '次' } }),
      ],
      initiatorId: 'a',
      partnerId: 'b',
      payloads: {
        initiator: { rows: rows(['d1', 'd2']) },
        partner: { rows: rows(['d2', 'd3']) },
      },
    });
    expect(assessment.kind).toBe('confirm');
    if (assessment.kind !== 'confirm') return;
    expect(assessment.reasons).toEqual(['partial-overlap', 'different-units']);
  });
});

describe('listMergeCandidates', () => {
  it('lists other configured line and bar charts and skips itself, composed cards, and tables', () => {
    const layout = [
      line('a', { name: '新建' }),
      line('b', { name: '闭环', valueConfig: { chartType: 'bar' } }),
      line('c', { name: '合成', valueConfig: { chartType: 'composedLineBar', sources: [{}, {}] } }),
      line('d', { name: '表', valueConfig: { chartType: 'table' } }),
      line('e', {
        name: '未配',
        valueConfig: { dimensionField: undefined, valueField: undefined, valueFields: ['cpu'] },
      }),
    ];
    expect(listMergeCandidates(layout, 'a')).toEqual([
      { id: 'b', title: '闭环', chartType: 'bar' },
    ]);
    const onMerge = vi.fn();
    const items = buildAnalysisWidgetMenuItems({
      keys: ['merge'],
      t: (id) => id,
      onEdit: () => undefined,
      onDelete: () => undefined,
      onExportCsv: () => undefined,
      onMerge,
    });
    expect(items[0]?.children).toBeUndefined();
    expect(items[0]?.label).toBe('dashboard.mergeWithChart');
    items[0]?.onClick?.();
    expect(onMerge).toHaveBeenCalledTimes(1);
  });

  it('includes the partner unit only when it differs from the initiator', () => {
    const layout = [
      line('a', { name: '新建', valueConfig: { unit: '单' } }),
      line('b', { name: '闭环', valueConfig: { chartType: 'bar', unit: '次' } }),
      line('c', { name: '同样', valueConfig: { unit: '单' } }),
    ];
    expect(listMergeCandidates(layout, 'a')).toEqual([
      { id: 'b', title: '闭环', chartType: 'bar', unit: '次' },
      { id: 'c', title: '同样', chartType: 'line' },
    ]);
  });
});

describe('commitMerge', () => {
  it('keeps the initiator cell and does not move a sibling', () => {
    const undo = vi.fn();
    const layout = [
      line('a', { x: 20, y: 0, w: 6, h: 4, name: '延迟' }),
      line('b', { x: 0, y: 0, w: 10, h: 5, name: '流量' }),
      line('c', { x: 14, y: 0, w: 8, h: 3, name: '旁边' }),
    ];
    const assessment = assessMerge({
      layout,
      initiatorId: 'a',
      partnerId: 'b',
      payloads: {
        initiator: { rows: rows(['d1']) },
        partner: { rows: rows(['d1']) },
      },
    });
    expect(assessment.kind).toBe('ready');
    if (assessment.kind !== 'ready') return;
    const next = commitRecordedMerge(layout, assessment.committed, undo);
    expect(undo).toHaveBeenCalledTimes(1);
    const card = next.find((item) => item.i === 'a');
    const sibling = next.find((item) => item.i === 'c');
    expect(next.some((item) => item.i === 'b')).toBe(false);
    expect(card).toMatchObject({ x: 20, y: 0, w: 6, h: 4, name: '延迟', description: '' });
    expect(card && 'valueConfig' in card && card.valueConfig?.chartType).toBe('composedLineBar');
    expect(sibling).toMatchObject({ x: 14, y: 0, w: 8, h: 3 });
  });
});

describe('splitComposedChart', () => {
  it('keeps a source field edit and restores the other title from merge time', () => {
    const layout = [
      line('a', {
        name: '延迟',
        description: '现在的说明',
        valueConfig: {
          valueField: 'cpu',
          interaction: { kind: 'data', name: '发起', url: 'https://example.com/a', openMode: 'sameTab' },
        },
      }),
      line('b', {
        name: '流量',
        description: '合并时的说明',
        x: 8,
        valueConfig: { valueField: 'n', interaction: { kind: 'title', name: '看', url: 'https://example.com/b', openMode: 'sameTab' } },
      }),
    ];
    const assessment = assessMerge({
      layout,
      initiatorId: 'a',
      partnerId: 'b',
      payloads: {
        initiator: { rows: rows(['d1'], 'cpu') },
        partner: { rows: rows(['d1']) },
      },
    });
    expect(assessment.kind).toBe('ready');
    if (assessment.kind !== 'ready') return;
    const merged = commitMerge(layout, assessment.committed);
    const card = merged.find((item) => item.i === 'a');
    if (!card || !('valueConfig' in card) || !card.valueConfig?.sources) return;
    expect(card).toMatchObject({ name: '延迟', description: '' });
    expect(card.valueConfig).not.toHaveProperty('interaction');
    expect(card.valueConfig.sources[0].interaction?.url).toBe('https://example.com/a');
    expect(card.valueConfig.sources[0].mergeTitle).toBe('延迟');
    expect(card.valueConfig.sources[0].mergeDescription).toBe('现在的说明');
    expect(card.valueConfig.sources[1].interaction?.url).toBe('https://example.com/b');
    card.name = '新标题';
    card.description = '改过的说明';
    card.valueConfig.sources[1].valueField = 'edited';
    const split = splitComposedChart(merged, 'a', () => 'b2');
    const initiator = split.find((item) => item.i === 'a');
    const partner = split.find((item) => item.i === 'b2');
    expect(initiator).toMatchObject({ name: '延迟', description: '现在的说明' });
    expect(partner).toMatchObject({ name: '流量', description: '合并时的说明' });
    expect(partner && 'valueConfig' in partner && partner.valueConfig?.valueField).toBe('edited');
    expect(partner && 'valueConfig' in partner && partner.valueConfig?.interaction?.url).toBe('https://example.com/b');
    expect(initiator && 'valueConfig' in initiator && initiator.valueConfig?.interaction?.url).toBe('https://example.com/a');
    expect(initiator && 'valueConfig' in initiator && initiator.valueConfig?.chartType).toBe('line');
    expect(partner && 'valueConfig' in partner && partner.valueConfig).not.toHaveProperty('sources');
  });
});
