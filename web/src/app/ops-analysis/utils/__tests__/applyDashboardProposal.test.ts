import assert from 'node:assert/strict';
import test from 'node:test';

import type { DashboardLayoutItem, UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import { applyDashboardProposal, proposalTargetsDashboard } from '../applyDashboardProposal';
import { buildDashboardSections } from '../dashboardGroups';
import { buildDashboardGridStackLayout } from '../dashboardGridStack';

const allocateId = (preferred: string | undefined, used: Set<string>) => {
  if (preferred && !used.has(preferred)) return preferred;
  let index = 1;
  while (used.has(`new-${index}`)) index += 1;
  return `new-${index}`;
};

const layout = (): DashboardLayoutItem[] => [
  {
    i: 'group-1',
    itemType: 'group',
    x: 0,
    y: 0,
    w: 12,
    h: 4,
    name: '分组',
  },
  {
    i: 'card-1',
    x: 0,
    y: 0,
    w: 3,
    h: 2,
    groupId: 'group-1',
    name: '资产总数',
    valueConfig: {
      chartType: 'single',
      dataSource: 23,
      selectedFields: ['value'],
      decimalPlaces: 0,
      thresholdColors: [{ value: '10', color: 'red' }],
      dataSourceParams: [{ name: 'organization_id', alias_name: '组织', value: 'org-001' }],
      filterBindings: { filter_organization: true },
    },
  },
  {
    i: 'topo-1',
    x: 0,
    y: 6,
    w: 12,
    h: 8,
    name: '网络拓扑',
    valueConfig: { chartType: 'networkStatusTopology', sceneWidgetType: 'networkStatusTopology' },
  },
];

const filters = (): UnifiedFilterDefinition[] => [
  {
    id: 'filter_organization',
    key: 'organization_id',
    name: '组织',
    type: 'string',
    defaultValue: 'org-001',
    order: 0,
    enabled: true,
    inputConfig: {
      control: 'select',
      optionsSource: { type: 'dynamic', sourceId: 35, valueField: 'id', labelField: 'name' },
    },
  },
];

test('keeps stored config when the contract matches and overlays written format fields', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      dashboardId: 'current',
      layout: [{
        i: 'card-1',
        x: 1,
        name: '资产总量',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          decimalPlaces: 2,
          dataSourceParams: [{ name: 'organization_id', alias_name: '组织', value: 'org-001' }],
          filterBindings: { filter_organization: true },
        },
      }],
      filters: filters(),
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-1');
  assert.ok(card && 'valueConfig' in card);
  if (!card || !('valueConfig' in card)) return;
  assert.equal(card.name, '资产总量');
  assert.equal(card.x, 1);
  assert.equal(card.y, 0);
  assert.equal(card.groupId, 'group-1');
  assert.equal(card.valueConfig?.decimalPlaces, 2);
  assert.deepEqual(card.valueConfig?.thresholdColors, [{ value: '10', color: 'red' }]);
  assert.ok(result.layout.some((item) => item.i === 'group-1'));
  assert.ok(result.layout.some((item) => item.i === 'topo-1'));
  assert.equal(result.filterValues.filter_organization, 'org-live');
});

test('turns an existing overlay right axis off when the proposal writes false', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'trend-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '趋势',
      valueConfig: {
        chartType: 'line',
        dataSource: 1,
        dimensionField: 'day',
        valueField: 'requests',
        overlayFields: ['errors'],
        overlayRightAxis: true,
        overlayUnit: '次',
        overlayDecimalPlaces: 1,
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayRightAxis: false,
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal('overlayRightAxis' in card.valueConfig, false);
  assert.equal('overlayUnit' in card.valueConfig, false);
  assert.equal('overlayDecimalPlaces' in card.valueConfig, false);
});

test('keeps omitted config when only a field role changes on the same chart and source', () => {
  const stored = {
    i: 'trend-1',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '趋势',
    description: '旧说明',
    valueConfig: {
      chartType: 'line' as const,
      dataSource: 1,
      dimensionField: 'day',
      valueField: 'requests',
      descriptionField: 'note',
      overlayFields: ['errors'],
      overlayRightAxis: true as const,
      overlayUnit: '次',
      interaction: { type: 'url', url: 'https://example.com/trend' },
      decimalPlaces: 1,
    },
  };
  const changedField = applyDashboardProposal({
    layout: [stored],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'errors',
        },
      }],
    },
  });
  assert.equal(changedField.ok, true);
  if (!changedField.ok) return;
  const card = changedField.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.equal(card.valueConfig.valueField, 'errors');
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal(card.valueConfig.overlayRightAxis, true);
  assert.equal(card.valueConfig.overlayUnit, '次');
  assert.equal(card.valueConfig.decimalPlaces, 1);
  assert.equal(card.valueConfig.descriptionField, 'note');
  assert.deepEqual(card.valueConfig.interaction, { type: 'url', url: 'https://example.com/trend' });

  const changedSource = applyDashboardProposal({
    layout: [stored],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: { chartType: 'bar', dataSource: 2, dimensionField: 'day', valueField: 'requests' },
      }],
    },
  });
  assert.equal(changedSource.ok, true);
  if (!changedSource.ok) return;
  const replaced = changedSource.layout.find((item) => item.i === 'trend-1');
  assert.equal(replaced && 'valueConfig' in replaced && replaced.valueConfig?.chartType, 'bar');
  assert.equal(replaced && 'valueConfig' in replaced && replaced.valueConfig?.dataSource, 2);
  assert.equal(replaced && 'valueConfig' in replaced && 'overlayFields' in replaced.valueConfig, false);
  assert.equal(replaced && 'valueConfig' in replaced && replaced.valueConfig?.interaction, undefined);

  const omittedType = applyDashboardProposal({
    layout: [stored],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: { dataSource: 1, valueField: 'desk' },
      }],
    },
  });
  assert.equal(omittedType.ok, true);
  if (!omittedType.ok) return;
  const keptType = omittedType.layout.find((item) => item.i === 'trend-1');
  assert.equal(keptType && 'valueConfig' in keptType && keptType.valueConfig?.chartType, 'line');
  assert.equal(keptType && 'valueConfig' in keptType && keptType.valueConfig?.valueField, 'desk');
  assert.deepEqual(
    keptType && 'valueConfig' in keptType ? keptType.valueConfig?.overlayFields : undefined,
    ['errors'],
  );
});

test('writes the valid cards and skips a new radar or card that is missing required fields', () => {
  const radar = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'radar-new',
          name: '新雷达',
          valueConfig: { chartType: 'radar', dataSource: 12, radar: { max: 80 } },
        },
        { i: 'bare-line', name: '空折线', valueConfig: { chartType: 'line', dataSource: 1 } },
      ],
    },
  });
  assert.equal(radar.ok, true);
  if (!radar.ok) return;
  assert.equal(radar.layout.some((item) => item.i === 'radar-new'), false);
  assert.equal(radar.layout.some((item) => item.i === 'bare-line'), true);
  assert.equal(radar.layout.some((item) => item.i === 'card-1'), true);
  assert.equal(radar.skips?.[0]?.i, 'radar-new');
  assert.equal(radar.skips?.[0]?.name, '新雷达');
  assert.equal(radar.skips?.[0]?.reason, 'radar-required');
  assert.equal(radar.skips?.[0]?.kept, false);

  const card = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'cards-new',
        name: '新卡片',
        valueConfig: { chartType: 'cardList', dataSource: 12 },
      }],
    },
  });
  assert.equal(card.ok, true);
  if (!card.ok) return;
  assert.equal(card.layout.some((item) => item.i === 'cards-new'), false);
  assert.equal(card.skips?.[0]?.reason, 'card-title-required');

  const leading = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'cards-leading',
        valueConfig: {
          chartType: 'cardList',
          dataSource: 12,
          cardList: { titleField: 'name', leading: { type: 'field' } },
        },
      }],
    },
  });
  assert.equal(leading.ok, true);
  if (!leading.ok) return;
  assert.equal(leading.layout.some((item) => item.i === 'cards-leading'), false);
  assert.equal(leading.skips?.[0]?.reason, 'card-leading-required');

  const converted = applyDashboardProposal({
    layout: [{
      i: 'trend-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '趋势',
      valueConfig: { chartType: 'line', dataSource: 1, dimensionField: 'day', valueField: 'requests' },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: { chartType: 'radar', dataSource: 1 },
      }],
    },
  });
  assert.equal(converted.ok, true);
  if (!converted.ok) return;
  const trend = converted.layout.find((item) => item.i === 'trend-1');
  assert.equal(trend && 'valueConfig' in trend && trend.valueConfig?.chartType, 'line');
  assert.equal(trend && 'valueConfig' in trend && trend.valueConfig?.valueField, 'requests');
  assert.equal(converted.skips?.[0]?.i, 'trend-1');
  assert.equal(converted.skips?.[0]?.name, '趋势');
  assert.equal(converted.skips?.[0]?.reason, 'radar-required');
  assert.equal(converted.skips?.[0]?.kept, true);

  const line = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'bare-line', valueConfig: { chartType: 'line', dataSource: 1 } }],
    },
  });
  assert.equal(line.ok, true);

  const existing = applyDashboardProposal({
    layout: [{
      i: 'radar-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '雷达',
      valueConfig: {
        chartType: 'radar',
        dataSource: 12,
        radar: { indicators: [{ key: 'cpu', label: 'CPU' }], max: 100 },
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'radar-1',
        name: '容量雷达',
        valueConfig: { chartType: 'radar', dataSource: 12, radar: { max: 80 } },
      }],
    },
  });
  assert.equal(existing.ok, true);
  if (!existing.ok) return;
  const kept = existing.layout.find((item) => item.i === 'radar-1');
  assert.equal(kept && 'name' in kept && kept.name, '容量雷达');
  assert.deepEqual(
    kept && 'valueConfig' in kept ? kept.valueConfig?.radar?.indicators : undefined,
    [{ key: 'cpu', label: 'CPU' }],
  );
  assert.equal(kept && 'valueConfig' in kept && kept.valueConfig?.radar?.max, 80);
  assert.equal(existing.skips, undefined);

  const emptied = applyDashboardProposal({
    layout: [{
      i: 'radar-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '雷达',
      valueConfig: {
        chartType: 'radar',
        dataSource: 12,
        radar: { indicators: [{ key: 'cpu', label: 'CPU' }], max: 100 },
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'radar-1',
        name: '改名',
        valueConfig: { chartType: 'radar', dataSource: 12, radar: { indicators: [] } },
      }],
    },
  });
  assert.equal(emptied.ok, true);
  if (!emptied.ok) return;
  const unchanged = emptied.layout.find((item) => item.i === 'radar-1');
  assert.equal(unchanged && 'name' in unchanged && unchanged.name, '雷达');
  assert.deepEqual(
    unchanged && 'valueConfig' in unchanged ? unchanged.valueConfig?.radar?.indicators : undefined,
    [{ key: 'cpu', label: 'CPU' }],
  );
  assert.equal(emptied.skips?.[0]?.reason, 'radar-required');
  assert.equal(emptied.skips?.[0]?.kept, true);

  const replaced = applyDashboardProposal({
    layout: [{
      i: 'old-line',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '旧趋势',
      valueConfig: { chartType: 'line', dataSource: 1, dimensionField: 'day', valueField: 'requests' },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'old-line', removed: true },
        {
          i: 'radar-new',
          name: '新雷达',
          valueConfig: { chartType: 'radar', dataSource: 12, radar: { max: 80 } },
        },
      ],
    },
  });
  assert.equal(replaced.ok, true);
  if (!replaced.ok) return;
  assert.equal(replaced.layout.some((item) => item.i === 'old-line'), false);
  assert.equal(replaced.layout.some((item) => item.i === 'radar-new'), false);
  assert.equal(replaced.skips?.[0]?.reason, 'radar-required');
  assert.deepEqual(replaced.skips?.[0]?.removed, [{ i: 'old-line', name: '旧趋势' }]);
});

test('merges a non-empty filter list by id and deletes only removed', () => {
  const current = [
    ...filters(),
    {
      id: 'filter_region',
      key: 'region',
      name: '区域',
      type: 'string' as const,
      defaultValue: 'east',
      order: 1,
      enabled: true,
    },
  ];
  const merged = applyDashboardProposal({
    layout: layout(),
    filters: current,
    filterValues: { filter_organization: 'org-live', filter_region: 'east' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: { chartType: 'single', dataSource: 23, selectedFields: ['value'] },
      }],
      filters: [{ ...filters()[0], name: '组织机构' }],
    },
  });
  assert.equal(merged.ok, true);
  if (!merged.ok) return;
  assert.equal(merged.filters.find((item) => item.id === 'filter_organization')?.name, '组织机构');
  assert.equal(merged.filters.find((item) => item.id === 'filter_region')?.name, '区域');
  assert.equal(merged.filterValues.filter_region, 'east');

  const deleted = applyDashboardProposal({
    layout: layout(),
    filters: current,
    filterValues: { filter_organization: 'org-live', filter_region: 'east' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: { chartType: 'single', dataSource: 23, selectedFields: ['value'] },
      }],
      filters: [{ id: 'filter_region', removed: true }],
    },
  });
  assert.equal(deleted.ok, true);
  if (!deleted.ok) return;
  assert.equal(deleted.filters.some((item) => item.id === 'filter_region'), true);
  assert.equal(deleted.filters.some((item) => item.id === 'filter_organization'), true);
  assert.equal(deleted.skips?.some((item) => item.reason === 'filter-remove-ignored' && item.i === 'filter_region'), true);
});

test('adds a filter only when a canvas data source declares that parameter', () => {
  const dataSources = [{
    id: 23,
    name: '资产',
    params: [{ name: 'region', type: 'string', filterType: 'filter', alias_name: '区域' }],
  }];
  const proposalLayout = [{
    i: 'card-1',
    valueConfig: { chartType: 'single' as const, dataSource: 23, selectedFields: ['value'] },
  }];
  const added = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: {},
    allocateId,
    dataSources,
    proposal: {
      schemaVersion: '1.0',
      layout: proposalLayout,
      filters: [{ key: 'region', name: '区域', type: 'string', enabled: true }],
    },
  });
  assert.equal(added.ok, true);
  if (!added.ok) return;
  assert.equal(added.filters.some((item) => item.key === 'region' && item.id === 'region__string'), true);
  assert.equal(added.filters.some((item) => item.id === 'filter_organization'), true);

  const invented = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    dataSources,
    proposal: {
      schemaVersion: '1.0',
      layout: proposalLayout,
      filters: [{ key: 'not_a_param', name: '虚构', type: 'string' }],
    },
  });
  assert.equal(invented.ok, true);
  if (!invented.ok) return;
  assert.equal(invented.filters.some((item) => item.key === 'not_a_param'), false);
  assert.equal(invented.filters.some((item) => item.id === 'filter_organization'), true);
  assert.equal(invented.filterValues.filter_organization, 'org-live');
  assert.equal(invented.skips?.[0]?.reason, 'filter-unmatched');
  assert.equal(invented.skips?.[0]?.name, '虚构');
});

test('keeps an ordinary card the proposal does not mention and deletes only removed', () => {
  const result = applyDashboardProposal({
    layout: [
      ...layout(),
      {
        i: 'trend-2',
        x: 8,
        y: 0,
        w: 8,
        h: 6,
        name: '另一张',
        valueConfig: {
          chartType: 'line',
          dataSource: 9,
          dimensionField: 'day',
          valueField: 'requests',
          interaction: { type: 'url', url: 'https://example.com/keep' },
        },
      },
    ],
    filters: filters(),
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        name: '资产总量',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const kept = result.layout.find((item) => item.i === 'trend-2');
  assert.equal(kept && 'name' in kept && kept.name, '另一张');
  assert.equal(kept && 'valueConfig' in kept && kept.valueConfig?.valueField, 'requests');

  const removed = applyDashboardProposal({
    layout: [
      {
        i: 'trend-2',
        x: 8,
        y: 0,
        w: 8,
        h: 6,
        name: '另一张',
        valueConfig: { chartType: 'line', dataSource: 9, dimensionField: 'day', valueField: 'requests' },
      },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'trend-2', removed: true }],
    },
  });
  assert.equal(removed.ok, true);
  if (!removed.ok) return;
  assert.equal(removed.layout.some((item) => item.i === 'trend-2'), false);
});

test('replaces the widget config when the chart contract changes and drops omitted datasource widgets', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: { chartType: 'pie', dataSource: 24, dimensionField: 'type', valueField: 'count' },
      }],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-1');
  assert.equal(card && 'valueConfig' in card && card.valueConfig?.chartType, 'pie');
  assert.equal(card && 'valueConfig' in card && card.valueConfig?.decimalPlaces, undefined);
  assert.equal(result.filters.length, 1);
  assert.equal(result.filters[0].id, 'filter_organization');
  assert.equal(result.filterValues.filter_organization, 'org-live');
  assert.ok(result.layout.some((item) => item.i === 'topo-1'));
});

test('adds a root widget and switches the current filter value when the default changes', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'card-1',
          valueConfig: {
            chartType: 'single',
            dataSource: 23,
            selectedFields: ['value'],
            filterBindings: { filter_organization: true },
            dataSourceParams: [{ name: 'organization_id', alias_name: '组织', value: 'org-001' }],
          },
        },
        {
          i: 'pie-1',
          x: 3,
          y: 0,
          w: 4,
          h: 4,
          name: '类型分布',
          valueConfig: { chartType: 'pie', dataSource: 24 },
        },
      ],
      filters: [{ ...filters()[0], defaultValue: 'org-002' }],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const pie = result.layout.find((item) => item.i === 'pie-1');
  assert.equal(pie && 'groupId' in pie && pie.groupId, null);
  assert.equal(result.filterValues.filter_organization, 'org-live');

  const stillOnDefault = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-001' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: { chartType: 'single', dataSource: 23, selectedFields: ['value'] },
      }],
      filters: [{ ...filters()[0], defaultValue: 'org-002' }],
    },
  });
  assert.equal(stillOnDefault.ok, true);
  if (!stillOnDefault.ok) return;
  assert.equal(stillOnDefault.filterValues.filter_organization, 'org-002');

  const cleared = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: { chartType: 'single', dataSource: 23, selectedFields: ['value'] },
      }],
      filterValues: { filter_organization: null },
    },
  });
  assert.equal(cleared.ok, true);
  if (!cleared.ok) return;
  assert.equal(cleared.filters[0].id, 'filter_organization');
  assert.equal(cleared.filters[0].defaultValue, 'org-001');
  assert.equal(cleared.filterValues.filter_organization, null);
});

test('rejects a proposal whose schema version is not 1.0', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: { schemaVersion: '2.0', layout: [], filters: [] },
  });
  assert.deepEqual(result, { ok: false, reason: 'schema' });
});

test('matches widgets written with id and keeps filters the proposal does not mention', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        id: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
          filterBindings: { filter_organization: true },
        },
      }],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.filter((item) => item.i === 'card-1').length, 1);
  assert.equal(result.filters.length, 1);
  assert.equal(result.filters[0].id, 'filter_organization');
  assert.equal(result.filterValues.filter_organization, 'org-live');
  assert.ok(result.layout.some((item) => item.i === 'topo-1'));
});

test('packs a fresh proposal into three widgets per row', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'a', valueConfig: { chartType: 'line', dataSource: 1 } },
        { i: 'b', valueConfig: { chartType: 'line', dataSource: 2 } },
        { i: 'c', valueConfig: { chartType: 'line', dataSource: 3 } },
        { i: 'd', valueConfig: { chartType: 'pie', dataSource: 4 } },
      ],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(
    result.layout.map((item) => [item.i, item.x, item.y, item.w, item.h]),
    [
      ['a', 0, 0, 8, 6],
      ['b', 8, 0, 8, 6],
      ['c', 16, 0, 8, 6],
      ['d', 0, 6, 8, 6],
    ],
  );
});

test('applies page settings only when the proposal names them', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'a', valueConfig: { chartType: 'single', dataSource: 1, selectedFields: ['pct'], unitId: 'percent', decimalPlaces: 2 } }],
      filters: [],
      otherConfig: { displayMode: 'compact' },
      refreshInterval: 60000,
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(result.otherConfig, { displayMode: 'compact' });
  assert.equal(result.refreshInterval, 60000);
  assert.equal(result.layout[0].valueConfig?.unitId, 'percent');

  const untouched = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'a', valueConfig: { chartType: 'single', dataSource: 1 } }],
      filters: [],
      otherConfig: {},
      refreshInterval: 15,
    },
  });
  assert.equal(untouched.ok, true);
  if (!untouched.ok) return;
  assert.equal(untouched.otherConfig, undefined);
  assert.equal(untouched.refreshInterval, undefined);
});

const dynamicFilter = (
  id: string,
  key: string,
  queryParams: Record<string, unknown>,
): UnifiedFilterDefinition => ({
  id,
  key,
  name: key,
  type: 'string',
  defaultValue: null,
  order: 0,
  enabled: true,
  inputConfig: {
    control: 'select',
    optionsSource: {
      type: 'dynamic',
      sourceId: 9,
      valueField: 'id',
      labelField: 'name',
      queryParams,
    },
  },
});

const dynamicQuery = (filter: UnifiedFilterDefinition | undefined) => {
  const config = filter?.inputConfig;
  if (!config || config.control !== 'select' || config.optionsSource.type !== 'dynamic') return undefined;
  return config.optionsSource.queryParams;
};

test('drops concatenated query params and warns instead of storing them', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'card-9',
      x: 0,
      y: 0,
      w: 4,
      h: 4,
      name: '设备',
      valueConfig: {
        chartType: 'single',
        dataSource: 9,
        dataSourceParams: [{
          name: 'device_id',
          alias_name: '设备',
          type: 'string',
          filterType: 'filter',
          value: null,
          inputConfig: {
            control: 'select',
            optionsSource: {
              type: 'dynamic',
              sourceId: 9,
              valueField: 'id',
              labelField: 'name',
            },
          },
        }],
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            name: 'device_id',
            alias_name: '设备',
            type: 'string',
            filterType: 'filter',
            value: null,
            inputConfig: {
              control: 'select',
              optionsSource: {
                type: 'dynamic',
                sourceId: 9,
                valueField: 'id',
                labelField: 'name',
                queryParams: { room_id: 'pre-$site$' },
              },
            },
          }],
        },
      }],
      filters: [dynamicFilter('device_id__string', 'device_id', { room_id: 'pre-$site$' })],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(dynamicQuery(result.filters[0]), undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.i === 'device_id__string'));
  const card = result.layout.find((item) => item.i === 'card-9');
  const param = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.[0]
    : undefined;
  const paramConfig = param?.inputConfig;
  assert.equal(
    paramConfig && paramConfig.control === 'select' && paramConfig.optionsSource.type === 'dynamic'
      ? paramConfig.optionsSource.queryParams
      : 'kept',
    undefined,
  );
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.i === 'card-9' && skip.name === 'device_id'));
  assert.equal(result.warnings?.some((warning) => warning.startsWith('filter:') || warning.startsWith('param:') || warning.startsWith('graph:')) ?? false, false);
});

test('drops a query-param cycle with the same validator and warns', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [],
      filters: [
        dynamicFilter('device_id__string', 'device_id', { rack_id: { ref: 'rack_id' } }),
        dynamicFilter('rack_id__string', 'rack_id', { device_id: { ref: 'device_id' } }),
      ],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(dynamicQuery(result.filters[0]), undefined);
  assert.equal(dynamicQuery(result.filters[1]), undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-cycle'));
  assert.equal(result.warnings, undefined);
});

test('drops a query-param chain longer than four nodes and warns', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [],
      filters: [
        dynamicFilter('room_id__string', 'room_id', {}),
        dynamicFilter('device_id__string', 'device_id', { room_id: { ref: 'room_id' } }),
        dynamicFilter('rack_id__string', 'rack_id', { device_id: { ref: 'device_id' } }),
        dynamicFilter('port_id__string', 'port_id', { rack_id: { ref: 'rack_id' } }),
        dynamicFilter('iface_id__string', 'iface_id', { port_id: { ref: 'port_id' } }),
      ],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-depth' && skip.i === 'iface_id__string'));
  assert.equal(result.warnings, undefined);
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'device_id')), {
    room_id: { ref: 'room_id' },
  });
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'rack_id')), {
    device_id: { ref: 'device_id' },
  });
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'port_id')), {
    rack_id: { ref: 'rack_id' },
  });
  assert.equal(dynamicQuery(result.filters.find((item) => item.key === 'iface_id')), undefined);
});

test('keeps legal filter prefixes and reports every graph problem', () => {
  const flag = dynamicFilter('flag__boolean', 'flag', {});
  flag.type = 'boolean' as UnifiedFilterDefinition['type'];
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [],
      filters: [
        dynamicFilter('room_id__string', 'room_id', {}),
        dynamicFilter('device_id__string', 'device_id', { room_id: { ref: 'room_id' } }),
        dynamicFilter('rack_id__string', 'rack_id', { device_id: { ref: 'device_id' } }),
        dynamicFilter('port_id__string', 'port_id', { rack_id: { ref: 'rack_id' } }),
        dynamicFilter('iface_id__string', 'iface_id', {
          port_id: { ref: 'port_id' },
          note: 'stay',
          room_id: { ref: 'room_id' },
        }),
        dynamicFilter('left__string', 'left', { peer: { ref: 'right' } }),
        dynamicFilter('right__string', 'right', { peer: { ref: 'left' }, fixed: 1 }),
        dynamicFilter('typed__string', 'typed', { flag: { ref: 'flag' }, kept: 'yes' }),
        flag,
      ],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'rack_id')), {
    device_id: { ref: 'device_id' },
  });
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'port_id')), {
    rack_id: { ref: 'rack_id' },
  });
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'iface_id')), {
    note: 'stay',
    room_id: { ref: 'room_id' },
  });
  assert.equal(dynamicQuery(result.filters.find((item) => item.key === 'left')), undefined);
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'right')), { fixed: 1 });
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.key === 'typed')), { kept: 'yes' });
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-depth'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-cycle'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-type'));
  assert.equal(result.warnings, undefined);
});

const selectParam = (
  name: string,
  queryParams: Record<string, unknown> | undefined,
  componentSwitch?: boolean,
) => ({
  name,
  alias_name: name,
  type: 'string',
  filterType: 'params' as const,
  value: null,
  inputConfig: {
    control: 'select' as const,
    ...(componentSwitch ? { componentSwitch: true } : {}),
    optionsSource: {
      type: 'dynamic' as const,
      sourceId: 9,
      valueField: 'id',
      labelField: 'name',
      ...(queryParams ? { queryParams } : {}),
    },
  },
});

const proposalWidget = (id: string, params: ReturnType<typeof selectParam>[]) => ({
  i: id,
  valueConfig: {
    chartType: 'line',
    dataSource: 9,
    dataSourceParams: params,
  },
});

const widgetParamQuery = (
  layoutItems: DashboardLayoutItem[],
  widgetId: string,
  name: string,
) => {
  const card = layoutItems.find((item) => item.i === widgetId);
  if (!card || !('valueConfig' in card)) return 'missing-widget';
  const param = card.valueConfig?.dataSourceParams?.find((item) => item.name === name);
  const config = param?.inputConfig;
  if (!config || config.control !== 'select' || config.optionsSource.type !== 'dynamic') return undefined;
  return config.optionsSource.queryParams;
};

test('drops illegal component-param query graphs and keeps a four-node chain', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        proposalWidget('deep', [
          selectParam('room', undefined),
          selectParam('device', { room: { ref: 'room' } }),
          selectParam('rack', { device: { ref: 'device' } }),
          selectParam('port', { rack: { ref: 'rack' } }),
          selectParam('iface', { port: { ref: 'port' } }),
          selectParam('note', { label: 'kept' }),
        ]),
        proposalWidget('cycle', [
          selectParam('left', { peer: { ref: 'right' } }),
          selectParam('right', { peer: { ref: 'left' } }),
        ]),
        proposalWidget('ok', [
          selectParam('room', undefined),
          selectParam('device', { room: { ref: 'room' } }),
          selectParam('rack', { device: { ref: 'device' } }),
        ]),
        proposalWidget('foreign', [
          selectParam('device', { secret: { ref: 'secret' } }),
        ]),
      ],
      filters: [dynamicFilter('flag__boolean', 'flag', {})],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(widgetParamQuery(result.layout, 'deep', 'port'), { rack: { ref: 'rack' } });
  assert.equal(widgetParamQuery(result.layout, 'deep', 'iface'), undefined);
  assert.deepEqual(widgetParamQuery(result.layout, 'deep', 'device'), { room: { ref: 'room' } });
  assert.deepEqual(widgetParamQuery(result.layout, 'deep', 'rack'), { device: { ref: 'device' } });
  assert.equal(widgetParamQuery(result.layout, 'deep', 'note')?.label, 'kept');
  assert.equal(widgetParamQuery(result.layout, 'cycle', 'left'), undefined);
  assert.equal(widgetParamQuery(result.layout, 'cycle', 'right'), undefined);
  assert.deepEqual(widgetParamQuery(result.layout, 'ok', 'rack'), { device: { ref: 'device' } });
  assert.equal(widgetParamQuery(result.layout, 'foreign', 'device'), undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-depth' && skip.name === 'iface'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-cycle' && skip.name === 'left'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-missing' && skip.name === 'device'));
  assert.equal(result.warnings, undefined);
});

test('keeps a component prefix and reports every problem on the same widget', () => {
  const flag = dynamicFilter('flag__boolean', 'flag', {});
  flag.type = 'boolean' as UnifiedFilterDefinition['type'];
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        proposalWidget('mixed', [
          selectParam('room', undefined),
          selectParam('device', { room: { ref: 'room' } }),
          selectParam('rack', { device: { ref: 'device' } }),
          selectParam('port', { rack: { ref: 'rack' } }),
          selectParam('iface', { port: { ref: 'port' }, note: 'stay', room: { ref: 'room' } }),
          selectParam('left', { peer: { ref: 'right' } }),
          selectParam('right', { peer: { ref: 'left' }, fixed: 1 }),
          selectParam('typed', { flag: { ref: 'flag' }, kept: 'yes' }),
        ]),
      ],
      filters: [flag],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'device'), { room: { ref: 'room' } });
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'rack'), { device: { ref: 'device' } });
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'port'), { rack: { ref: 'rack' } });
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'iface'), {
    note: 'stay',
    room: { ref: 'room' },
  });
  assert.equal(widgetParamQuery(result.layout, 'mixed', 'left'), undefined);
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'right'), { fixed: 1 });
  assert.deepEqual(widgetParamQuery(result.layout, 'mixed', 'typed'), { kept: 'yes' });
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-depth' && skip.name === 'iface'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-cycle' && skip.name === 'left'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-cycle' && skip.name === 'right'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-type' && skip.name === 'typed'));
  assert.equal(result.warnings, undefined);
});

test('drops a component-param reference to an unbindable type and keeps component switch when the ref stays', () => {
  const flag = dynamicFilter('flag__boolean', 'flag', {});
  flag.type = 'boolean' as UnifiedFilterDefinition['type'];
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        proposalWidget('typed', [
          selectParam('device', { flag: { ref: 'flag' } }, true),
        ]),
        proposalWidget('switch', [
          selectParam('device', { room_id: { ref: 'room_id' } }, true),
        ]),
      ],
      filters: [
        flag,
        dynamicFilter('room_id__string', 'room_id', {}),
      ],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(widgetParamQuery(result.layout, 'typed', 'device'), undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-type' && skip.name === 'device'));
  assert.equal(result.warnings, undefined);
  assert.deepEqual(widgetParamQuery(result.layout, 'switch', 'device'), { room_id: { ref: 'room_id' } });
  const card = result.layout.find((item) => item.i === 'switch');
  const param = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.find((item) => item.name === 'device')
    : undefined;
  const config = param?.inputConfig;
  assert.equal(config && config.control === 'select' ? config.componentSwitch : 'missing-config', true);
});

test('keeps a component-param ref when its name matches a global filter key', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        proposalWidget('card', [
          selectParam('site_id', undefined),
          selectParam('device_id', { room_id: { ref: 'site_id' } }),
          selectParam('rack_id', { room_id: { ref: 'site_id__string' } }),
        ]),
      ],
      filters: [dynamicFilter('site_id__string', 'site_id', {})],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(widgetParamQuery(result.layout, 'card', 'device_id'), {
    room_id: { ref: 'site_id' },
  });
  assert.deepEqual(widgetParamQuery(result.layout, 'card', 'rack_id'), {
    room_id: { ref: 'site_id__string' },
  });
  assert.equal(result.warnings?.some((warning) => warning.includes('ambiguous')) ?? false, false);
});

const composedCard = (): DashboardLayoutItem => ({
  i: 'mix',
  x: 0,
  y: 8,
  w: 16,
  h: 6,
  name: '请求与错误',
  valueConfig: {
    chartType: 'composedLineBar',
    sources: [
      {
        chartType: 'line',
        dataSource: 1,
        dimensionField: 'day',
        valueField: 'requests',
        mergeTitle: '请求',
        x: 0,
        y: 8,
        w: 8,
        h: 6,
        groupId: null,
      },
      {
        chartType: 'bar',
        dataSource: 2,
        dimensionField: 'day',
        valueField: 'errors',
        mergeTitle: '错误',
        x: 8,
        y: 8,
        w: 8,
        h: 6,
        groupId: null,
      },
    ],
  },
});

test('keeps a composed chart the proposal does not mention', () => {
  const result = applyDashboardProposal({
    layout: [...layout(), composedCard()],
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
          filterBindings: { filter_organization: true },
        },
      }],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const mix = result.layout.find((item) => item.i === 'mix');
  assert.equal(mix && 'valueConfig' in mix && mix.valueConfig?.chartType, 'composedLineBar');
  assert.equal(mix && 'x' in mix && mix.x, 0);
  assert.equal(mix && 'w' in mix && mix.w, 16);
  assert.ok(result.layout.some((item) => item.i === 'topo-1'));
});

test('splits a composed chart when the same id becomes a line and another bar is added', () => {
  const result = applyDashboardProposal({
    layout: [composedCard()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'mix',
          valueConfig: {
            chartType: 'line',
            dataSource: 1,
            dimensionField: 'day',
            valueField: 'requests',
          },
        },
        {
          i: 'mix-bar',
          x: 8,
          y: 8,
          w: 8,
          h: 6,
          name: '错误',
          valueConfig: {
            chartType: 'bar',
            dataSource: 2,
            dimensionField: 'day',
            valueField: 'errors',
          },
        },
      ],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const line = result.layout.find((item) => item.i === 'mix');
  const bar = result.layout.find((item) => item.i === 'mix-bar');
  assert.equal(line && 'valueConfig' in line && line.valueConfig?.chartType, 'line');
  assert.equal(line && 'x' in line && line.x, 0);
  assert.equal(line && 'w' in line && line.w, 16);
  assert.equal(bar && 'valueConfig' in bar && bar.valueConfig?.chartType, 'bar');
  assert.equal(bar && 'x' in bar && bar.x, 8);
  assert.equal(result.layout.some((item) => (
    'valueConfig' in item && item.valueConfig?.chartType === 'composedLineBar'
  )), false);
});

test('drops a composed chart only when the proposal marks it removed', () => {
  const result = applyDashboardProposal({
    layout: [composedCard()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'mix', removed: true }],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.some((item) => item.i === 'mix'), false);
});

test('ungroups an omitted composed chart when its group is removed', () => {
  const card = composedCard();
  const result = applyDashboardProposal({
    layout: [
      { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '分组' },
      { ...card, groupId: 'group-1' },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [],
      groups: [{ i: 'group-1', removed: true }],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const mix = result.layout.find((item) => item.i === 'mix');
  assert.equal(mix && 'valueConfig' in mix && mix.valueConfig?.chartType, 'composedLineBar');
  assert.equal(mix && 'groupId' in mix ? mix.groupId : 'missing', null);
  assert.equal(result.layout.some((item) => item.i === 'group-1'), false);
});

test('keeps a composed source component switch when the proposal params omit it', () => {
  const stored = composedCard();
  if (!('valueConfig' in stored) || !Array.isArray(stored.valueConfig?.sources)) return;
  const sources = stored.valueConfig.sources.map((source) => (
    source && typeof source === 'object'
      ? {
        ...source,
        dataSourceParams: [{
          name: 'organization',
          value: 'org-001',
          inputConfig: { control: 'select', componentSwitch: { enabled: true } },
        }],
      }
      : source
  ));
  const result = applyDashboardProposal({
    layout: [{ ...stored, valueConfig: { ...stored.valueConfig, sources } }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'mix',
        valueConfig: {
          chartType: 'composedLineBar',
          sources: [
            {
              chartType: 'line',
              dataSource: 1,
              dimensionField: 'day',
              valueField: 'requests',
              dataSourceParams: [{ name: 'organization', value: 'org-002', inputConfig: { control: 'input' } }],
            },
            {
              chartType: 'bar',
              dataSource: 2,
              dimensionField: 'day',
              valueField: 'errors',
            },
          ],
        },
      }],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const mix = result.layout.find((item) => item.i === 'mix');
  const nextSources = mix && 'valueConfig' in mix && Array.isArray(mix.valueConfig?.sources)
    ? mix.valueConfig.sources
    : [];
  const first = nextSources[0] as { dataSourceParams?: Array<{ value?: string; inputConfig?: { componentSwitch?: { enabled?: boolean } } }> };
  const second = nextSources[1] as { dataSourceParams?: Array<{ inputConfig?: { componentSwitch?: { enabled?: boolean } } }> };
  assert.equal(first.dataSourceParams?.[0]?.value, 'org-002');
  assert.equal(first.dataSourceParams?.[0]?.inputConfig?.componentSwitch?.enabled, true);
  assert.equal(second.dataSourceParams?.[0]?.inputConfig?.componentSwitch?.enabled, true);
});

test('overlays interaction, style, calculation and bindings when the contract stays', () => {
  const stored = layout();
  const card = stored[1];
  if (!('valueConfig' in card) || !card.valueConfig) return;
  card.valueConfig = {
    ...card.valueConfig,
    interaction: { kind: 'title', name: '详情', url: 'https://old.example/a', openMode: 'sameTab' },
    singleStyle: { showIcon: true, iconKey: 'host', align: 'left' },
    scalarCalc: { method: 'avg', field: 'value' },
  };
  const result = applyDashboardProposal({
    layout: stored,
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          decimalPlaces: 1,
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
        },
      }],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const next = result.layout.find((item) => item.i === 'card-1');
  assert.equal(next && 'valueConfig' in next && next.valueConfig?.decimalPlaces, 1);
  assert.equal(next && 'valueConfig' in next && next.valueConfig?.interaction?.url, 'https://old.example/a');
  assert.equal(next && 'valueConfig' in next && next.valueConfig?.singleStyle?.iconKey, 'host');
  assert.equal(next && 'valueConfig' in next && next.valueConfig?.scalarCalc?.method, 'avg');
  assert.deepEqual(next && 'valueConfig' in next && next.valueConfig?.filterBindings, { filter_organization: true });
  assert.deepEqual(next && 'valueConfig' in next && next.valueConfig?.thresholdColors, [{ value: '10', color: 'red' }]);

  const replaced = applyDashboardProposal({
    layout: stored,
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          interaction: { kind: 'data', name: '下钻', url: 'https://new.example/b', openMode: 'newTab' },
          singleStyle: { showIcon: false, align: 'center' },
          scalarCalc: { method: 'latest', field: 'value', timeField: 'ts' },
          filterBindings: { filter_region: true },
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
        },
      }],
    },
  });
  assert.equal(replaced.ok, true);
  if (!replaced.ok) return;
  const written = replaced.layout.find((item) => item.i === 'card-1');
  assert.equal(written && 'valueConfig' in written && written.valueConfig?.interaction?.url, 'https://new.example/b');
  assert.equal(written && 'valueConfig' in written && written.valueConfig?.singleStyle?.align, 'center');
  assert.equal(written && 'valueConfig' in written && written.valueConfig?.scalarCalc?.method, 'latest');
  assert.deepEqual(written && 'valueConfig' in written && written.valueConfig?.filterBindings, { filter_region: true });
  assert.deepEqual(written && 'valueConfig' in written && written.valueConfig?.thresholdColors, [{ value: '10', color: 'red' }]);
});

test('keeps stored query params when a new options source omits them and clears only an empty object', () => {
  const storedParams = [{
    name: 'device_id',
    alias_name: '设备',
    type: 'string' as const,
    filterType: 'filter' as const,
    value: null,
    inputConfig: {
      control: 'select' as const,
      componentSwitch: true,
      optionsSource: {
        type: 'dynamic' as const,
        sourceId: 35,
        valueField: 'id',
        labelField: 'name',
        queryParams: { room_id: { ref: 'room_id' } },
      },
    },
  }];
  const layoutItem = {
    i: 'card-9',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '设备',
    valueConfig: {
      chartType: 'single' as const,
      dataSource: 9,
      selectedFields: ['value'],
      dataSourceParams: storedParams,
    },
  };
  const storedFilter: UnifiedFilterDefinition = {
    id: 'device_id__string',
    key: 'device_id',
    name: '设备',
    type: 'string',
    defaultValue: null,
    order: 0,
    enabled: true,
    inputConfig: storedParams[0].inputConfig,
  };
  const room = dynamicFilter('room_id__string', 'room_id', {});
  room.name = '机房';
  const kept = applyDashboardProposal({
    layout: [layoutItem],
    filters: [storedFilter, room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [{
            name: 'device_id',
            inputConfig: {
              control: 'select',
              multiple: true,
              optionsSource: {
                type: 'dynamic',
                sourceId: 36,
                valueField: 'id',
                labelField: 'title',
              },
            },
          }],
        },
      }],
      filters: [{
        id: 'device_id__string',
        key: 'device_id',
        name: '设备',
        inputConfig: {
          control: 'select',
          multiple: true,
          optionsSource: {
            type: 'dynamic',
            sourceId: 36,
            valueField: 'id',
            labelField: 'title',
          },
        },
      }],
    },
  });
  assert.equal(kept.ok, true);
  if (!kept.ok) return;
  const paramQuery = widgetParamQuery(kept.layout, 'card-9', 'device_id');
  assert.deepEqual(paramQuery, { room_id: { ref: 'room_id' } });
  const param = kept.layout.find((item) => item.i === 'card-9');
  const inputConfig = param && 'valueConfig' in param
    ? param.valueConfig?.dataSourceParams?.find((item) => item.name === 'device_id')?.inputConfig
    : undefined;
  assert.equal(inputConfig && inputConfig.control === 'select' ? inputConfig.multiple : undefined, true);
  assert.equal(inputConfig && inputConfig.control === 'select'
    && inputConfig.optionsSource.type === 'dynamic'
    ? inputConfig.optionsSource.sourceId
    : undefined, 36);
  assert.deepEqual(dynamicQuery(kept.filters.find((item) => item.id === 'device_id__string')), {
    room_id: { ref: 'room_id' },
  });

  const cleared = applyDashboardProposal({
    layout: [layoutItem],
    filters: [storedFilter, room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [{
            name: 'device_id',
            inputConfig: {
              control: 'select',
              optionsSource: {
                type: 'dynamic',
                sourceId: 36,
                valueField: 'id',
                labelField: 'title',
                queryParams: {},
              },
            },
          }],
        },
      }],
      filters: [{
        id: 'device_id__string',
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceId: 36,
            valueField: 'id',
            labelField: 'title',
            queryParams: {},
          },
        },
      }],
    },
  });
  assert.equal(cleared.ok, true);
  if (!cleared.ok) return;
  assert.equal(widgetParamQuery(cleared.layout, 'card-9', 'device_id'), undefined);
  assert.equal(dynamicQuery(cleared.filters.find((item) => item.id === 'device_id__string')), undefined);
});

test('keeps the stored upstream when one new query param is illegal and writes the legal ones', () => {
  const room = dynamicFilter('room_id__string', 'room_id', {});
  room.name = '机房';
  const storedFilter = dynamicFilter('device_id__string', 'device_id', { room_id: { ref: 'room_id' } });
  storedFilter.name = '设备';
  const layoutItem = {
    i: 'card-9',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '设备卡',
    valueConfig: {
      chartType: 'single' as const,
      dataSource: 9,
      selectedFields: ['value'],
      dataSourceParams: [selectParam('device_id', { room_id: { ref: 'room_id' } })],
    },
  };
  const result = applyDashboardProposal({
    layout: [layoutItem],
    filters: [room, storedFilter],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [selectParam('device_id', {
            room_id: 'pre-$site$',
            site_id: { ref: 'room_id' },
          })],
        },
      }],
      filters: [{
        id: 'device_id__string',
        key: 'device_id',
        name: '设备',
        inputConfig: {
          control: 'select',
          optionsSource: {
            type: 'dynamic',
            sourceId: 9,
            valueField: 'id',
            labelField: 'name',
            queryParams: {
              room_id: 'pre-$site$',
              site_id: { ref: 'room_id' },
            },
          },
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(dynamicQuery(result.filters.find((item) => item.id === 'device_id__string')), {
    room_id: { ref: 'room_id' },
    site_id: { ref: 'room_id' },
  });
  assert.deepEqual(widgetParamQuery(result.layout, 'card-9', 'device_id'), {
    room_id: { ref: 'room_id' },
    site_id: { ref: 'room_id' },
  });
  assert.equal(result.warnings, undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.name === '设备'));
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.i === 'card-9' && skip.name === 'device_id'));
});

test('keeps a stored condition-filter upstream when one new query param is illegal', () => {
  const fields = {
    kind: 'dynamic' as const,
    sourceId: 35,
    valueField: 'id',
    labelField: 'name',
    queryParams: { room_id: { ref: 'room_id' } },
  };
  const room = dynamicFilter('room_id__string', 'room_id', {});
  room.name = '机房';
  const param = {
    name: 'device_id',
    alias_name: '设备',
    type: 'string' as const,
    filterType: 'filter' as const,
    value: null,
    inputConfig: { control: 'conditionFilter' as const, fields },
  };
  const result = applyDashboardProposal({
    layout: [{
      i: 'card-9',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '设备',
      valueConfig: {
        chartType: 'single',
        dataSource: 9,
        selectedFields: ['value'],
        dataSourceParams: [param],
      },
    }],
    filters: [room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            ...param,
            inputConfig: {
              control: 'conditionFilter',
              fields: {
                ...fields,
                queryParams: { room_id: 'pre-$site$', site_id: { ref: 'room_id' } },
              },
            },
          }],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-9');
  const written = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.deepEqual(
    written?.control === 'conditionFilter' && written.fields.kind === 'dynamic'
      ? written.fields.queryParams
      : undefined,
    { room_id: { ref: 'room_id' }, site_id: { ref: 'room_id' } },
  );
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.i === 'card-9' && skip.name === 'device_id'));
});

test('keeps a stored composed-source upstream when one new query param is illegal', () => {
  const room = dynamicFilter('room_id__string', 'room_id', {});
  room.name = '机房';
  const storedParam = selectParam('device_id', { room_id: { ref: 'room_id' } });
  const writtenParam = selectParam('device_id', { room_id: 'pre-$site$', site_id: { ref: 'room_id' } });
  const source = {
    chartType: 'line' as const,
    dataSource: 1,
    dimensionField: 'day',
    valueField: 'requests',
    mergeTitle: '请求',
  };
  const result = applyDashboardProposal({
    layout: [{
      i: 'mix',
      x: 0,
      y: 0,
      w: 16,
      h: 6,
      name: '请求与错误',
      valueConfig: {
        chartType: 'composedLineBar',
        sources: [{ ...source, dataSourceParams: [storedParam] }, { ...source, chartType: 'bar', dataSource: 2, valueField: 'errors', mergeTitle: '错误' }],
      },
    }],
    filters: [room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'mix',
        valueConfig: {
          chartType: 'composedLineBar',
          sources: [
            { ...source, dataSourceParams: [writtenParam] },
            { ...source, chartType: 'bar', dataSource: 2, valueField: 'errors', mergeTitle: '错误' },
          ],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'mix');
  const writtenSource = card && 'valueConfig' in card && Array.isArray(card.valueConfig?.sources)
    ? card.valueConfig.sources[0] as { dataSourceParams?: { inputConfig?: { optionsSource?: { queryParams?: unknown } } }[] }
    : undefined;
  assert.deepEqual(
    writtenSource?.dataSourceParams?.[0]?.inputConfig?.optionsSource?.queryParams,
    { room_id: { ref: 'room_id' }, site_id: { ref: 'room_id' } },
  );
  assert.ok(result.skips?.some((skip) => skip.reason === 'query-concat' && skip.i === 'mix' && skip.name === 'device_id'));
});

test('keeps the stored options source when a prepared inputConfig omits it', () => {
  const storedConfig = {
    control: 'select' as const,
    multiple: false,
    componentSwitch: true,
    optionsSource: {
      type: 'dynamic' as const,
      sourceId: 35,
      valueField: 'id',
      labelField: 'name',
      queryParams: { room_id: { ref: 'room_id' } },
    },
  };
  const storedFilter: UnifiedFilterDefinition = {
    id: 'device_id__string',
    key: 'device_id',
    name: '设备',
    type: 'string',
    defaultValue: null,
    order: 0,
    enabled: true,
    inputConfig: storedConfig,
  };
  const room = dynamicFilter('room_id__string', 'room_id', {});
  room.name = '机房';
  const result = applyDashboardProposal({
    layout: [{
      i: 'card-9',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '设备',
      valueConfig: {
        chartType: 'single',
        dataSource: 9,
        selectedFields: ['value'],
        dataSourceParams: [{
          name: 'device_id',
          alias_name: '设备',
          type: 'string',
          filterType: 'filter',
          value: null,
          inputConfig: storedConfig,
        }],
      },
    }],
    filters: [storedFilter, room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            name: 'device_id',
            type: 'string',
            filterType: 'filter',
            inputConfig: { control: 'select', multiple: true },
          }],
        },
      }],
      filters: [{
        id: 'device_id__string',
        key: 'device_id',
        name: '设备',
        inputConfig: { control: 'select', multiple: true },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const written = result.filters.find((item) => item.id === 'device_id__string')?.inputConfig;
  assert.equal(written?.multiple, true);
  assert.equal(written?.optionsSource?.type === 'dynamic' ? written.optionsSource.sourceId : undefined, 35);
  assert.deepEqual(
    written?.optionsSource?.type === 'dynamic' ? written.optionsSource.queryParams : undefined,
    { room_id: { ref: 'room_id' } },
  );
  const card = result.layout.find((item) => item.i === 'card-9');
  const param = card && 'valueConfig' in card ? card.valueConfig?.dataSourceParams?.[0]?.inputConfig : undefined;
  assert.equal(param?.multiple, true);
  assert.equal(param?.componentSwitch, true);
  assert.equal(param?.optionsSource?.type === 'dynamic' ? param.optionsSource.sourceId : undefined, 35);
  assert.deepEqual(
    param?.optionsSource?.type === 'dynamic' ? param.optionsSource.queryParams : undefined,
    { room_id: { ref: 'room_id' } },
  );
});

test('keeps a saved component switch when the proposal inputConfig omits it', () => {
  const stored = layout();
  const card = stored[1];
  if (!('valueConfig' in card) || !card.valueConfig) return;
  card.valueConfig.dataSourceParams = [{
    name: 'organization_id',
    alias_name: '组织',
    value: 'org-001',
    inputConfig: {
      control: 'select',
      componentSwitch: true,
      optionsSource: { type: 'dynamic', sourceId: 35, valueField: 'id', labelField: 'name' },
    },
  }];
  const result = applyDashboardProposal({
    layout: stored,
    filters: filters(),
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          filterBindings: { filter_organization: true },
          dataSourceParams: [{
            name: 'organization_id',
            value: 'org-002',
            inputConfig: {
              control: 'select',
              optionsSource: { type: 'dynamic', sourceId: 36, valueField: 'id', labelField: 'title' },
            },
          }],
        },
      }],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const next = result.layout.find((item) => item.i === 'card-1');
  const param = next && 'valueConfig' in next
    ? next.valueConfig?.dataSourceParams?.find((item) => item.name === 'organization_id')
    : undefined;
  assert.equal(param?.value, 'org-002');
  assert.equal(param?.inputConfig && 'componentSwitch' in param.inputConfig
    ? param.inputConfig.componentSwitch
    : undefined, true);
  assert.equal(param?.inputConfig && param.inputConfig.control === 'select'
    && param.inputConfig.optionsSource.type === 'dynamic'
    ? param.inputConfig.optionsSource.sourceId
    : undefined, 36);
});

test('updates radar indicators and a card title when the proposal writes them', () => {
  const result = applyDashboardProposal({
    layout: [
      {
        i: 'radar-1',
        x: 0,
        y: 0,
        w: 8,
        h: 6,
        name: '雷达',
        valueConfig: {
          chartType: 'radar',
          dataSource: 9,
          radar: {
            min: 0,
            max: 100,
            indicators: [{ key: 'cpu', label: 'CPU' }],
            arrayNameField: 'name',
            arrayValueField: 'value',
          },
          interaction: { kind: 'title', name: '说明', url: 'https://radar.example', openMode: 'sameTab' },
        },
      },
      {
        i: 'cards-1',
        x: 8,
        y: 0,
        w: 8,
        h: 6,
        name: '卡片',
        valueConfig: {
          chartType: 'cardList',
          dataSource: 9,
          cardList: { titleField: 'old_title', descriptionField: 'desc' },
        },
      },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'radar-1',
          valueConfig: {
            chartType: 'radar',
            dataSource: 9,
            radar: {
              indicators: [{ key: 'mem', label: '内存' }],
            },
          },
        },
        {
          i: 'cards-1',
          valueConfig: {
            chartType: 'cardList',
            dataSource: 9,
            cardList: { titleField: 'new_title' },
          },
        },
      ],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const radar = result.layout.find((item) => item.i === 'radar-1');
  const cards = result.layout.find((item) => item.i === 'cards-1');
  assert.deepEqual(radar && 'valueConfig' in radar && radar.valueConfig?.radar?.indicators, [{ key: 'mem', label: '内存' }]);
  assert.equal(radar && 'valueConfig' in radar && radar.valueConfig?.radar?.max, 100);
  assert.equal(radar && 'valueConfig' in radar && radar.valueConfig?.interaction?.url, 'https://radar.example');
  assert.equal(cards && 'valueConfig' in cards && cards.valueConfig?.cardList?.titleField, 'new_title');
  assert.equal(cards && 'valueConfig' in cards && cards.valueConfig?.cardList?.descriptionField, 'desc');
});

test('adds a table column and drops one only when that column is marked removed', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'table-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '明细',
      valueConfig: {
        chartType: 'table',
        dataSource: 4,
        tableConfig: {
          columns: [
            { key: 'name', title: '名称', visible: true, order: 0 },
            { key: 'count', title: '数量', visible: true, order: 1, width: 80 },
          ],
        },
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'table-1',
        valueConfig: {
          chartType: 'table',
          dataSource: 4,
          tableConfig: {
            columns: [
              { key: 'count', title: '次数', visible: true, order: 0 },
              { key: 'name', removed: true },
              { key: 'owner', title: '负责人', visible: true, order: 2 },
            ],
          },
        },
      }],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  const table = result.layout.find((item) => item.i === 'table-1');
  const columns = table && 'valueConfig' in table ? table.valueConfig?.tableConfig?.columns : undefined;
  assert.deepEqual(columns?.map((column) => [column.key, column.title, column.width]), [
    ['count', '次数', 80],
    ['owner', '负责人', undefined],
  ]);
});

test('keeps groups until the proposal renames, creates, assigns or removes one', () => {
  const kept = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          filterBindings: { filter_organization: true },
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
        },
      }],
      filters: [],
    },
  });
  assert.equal(kept.ok, true);
  if (!kept.ok) return;
  const keptCard = kept.layout.find((item) => item.i === 'card-1');
  const keptGroup = kept.layout.find((item) => item.i === 'group-1');
  assert.equal(keptCard && 'groupId' in keptCard && keptCard.groupId, 'group-1');
  assert.equal(keptGroup && 'name' in keptGroup && keptGroup.name, '分组');

  const edited = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'card-1',
          groupId: 'group-2',
          valueConfig: {
            chartType: 'single',
            dataSource: 23,
            selectedFields: ['value'],
            filterBindings: { filter_organization: true },
            dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
          },
        },
        {
          i: 'pie-2',
          groupId: 'group-1',
          name: '分布',
          valueConfig: { chartType: 'pie', dataSource: 24, dimensionField: 'type', valueField: 'count' },
        },
      ],
      groups: [
        { i: 'group-1', name: '资产组' },
        { i: 'group-2', name: '新组' },
      ],
      filters: [],
    },
  });
  assert.equal(edited.ok, true);
  if (!edited.ok) return;
  assert.equal(edited.layout.find((item) => item.i === 'group-1' && 'name' in item && item.name === '资产组')?.w, 12);
  const created = edited.layout.find((item) => item.i === 'group-2');
  assert.equal(created && 'name' in created && created.name, '新组');
  assert.equal(created && 'w' in created && created.w, 24);
  assert.equal(edited.layout.find((item) => item.i === 'card-1' && 'groupId' in item)?.groupId, 'group-2');
  assert.equal(edited.layout.find((item) => item.i === 'pie-2' && 'groupId' in item)?.groupId, 'group-1');

  const dissolved = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          filterBindings: { filter_organization: true },
          dataSourceParams: [{ name: 'organization_id', value: 'org-001' }],
        },
      }],
      groups: [{ i: 'group-1', removed: true }],
      filters: [],
    },
  });
  assert.equal(dissolved.ok, true);
  if (!dissolved.ok) return;
  assert.equal(dissolved.layout.some((item) => item.i === 'group-1'), false);
  assert.equal(dissolved.layout.find((item) => item.i === 'card-1' && 'groupId' in item)?.groupId, null);
});

test('removes a group when its id is marked removed in layout and keeps the chart', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'group-1', removed: true },
        {
          i: 'card-1',
          groupId: null,
          x: 0,
          y: 0,
          w: 12,
          h: 4,
          valueConfig: {
            chartType: 'single',
            dataSource: 23,
            selectedFields: ['value'],
          },
        },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.some((item) => item.i === 'group-1'), false);
  const card = result.layout.find((item) => item.i === 'card-1');
  assert.equal(card && 'groupId' in card ? card.groupId : 'missing', null);
});

test('leaves an explicit 12-column width in place and defaults a missing width to 8', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'narrow', x: 0, y: 0, w: 4, h: 3, valueConfig: { chartType: 'line', dataSource: 1 } },
        { i: 'plain', x: 4, y: 0, valueConfig: { chartType: 'line', dataSource: 2 } },
      ],
      filters: [],
    },
  });

  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.deepEqual(
    result.layout.map((item) => [item.i, item.x, item.w]),
    [
      ['narrow', 0, 4],
      ['plain', 4, 8],
    ],
  );
});

test('returns data variables and leaves otherConfig untouched when the proposal omits it', () => {
  const written = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'a', valueConfig: { chartType: 'single', dataSource: 1, selectedFields: ['value'] } }],
      filters: [],
      otherConfig: {
        dataVariables: [{
          id: 'dv_region',
          name: '区域',
          dataSourceId: 12,
          valueField: 'region',
          params: { limit: 20 },
          filterBindings: { filter_organization: true },
          paramInputs: { region: { control: 'input' } },
        }],
      },
    },
  });
  assert.equal(written.ok, true);
  if (!written.ok) return;
  assert.equal(written.otherConfig?.dataVariables?.[0]?.id, 'dv_region');
  assert.equal(written.otherConfig?.timeSelector, undefined);

  const omitted = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'a', valueConfig: { chartType: 'single', dataSource: 1, selectedFields: ['value'] } }],
      filters: [],
    },
  });
  assert.equal(omitted.ok, true);
  if (!omitted.ok) return;
  assert.equal(omitted.otherConfig, undefined);
});

const overlaidLine = () => ({
  i: 'trend-1',
  x: 0,
  y: 0,
  w: 8,
  h: 6,
  name: '趋势',
  valueConfig: {
    chartType: 'line' as const,
    dataSource: 1,
    dimensionField: 'day',
    valueField: 'requests',
    overlayFields: ['errors'],
    overlaySeriesField: 'region',
    overlayRightAxis: true as const,
    overlayUnit: '次',
    overlayUnitId: 'count',
    overlayConversionFactor: 1,
    overlayDecimalPlaces: 0,
    displayLimit: 5,
    sortByValue: true as const,
    stackBars: true as const,
  },
});

test('keeps a line overlay when the proposal only changes the title', () => {
  const result = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        name: '请求趋势',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.equal(card.name, '请求趋势');
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal(card.valueConfig.overlaySeriesField, 'region');
  assert.equal(card.valueConfig.overlayRightAxis, true);
  assert.equal(card.valueConfig.overlayUnit, '次');
  assert.equal(card.valueConfig.overlayUnitId, 'count');
  assert.equal(card.valueConfig.overlayConversionFactor, 1);
  assert.equal(card.valueConfig.overlayDecimalPlaces, 0);
  assert.equal(card.valueConfig.displayLimit, 5);
  assert.equal(card.valueConfig.sortByValue, true);
  assert.equal(card.valueConfig.stackBars, true);
});

test('overwrites a written overlay and keeps keys the proposal omits', () => {
  const result = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: ['requests'],
          overlayDecimalPlaces: 2,
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.deepEqual(card.valueConfig.overlayFields, ['requests']);
  assert.equal(card.valueConfig.overlayDecimalPlaces, 2);
  assert.equal(card.valueConfig.overlayRightAxis, true);
  assert.equal(card.valueConfig.overlayUnit, '次');
  assert.equal(card.valueConfig.overlaySeriesField, 'region');
});

test('refuses a second overlay column when the stored series would conflict', () => {
  const result = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        name: '请求趋势',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: ['requests', 'errors'],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.equal(card.name, '请求趋势');
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal(card.valueConfig.overlaySeriesField, 'region');
  assert.equal(card.valueConfig.overlayRightAxis, true);
  assert.equal(result.warnings, undefined);
  assert.deepEqual(result.skips, [{
    i: 'trend-1',
    name: '请求趋势',
    reason: 'overlay-series-conflict',
    kept: true,
  }]);
});

test('an explicit empty overlay series lets a second column replace the stored overlay', () => {
  const result = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: ['requests', 'errors'],
          overlaySeriesField: '',
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.deepEqual(card.valueConfig.overlayFields, ['requests', 'errors']);
  assert.equal('overlaySeriesField' in card.valueConfig, false);
  assert.equal(result.skips, undefined);
  assert.equal(result.warnings, undefined);
});

test('an empty overlayFields list clears the overlay the way the editor save does', () => {
  const line = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: [],
          displayLimit: 5,
        },
      }],
    },
  });
  assert.equal(line.ok, true);
  if (!line.ok) return;
  const cleared = line.layout.find((item) => item.i === 'trend-1');
  assert.ok(cleared && 'valueConfig' in cleared && cleared.valueConfig);
  if (!cleared || !('valueConfig' in cleared) || !cleared.valueConfig) return;
  assert.equal('overlayFields' in cleared.valueConfig, false);
  assert.equal('overlaySeriesField' in cleared.valueConfig, false);
  assert.equal('overlayRightAxis' in cleared.valueConfig, false);
  assert.equal('overlayUnit' in cleared.valueConfig, false);
  assert.equal('overlayUnitId' in cleared.valueConfig, false);
  assert.equal('overlayConversionFactor' in cleared.valueConfig, false);
  assert.equal('overlayDecimalPlaces' in cleared.valueConfig, false);
  assert.equal('displayLimit' in cleared.valueConfig, false);
  assert.equal('sortByValue' in cleared.valueConfig, false);
  assert.equal('stackBars' in cleared.valueConfig, false);
  assert.equal(cleared.valueConfig.valueField, 'requests');

  const bar = applyDashboardProposal({
    layout: [{
      ...overlaidLine(),
      valueConfig: { ...overlaidLine().valueConfig, chartType: 'bar' },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        valueConfig: {
          chartType: 'bar',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: [],
        },
      }],
    },
  });
  assert.equal(bar.ok, true);
  if (!bar.ok) return;
  const kept = bar.layout.find((item) => item.i === 'trend-1');
  assert.ok(kept && 'valueConfig' in kept && kept.valueConfig);
  if (!kept || !('valueConfig' in kept) || !kept.valueConfig) return;
  assert.equal('overlayFields' in kept.valueConfig, false);
  assert.equal(kept.valueConfig.displayLimit, 5);
  assert.equal(kept.valueConfig.sortByValue, true);
  assert.equal(kept.valueConfig.stackBars, true);
});

test('does not turn a chart that already overlays into a composed chart', () => {
  const result = applyDashboardProposal({
    layout: [overlaidLine()],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'trend-1',
        name: '不要合成',
        x: 8,
        valueConfig: {
          chartType: 'composedLineBar',
          sources: [
            { chartType: 'line', dataSource: 1, dimensionField: 'day', valueField: 'requests' },
            { chartType: 'bar', dataSource: 1, dimensionField: 'day', valueField: 'errors' },
          ],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'trend-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.equal(card.valueConfig.chartType, 'line');
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal(card.name, '不要合成');
  assert.equal(card.x, 8);
  assert.equal(result.layout.filter((item) => item.i === 'trend-1').length, 1);
});

test('a new line stores an overlay only when the editor would write one', () => {
  const created = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'fresh',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: ['errors'],
          overlayRightAxis: false,
          overlayUnit: '次',
          displayLimit: 4,
          stackBars: true,
        },
      }],
    },
  });
  assert.equal(created.ok, true);
  if (!created.ok) return;
  const card = created.layout.find((item) => item.i === 'fresh');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.deepEqual(card.valueConfig.overlayFields, ['errors']);
  assert.equal('overlayRightAxis' in card.valueConfig, false);
  assert.equal('overlayUnit' in card.valueConfig, false);
  assert.equal(card.valueConfig.displayLimit, 4);
  assert.equal(card.valueConfig.stackBars, true);

  const cleared = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'bare',
        valueConfig: {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'requests',
          overlayFields: [],
          displayLimit: 4,
          sortByValue: true,
          stackBars: true,
        },
      }],
    },
  });
  assert.equal(cleared.ok, true);
  if (!cleared.ok) return;
  const bare = cleared.layout.find((item) => item.i === 'bare');
  assert.ok(bare && 'valueConfig' in bare && bare.valueConfig);
  if (!bare || !('valueConfig' in bare) || !bare.valueConfig) return;
  assert.equal('overlayFields' in bare.valueConfig, false);
  assert.equal('displayLimit' in bare.valueConfig, false);
  assert.equal('sortByValue' in bare.valueConfig, false);
  assert.equal('stackBars' in bare.valueConfig, false);
});

test('drops retired topN fields on new and existing cards without failing', () => {
  const stored = applyDashboardProposal({
    layout: [{
      i: 'rank-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '告警排行',
      valueConfig: {
        chartType: 'topN',
        dataSource: 4,
        topNLabelField: 'name',
        topNValueField: 'count',
        topNScalarFields: [{ field: 'count', label: '次数' }],
        barMode: 'absolute',
        barMax: 100,
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'rank-1',
        valueConfig: {
          chartType: 'topN',
          dataSource: 4,
          displayLimit: 5,
        },
      }],
    },
  });
  assert.equal(stored.ok, true);
  if (!stored.ok) return;
  const existing = stored.layout.find((item) => item.i === 'rank-1');
  assert.ok(existing && 'valueConfig' in existing && existing.valueConfig);
  if (!existing || !('valueConfig' in existing) || !existing.valueConfig) return;
  assert.equal(existing.valueConfig.topNLabelField, 'name');
  assert.equal(existing.valueConfig.topNValueField, 'count');
  assert.equal(existing.valueConfig.displayLimit, 5);
  assert.equal('topNScalarFields' in existing.valueConfig, false);
  assert.equal('barMode' in existing.valueConfig, false);
  assert.equal('barMax' in existing.valueConfig, false);
  assert.equal(stored.warnings, undefined);
  assert.equal(stored.skips, undefined);

  const created = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'rank-2',
        name: '新排行',
        valueConfig: {
          chartType: 'topN',
          dataSource: 4,
          topNLabelField: 'name',
          topNValueField: 'count',
          topNScalarFields: [{ field: 'count' }],
          barMode: 'absolute',
          barMax: 80,
        },
      }],
    },
  });
  assert.equal(created.ok, true);
  if (!created.ok) return;
  const fresh = created.layout.find((item) => item.i === 'rank-2');
  assert.ok(fresh && 'valueConfig' in fresh && fresh.valueConfig);
  if (!fresh || !('valueConfig' in fresh) || !fresh.valueConfig) return;
  assert.equal(fresh.valueConfig.topNLabelField, 'name');
  assert.equal(fresh.valueConfig.topNValueField, 'count');
  assert.equal('topNScalarFields' in fresh.valueConfig, false);
  assert.equal('barMode' in fresh.valueConfig, false);
  assert.equal('barMax' in fresh.valueConfig, false);
  assert.equal(created.warnings, undefined);
  assert.equal(created.skips, undefined);
});

test('drops dashboard auto-scroll and names the card without dropping the rest', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'rank-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '告警排行',
      valueConfig: {
        chartType: 'topN',
        dataSource: 4,
        topNLabelField: 'name',
        topNValueField: 'count',
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        {
          i: 'rank-1',
          name: '告警排行',
          valueConfig: {
            chartType: 'topN',
            dataSource: 4,
            displayLimit: 5,
            autoScroll: true,
            scrollSeconds: 3,
          },
        },
        {
          i: 'total',
          name: '总数',
          valueConfig: {
            chartType: 'single',
            dataSource: 1,
            selectedFields: ['value'],
          },
        },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const rank = result.layout.find((item) => item.i === 'rank-1');
  const total = result.layout.find((item) => item.i === 'total');
  assert.ok(rank && 'valueConfig' in rank && rank.valueConfig);
  assert.ok(total && 'valueConfig' in total && total.valueConfig);
  if (!rank || !('valueConfig' in rank) || !rank.valueConfig) return;
  if (!total || !('valueConfig' in total) || !total.valueConfig) return;
  assert.equal(rank.valueConfig.topNLabelField, 'name');
  assert.equal(rank.valueConfig.displayLimit, 5);
  assert.equal('autoScroll' in rank.valueConfig, false);
  assert.equal('scrollSeconds' in rank.valueConfig, false);
  assert.deepEqual(total.valueConfig.selectedFields, ['value']);
  assert.deepEqual(result.skips, [{
    i: 'rank-1',
    name: '告警排行',
    reason: 'dashboard-no-auto-scroll',
    kept: true,
  }]);
  assert.equal(result.warnings, undefined);
});

test('drops a component switch on a chart that cannot use one without a query warning', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'note',
        name: '说明',
        valueConfig: {
          chartType: 'text',
          dataSourceParams: [{
            name: 'room_id',
            alias_name: '机房',
            type: 'string',
            filterType: 'params',
            value: 'a',
            inputConfig: {
              control: 'select',
              componentSwitch: true,
              optionsSource: { type: 'static', staticItems: [{ label: '一区', value: 'a' }] },
            },
          }],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'note');
  const config = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(config && 'componentSwitch' in config ? config.componentSwitch : undefined, undefined);
  assert.equal(config?.control, 'select');
  assert.deepEqual(
    config?.optionsSource?.type === 'static' ? config.optionsSource.staticItems : undefined,
    [{ label: '一区', value: 'a' }],
  );
  assert.deepEqual(result.skips, [{
    i: 'note',
    name: '机房',
    reason: 'component-switch-unsupported',
    kept: true,
  }]);
  assert.equal(result.warnings, undefined);
});

test('keeps the first component switch and names the extra parameter', () => {
  const optionsSource = { type: 'static' as const, staticItems: [{ label: '一区', value: 'a' }] };
  const param = (name: string, alias: string) => ({
    name,
    alias_name: alias,
    type: 'string' as const,
    filterType: 'params' as const,
    value: null,
    inputConfig: { control: 'select' as const, componentSwitch: true, optionsSource },
  });
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        name: '设备',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [param('room_id', '机房'), param('site_id', '站点')],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const params = result.layout.find((item) => item.i === 'card-9');
  const written = params && 'valueConfig' in params ? params.valueConfig?.dataSourceParams : undefined;
  assert.equal(written?.[0]?.inputConfig && 'componentSwitch' in written[0].inputConfig
    ? written[0].inputConfig.componentSwitch
    : undefined, true);
  assert.equal(written?.[1]?.inputConfig && 'componentSwitch' in written[1].inputConfig
    ? written[1].inputConfig.componentSwitch
    : undefined, undefined);
  assert.deepEqual(result.skips, [{
    i: 'card-9',
    name: '站点',
    reason: 'component-switch-extra',
    kept: true,
  }]);
  assert.equal(result.warnings, undefined);
});

test('drops a component switch written on a plain input and keeps the control', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [{
            name: 'keyword',
            alias_name: '机房',
            type: 'string',
            filterType: 'params',
            value: 'east',
            inputConfig: { control: 'input', componentSwitch: true },
          }],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-9');
  const config = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(config?.control, 'input');
  assert.equal(config && 'componentSwitch' in config ? config.componentSwitch : undefined, undefined);
  assert.deepEqual(result.skips, [{
    i: 'card-9',
    name: '机房',
    reason: 'component-switch-control',
    kept: true,
  }]);
  assert.equal(result.warnings, undefined);
});

test('keeps an omitted component switch and turns it off only when false is written', () => {
  const stored = [{
    i: 'card-9',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '设备',
    valueConfig: {
      chartType: 'single' as const,
      dataSource: 9,
      selectedFields: ['value'],
      dataSourceParams: [{
        name: 'room_id',
        alias_name: '机房',
        type: 'string' as const,
        filterType: 'params' as const,
        value: null,
        inputConfig: {
          control: 'select' as const,
          componentSwitch: true,
          multiple: true,
          optionsSource: {
            type: 'dynamic' as const,
            sourceId: 35,
            valueField: 'id',
            labelField: 'name',
            queryParams: { site_id: { ref: 'site_id' } },
          },
        },
      }],
    },
  }];
  const room = dynamicFilter('site_id__string', 'site_id', {});
  room.name = '站点';
  const kept = applyDashboardProposal({
    layout: stored,
    filters: [room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            name: 'room_id',
            type: 'string',
            filterType: 'params',
            inputConfig: { control: 'select', multiple: true },
          }],
        },
      }],
    },
  });
  assert.equal(kept.ok, true);
  if (!kept.ok) return;
  const keptParam = kept.layout.find((item) => item.i === 'card-9');
  const keptConfig = keptParam && 'valueConfig' in keptParam
    ? keptParam.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(keptConfig && 'componentSwitch' in keptConfig ? keptConfig.componentSwitch : undefined, true);
  assert.equal(kept.skips, undefined);

  const closed = applyDashboardProposal({
    layout: stored,
    filters: [room],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            name: 'room_id',
            type: 'string',
            filterType: 'params',
            inputConfig: { control: 'select', componentSwitch: false },
          }],
        },
      }],
    },
  });
  assert.equal(closed.ok, true);
  if (!closed.ok) return;
  const closedParam = closed.layout.find((item) => item.i === 'card-9');
  const closedConfig = closedParam && 'valueConfig' in closedParam
    ? closedParam.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(closedConfig && 'componentSwitch' in closedConfig ? closedConfig.componentSwitch : 'missing', false);
  assert.equal(closed.skips, undefined);
});

test('writes a radio control and legal static options on a parameter and a filter', () => {
  const optionsSource = { type: 'static' as const, staticItems: [{ label: '一区', value: 'a' }, { label: '二区', value: 'b' }] };
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    dataSources: [{ id: 9, params: [{ name: 'room_id', type: 'string', filterType: 'filter' }] }],
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [{
            name: 'room_id',
            alias_name: '机房',
            type: 'string',
            filterType: 'params',
            value: 'a',
            inputConfig: { control: 'radio', optionsSource },
          }],
        },
      }],
      filters: [{
        id: 'room_id__string',
        key: 'room_id',
        name: '机房',
        inputConfig: { control: 'radio', optionsSource },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-9');
  const paramConfig = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(paramConfig?.control, 'radio');
  assert.deepEqual(paramConfig?.optionsSource, optionsSource);
  const filter = result.filters.find((item) => item.id === 'room_id__string');
  assert.equal(filter?.inputConfig?.control, 'radio');
  assert.deepEqual(filter?.inputConfig?.optionsSource, optionsSource);
});

test('keeps stored options when static items are empty, incomplete, or duplicated', () => {
  const storedSource = { type: 'static' as const, staticItems: [{ label: '一区', value: 'a' }] };
  const stored = [{
    i: 'card-9',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '设备',
    valueConfig: {
      chartType: 'single' as const,
      dataSource: 9,
      selectedFields: ['value'],
      dataSourceParams: [{
        name: 'room_id',
        alias_name: '机房',
        type: 'string' as const,
        filterType: 'params' as const,
        value: 'a',
        inputConfig: { control: 'select' as const, optionsSource: storedSource },
      }, {
        name: 'note',
        alias_name: '备注',
        type: 'string' as const,
        filterType: 'params' as const,
        value: null,
        inputConfig: { control: 'input' as const },
      }],
    },
  }];
  const storedFilter: UnifiedFilterDefinition = {
    id: 'room_id__string',
    key: 'room_id',
    name: '机房',
    type: 'string',
    defaultValue: null,
    order: 0,
    enabled: true,
    inputConfig: { control: 'select', optionsSource: storedSource },
  };
  const result = applyDashboardProposal({
    layout: stored,
    filters: [storedFilter],
    filterValues: {},
    allocateId,
    dataSources: [{ id: 9, params: [{ name: 'site_id', type: 'string', filterType: 'filter' }] }],
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          dataSourceParams: [{
            name: 'room_id',
            type: 'string',
            filterType: 'params',
            inputConfig: { control: 'select', multiple: true, optionsSource: { type: 'static', staticItems: [] } },
          }, {
            name: 'note',
            type: 'string',
            filterType: 'params',
            inputConfig: { control: 'select', optionsSource: { type: 'static', staticItems: [{ label: '缺值' }] } },
          }],
        },
      }, {
        i: 'card-new',
        name: '关键字卡',
        valueConfig: {
          chartType: 'single',
          dataSource: 9,
          selectedFields: ['value'],
          dataSourceParams: [{
            name: 'keyword',
            alias_name: '关键字',
            type: 'string',
            filterType: 'params',
            value: null,
            inputConfig: {
              control: 'select',
              optionsSource: { type: 'static', staticItems: [{ label: '甲', value: 'x' }, { label: '乙', value: 'x' }] },
            },
          }],
        },
      }],
      filters: [{
        id: 'site_id__string',
        key: 'site_id',
        name: '站点',
        inputConfig: {
          control: 'radio',
          optionsSource: { type: 'static', staticItems: [{ label: '', value: 'z' }] },
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-9');
  const room = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.find((item) => item.name === 'room_id')?.inputConfig
    : undefined;
  assert.equal(room?.multiple, true);
  assert.deepEqual(room?.optionsSource, storedSource);
  const created = result.layout.find((item) => item.i === 'card-new');
  const keyword = created && 'valueConfig' in created
    ? created.valueConfig?.dataSourceParams?.[0]?.inputConfig
    : undefined;
  assert.equal(keyword?.control, 'select');
  assert.equal(keyword?.optionsSource, undefined);
  const site = result.filters.find((item) => item.key === 'site_id');
  assert.equal(site?.inputConfig?.control, 'radio');
  assert.equal(site?.inputConfig?.optionsSource, undefined);
  const note = card && 'valueConfig' in card
    ? card.valueConfig?.dataSourceParams?.find((item) => item.name === 'note')?.inputConfig
    : undefined;
  assert.equal(note?.control, 'select');
  assert.equal(note?.optionsSource, undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'static-options-invalid' && skip.name === '机房' && skip.kept === true));
  assert.ok(result.skips?.some((skip) => skip.reason === 'static-options-invalid' && skip.name === '备注' && skip.kept === true));
  assert.ok(result.skips?.some((skip) => skip.reason === 'static-options-invalid' && skip.name === '关键字' && skip.kept === false));
  assert.ok(result.skips?.some((skip) => skip.reason === 'static-options-invalid' && skip.name === '站点' && skip.kept === false));
  assert.equal(result.skips?.some((skip) => skip.reason === 'options-source-invalid'), false);
});

test('drops a component switch written on a filter and keeps its options', () => {
  const optionsSource = { type: 'static' as const, staticItems: [{ label: '一区', value: 'a' }] };
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    dataSources: [{ id: 9, params: [{ name: 'room_id', type: 'string', filterType: 'filter' }] }],
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-9',
        valueConfig: { chartType: 'single', dataSource: 9, selectedFields: ['value'] },
      }],
      filters: [{
        id: 'room_id__string',
        key: 'room_id',
        name: '机房',
        inputConfig: { control: 'select', componentSwitch: true, optionsSource },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const filter = result.filters.find((item) => item.id === 'room_id__string');
  assert.equal(filter?.inputConfig?.control, 'select');
  assert.deepEqual(filter?.inputConfig?.optionsSource, optionsSource);
  assert.equal(filter?.inputConfig && 'componentSwitch' in filter.inputConfig
    ? filter.inputConfig.componentSwitch
    : undefined, undefined);
  assert.ok(result.skips?.some((skip) => skip.reason === 'component-switch-unsupported' && skip.name === '机房'));
});

test('keeps an existing chart in place when an overlay update omits geometry', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'chart_overlay_1',
      x: 0,
      y: 2,
      w: 24,
      h: 10,
      groupId: 'group-1',
      name: '工单处理与开发修复叠加趋势',
      valueConfig: {
        chartType: 'line',
        dataSource: 224,
        dimensionField: '月份名称',
        valueFields: ['新建工单数'],
        overlayFields: ['开发修复'],
      },
    }, {
      i: 'group-1',
      itemType: 'group',
      x: 0,
      y: 0,
      w: 24,
      h: 2,
      name: '图表',
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'chart_overlay_1',
        name: '工单处理与开发修复叠加趋势',
        valueConfig: {
          chartType: 'line',
          dataSource: 224,
          dimensionField: '月份名称',
          valueFields: ['新建工单数'],
          overlayFields: ['开发修复', '产品缺陷'],
          stackBars: true,
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const chart = result.layout.find((item) => item.i === 'chart_overlay_1');
  assert.equal(chart?.x, 0);
  assert.equal(chart?.y, 2);
  assert.equal(chart?.w, 24);
  assert.equal(chart?.h, 10);
  assert.equal(chart && 'groupId' in chart ? chart.groupId : 'missing', 'group-1');
  assert.equal(chart && 'valueConfig' in chart ? chart.valueConfig?.stackBars : undefined, true);
});

test('places a new chart below existing ones when the proposal omits coordinates', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'chart_overlay_1',
      x: 0,
      y: 0,
      w: 24,
      h: 10,
      valueConfig: { chartType: 'line', dataSource: 224, dimensionField: '月份名称', valueField: '新建工单数' },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'chart_new',
        valueConfig: { chartType: 'bar', dataSource: 224, dimensionField: '月份名称', valueField: '开发修复' },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const kept = result.layout.find((item) => item.i === 'chart_overlay_1');
  const created = result.layout.find((item) => item.i === 'chart_new');
  assert.equal(kept?.w, 24);
  assert.equal(kept?.h, 10);
  assert.equal(created?.x, 0);
  assert.equal(created?.y, 10);
  assert.equal(created?.w, 8);
});

test('writes an explicit width and height back onto the existing chart', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'chart_overlay_1',
      x: 0,
      y: 0,
      w: 8,
      h: 4,
      groupId: 'group-1',
      valueConfig: { chartType: 'line', dataSource: 224, dimensionField: '月份名称', valueField: '新建工单数' },
    }, {
      i: 'group-1',
      itemType: 'group',
      x: 0,
      y: 0,
      w: 24,
      h: 2,
      name: '图表',
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'chart_overlay_1',
        x: 0,
        y: 0,
        w: 24,
        h: 10,
        groupId: 'group-1',
        valueConfig: { chartType: 'line', dataSource: 224, dimensionField: '月份名称', valueField: '新建工单数' },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const chart = result.layout.find((item) => item.i === 'chart_overlay_1');
  assert.equal(chart?.w, 24);
  assert.equal(chart?.h, 10);
  assert.equal(chart && 'groupId' in chart ? chart.groupId : 'missing', 'group-1');
});

const rectanglesOverlap = (
  left: { x: number; y: number; w: number; h: number },
  right: { x: number; y: number; w: number; h: number },
) => left.x < right.x + right.w
  && right.x < left.x + left.w
  && left.y < right.y + right.h
  && right.y < left.y + left.h;

test('new groups keep each member row and do not cover one another', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'kpi-a', x: 0, y: 0, w: 4, h: 4, name: '监控对象总数', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'kpi-b', x: 4, y: 0, w: 4, h: 4, name: '监控实例总数', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'kpi-c', x: 8, y: 0, w: 4, h: 4, name: '采集插件总数', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'dist', x: 12, y: 12, w: 12, h: 10, name: '监控告警分布', valueConfig: { chartType: 'pie', dataSource: 181 } },
      { i: 'rank', x: 0, y: 22, w: 12, h: 10, name: '监控实例告警排行', valueConfig: { chartType: 'bar', dataSource: 110 } },
      { i: 'top', x: 12, y: 22, w: 12, h: 10, name: '监控异常严重度 TOP5', valueConfig: { chartType: 'table', dataSource: 151 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g-kpi', name: '核心指标' }, { i: 'g-alert', name: '告警分析' }],
      layout: [
        { i: 'kpi-a', groupId: 'g-kpi' },
        { i: 'kpi-b', groupId: 'g-kpi' },
        { i: 'kpi-c', groupId: 'g-kpi' },
        { i: 'dist', groupId: 'g-alert' },
        { i: 'rank', groupId: 'g-alert' },
        { i: 'top', groupId: 'g-alert' },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const at = (id: string) => result.layout.find((item) => item.i === id);
  const kpi = at('g-kpi');
  const alert = at('g-alert');
  const cards = ['kpi-a', 'kpi-b', 'kpi-c'].map(at);
  const charts = ['dist', 'rank', 'top'].map(at);
  assert.equal(kpi?.y, 0);
  assert.equal(cards[0]?.y, 2);
  assert.equal(cards[1]?.y, 2);
  assert.equal(cards[2]?.y, 2);
  assert.equal(cards[0]?.x, 0);
  assert.equal(cards[1]?.x, 4);
  assert.equal(cards[2]?.x, 8);
  assert.equal(alert?.y, 6);
  assert.equal(at('rank')?.x, 0);
  assert.equal(at('dist')?.x, 12);
  assert.equal(at('top')?.x, 12);
  assert.equal(at('dist')?.y, 8);
  assert.equal(at('rank')?.y, 18);
  assert.equal(at('top')?.y, 18);
  const placed = [...cards, ...charts].filter((item): item is NonNullable<typeof item> => Boolean(item));
  placed.forEach((item, index) => {
    placed.slice(index + 1).forEach((other) => {
      assert.equal(rectanglesOverlap(item, other), false, `${item.i} overlaps ${other.i}`);
    });
  });
  assert.equal(rectanglesOverlap(
    { x: kpi?.x ?? 0, y: kpi?.y ?? 0, w: kpi?.w ?? 0, h: (at('kpi-a')?.y ?? 0) + (at('kpi-a')?.h ?? 0) - (kpi?.y ?? 0) },
    { x: alert?.x ?? 0, y: alert?.y ?? 0, w: alert?.w ?? 0, h: (at('rank')?.y ?? 0) + (at('rank')?.h ?? 0) - (alert?.y ?? 0) },
  ), false);
});

test('echoed widget coordinates still clear the new group header', () => {
  const canvas: DashboardLayoutItem[] = [
    { i: 'kpi-a', x: 0, y: 0, w: 8, h: 4, name: '监控对象总数', valueConfig: { chartType: 'single', dataSource: 11 } },
    { i: 'kpi-b', x: 8, y: 0, w: 8, h: 4, name: '监控实例总数', valueConfig: { chartType: 'single', dataSource: 11 } },
    { i: 'kpi-c', x: 16, y: 0, w: 8, h: 4, name: '监控插件总数', valueConfig: { chartType: 'single', dataSource: 11 } },
    { i: 'rank', x: 0, y: 4, w: 12, h: 10, name: '监控实例告警排行', valueConfig: { chartType: 'bar', dataSource: 110 } },
    { i: 'dist', x: 12, y: 4, w: 12, h: 10, name: '监控告警分布', valueConfig: { chartType: 'pie', dataSource: 181 } },
    { i: 'top', x: 0, y: 14, w: 24, h: 8, name: '监控异常严重度 TOP5', valueConfig: { chartType: 'table', dataSource: 151 } },
  ];
  const result = applyDashboardProposal({
    layout: canvas,
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [
        { i: 'g-kpi', name: '单值指标', x: 0, y: 0, w: 24, h: 2 },
        { i: 'g-rest', name: '图表与明细', x: 0, y: 4, w: 24, h: 2 },
      ],
      layout: canvas.map((item) => ({
        ...item,
        groupId: item.i.startsWith('kpi') ? 'g-kpi' : 'g-rest',
      })),
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const at = (id: string) => result.layout.find((item) => item.i === id);
  assert.equal(at('kpi-a')?.y, 2);
  assert.equal(at('kpi-b')?.y, 2);
  assert.equal(at('kpi-c')?.y, 2);
  assert.equal(at('kpi-a')?.x, 0);
  assert.equal(at('kpi-b')?.x, 8);
  assert.equal(at('kpi-c')?.x, 16);
  assert.equal(at('g-rest')?.y, 6);
  assert.equal(at('rank')?.y, 8);
  assert.equal(at('dist')?.y, 8);
  assert.equal(at('dist')?.x, 12);
  assert.equal(at('top')?.y, 18);
  const nodes = buildDashboardGridStackLayout(result.layout).groupNodes;
  nodes.forEach((node, index) => {
    nodes.slice(index + 1).forEach((other) => {
      assert.equal(
        rectanglesOverlap(node, other),
        false,
        `${node.item.name} overlaps ${other.item.name}`,
      );
    });
  });
});

test('widgets saved on the group header row do not paint over the next group', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'g-kpi', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '单值指标' },
      { i: 'kpi-a', x: 0, y: 0, w: 8, h: 4, groupId: 'g-kpi', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'kpi-b', x: 8, y: 0, w: 8, h: 4, groupId: 'g-kpi', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'g-rest', itemType: 'group', x: 0, y: 4, w: 24, h: 2, name: '其他组件' },
      { i: 'rank', x: 0, y: 4, w: 12, h: 10, groupId: 'g-rest', valueConfig: { chartType: 'bar', dataSource: 110 } },
      { i: 'dist', x: 12, y: 4, w: 12, h: 10, groupId: 'g-rest', valueConfig: { chartType: 'pie', dataSource: 181 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g-kpi', name: '单值指标' }, { i: 'g-rest', name: '其他组件' }],
      layout: [
        { i: 'kpi-a', groupId: 'g-kpi' },
        { i: 'kpi-b', groupId: 'g-kpi' },
        { i: 'rank', groupId: 'g-rest' },
        { i: 'dist', groupId: 'g-rest' },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const nodes = buildDashboardGridStackLayout(result.layout).groupNodes;
  const kpi = nodes.find((node) => node.id === 'g-kpi');
  const rest = nodes.find((node) => node.id === 'g-rest');
  assert.ok(kpi && rest);
  assert.equal(rest.y >= kpi.y + kpi.h, true, `rest y ${rest.y} overlaps kpi ending ${kpi.y + kpi.h}`);
  assert.equal(result.layout.find((item) => item.i === 'kpi-a')?.y, 2);
  assert.equal(result.layout.find((item) => item.i === 'kpi-b')?.x, 8);
  assert.equal(result.layout.find((item) => item.i === 'dist')?.x, 12);
});

test('widgets already under the header stay on those rows when grouped again', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'g-kpi', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '单值指标' },
      { i: 'kpi-a', x: 0, y: 2, w: 8, h: 4, groupId: 'g-kpi', valueConfig: { chartType: 'single', dataSource: 11 } },
      { i: 'g-rest', itemType: 'group', x: 0, y: 6, w: 24, h: 2, name: '其他图表' },
      { i: 'rank', x: 0, y: 8, w: 12, h: 10, groupId: 'g-rest', valueConfig: { chartType: 'bar', dataSource: 110 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g-kpi', name: '单值指标' }, { i: 'g-rest', name: '其他图表' }],
      layout: [
        { i: 'kpi-a', groupId: 'g-kpi' },
        { i: 'rank', groupId: 'g-rest' },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.find((item) => item.i === 'g-kpi')?.y, 0);
  assert.equal(result.layout.find((item) => item.i === 'kpi-a')?.y, 2);
  assert.equal(result.layout.find((item) => item.i === 'g-rest')?.y, 6);
  assert.equal(result.layout.find((item) => item.i === 'rank')?.y, 8);
  assert.equal(result.layout.find((item) => item.i === 'rank')?.x, 0);
});

test('two new empty groups stack below each other when the proposal puts both at y 0', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [
        { i: 'g1', name: '分组1', x: 0, y: 0, w: 24, h: 1 },
        { i: 'g2', name: '分组2', x: 0, y: 0, w: 24, h: 1 },
      ],
      layout: [],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const first = result.layout.find((item) => item.i === 'g1');
  const second = result.layout.find((item) => item.i === 'g2');
  assert.equal(first?.y, 0);
  assert.equal(first?.h, 2);
  assert.equal(second?.y, 2);
  assert.equal(second?.h, 2);
  const nodes = [...buildDashboardGridStackLayout(result.layout).groupNodes]
    .sort((left, right) => left.y - right.y);
  const [top, bottom] = nodes;
  assert.ok(top.y + top.h <= bottom.y);
});

test('a new empty group does not reuse the y of a group already on the canvas', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'g1', itemType: 'group', x: 0, y: 0, w: 24, h: 1, name: '分组1' },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [
        { i: 'g1', name: '分组1', x: 0, y: 0, w: 24, h: 1 },
        { i: 'g2', name: '分组2', x: 0, y: 0, w: 24, h: 1 },
      ],
      layout: [],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const first = result.layout.find((item) => item.i === 'g1');
  const second = result.layout.find((item) => item.i === 'g2');
  assert.equal(first?.h, 2);
  assert.equal(second?.y, (first?.y ?? 0) + (first?.h ?? 0));
});

test('two new empty groups without coordinates append in order', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [
        { i: 'g1', name: '分组1' },
        { i: 'g2', name: '分组2' },
      ],
      layout: [],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.find((item) => item.i === 'g1')?.y, 0);
  assert.equal(result.layout.find((item) => item.i === 'g2')?.y, 2);
});

test('a widget that writes a new row keeps that row when it joins a group', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'rank', x: 0, y: 0, w: 12, h: 10, valueConfig: { chartType: 'bar', dataSource: 1 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g-alert', name: '告警分析', x: 0, y: 0, w: 24, h: 2 }],
      layout: [{ i: 'rank', x: 0, y: 8, w: 12, h: 10, groupId: 'g-alert' }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const rank = result.layout.find((item) => item.i === 'rank');
  assert.equal(rank?.y, 8);
  assert.equal(rank?.x, 0);
});

test('side by side groups keep their columns when coordinates are echoed', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'left-card', x: 0, y: 0, w: 12, h: 4, valueConfig: { chartType: 'single', dataSource: 1 } },
      { i: 'right-card', x: 12, y: 0, w: 12, h: 4, valueConfig: { chartType: 'single', dataSource: 2 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [
        { i: 'g-left', name: '左侧', x: 0, y: 0, w: 12, h: 2 },
        { i: 'g-right', name: '右侧', x: 12, y: 0, w: 12, h: 2 },
      ],
      layout: [
        { i: 'left-card', x: 0, y: 0, w: 12, h: 4, groupId: 'g-left' },
        { i: 'right-card', x: 12, y: 0, w: 12, h: 4, groupId: 'g-right' },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const left = result.layout.find((item) => item.i === 'g-left');
  const right = result.layout.find((item) => item.i === 'g-right');
  assert.equal(left?.y, 0);
  assert.equal(right?.y, 0);
  assert.equal(result.layout.find((item) => item.i === 'left-card')?.x, 0);
  assert.equal(result.layout.find((item) => item.i === 'right-card')?.x, 12);
  const nodes = buildDashboardGridStackLayout(result.layout).groupNodes;
  assert.equal(rectanglesOverlap(nodes[0], nodes[1]), false);
});

test('deleting a group leaves its widgets where they are', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '告警分析' },
      { i: 'rank', x: 0, y: 2, w: 12, h: 10, groupId: 'group-1', valueConfig: { chartType: 'bar', dataSource: 1 } },
      { i: 'top', x: 12, y: 2, w: 12, h: 10, groupId: 'group-1', valueConfig: { chartType: 'table', dataSource: 2 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'group-1', removed: true }],
      layout: [],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.layout.some((item) => item.i === 'group-1'), false);
  const rank = result.layout.find((item) => item.i === 'rank');
  const top = result.layout.find((item) => item.i === 'top');
  assert.equal(rank?.x, 0);
  assert.equal(rank?.y, 2);
  assert.equal(top?.x, 12);
  assert.equal(top?.y, 2);
  assert.equal(rank && 'groupId' in rank ? rank.groupId : 'missing', null);
  assert.equal(top && 'groupId' in top ? top.groupId : 'missing', null);
});

test('moving or resizing a group keeps its widgets on the same rows inside it', () => {
  const moved = applyDashboardProposal({
    layout: [
      { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '告警分析' },
      { i: 'rank', x: 0, y: 2, w: 12, h: 10, groupId: 'group-1', valueConfig: { chartType: 'bar', dataSource: 1 } },
      { i: 'top', x: 12, y: 12, w: 12, h: 8, groupId: 'group-1', valueConfig: { chartType: 'table', dataSource: 2 } },
      { i: 'outside', x: 0, y: 30, w: 8, h: 4, valueConfig: { chartType: 'line', dataSource: 3 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'group-1', y: 6 }],
      layout: [],
    },
  });
  assert.equal(moved.ok, true);
  if (!moved.ok) return;
  assert.equal(moved.layout.find((item) => item.i === 'group-1')?.y, 6);
  assert.equal(moved.layout.find((item) => item.i === 'rank')?.y, 8);
  assert.equal(moved.layout.find((item) => item.i === 'top')?.y, 18);
  assert.equal(moved.layout.find((item) => item.i === 'rank')?.x, 0);
  assert.equal(moved.layout.find((item) => item.i === 'top')?.x, 12);
  assert.equal(moved.layout.find((item) => item.i === 'outside')?.y, 30);

  const renamed = applyDashboardProposal({
    layout: [
      { i: 'group-1', itemType: 'group', x: 0, y: 4, w: 24, h: 2, name: '旧名' },
      { i: 'rank', x: 0, y: 6, w: 12, h: 10, groupId: 'group-1', valueConfig: { chartType: 'bar', dataSource: 1 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'group-1', name: '新名' }],
      layout: [],
    },
  });
  assert.equal(renamed.ok, true);
  if (!renamed.ok) return;
  assert.equal(renamed.layout.find((item) => item.i === 'group-1' && 'name' in item && item.name === '新名')?.y, 4);
  assert.equal(renamed.layout.find((item) => item.i === 'rank')?.y, 6);
});

test('a widget joining an existing group sits below the widgets already in it', () => {
  const result = applyDashboardProposal({
    layout: [
      { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '告警分析' },
      { i: 'rank', x: 0, y: 2, w: 12, h: 10, groupId: 'group-1', valueConfig: { chartType: 'bar', dataSource: 1 } },
      { i: 'top', x: 12, y: 20, w: 12, h: 8, valueConfig: { chartType: 'table', dataSource: 2 } },
    ],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'top', groupId: 'group-1' }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const rank = result.layout.find((item) => item.i === 'rank');
  const top = result.layout.find((item) => item.i === 'top');
  assert.equal(rank?.y, 2);
  assert.equal(top?.y, 12);
  assert.equal(top?.x, 0);
  assert.equal(top && 'groupId' in top ? top.groupId : 'missing', 'group-1');
  assert.equal(rank && top ? rectanglesOverlap(rank, top) : true, false);
});

test('directory node id matches the open dashboard numeric id', () => {
  assert.equal(proposalTargetsDashboard('current', 426), true);
  assert.equal(proposalTargetsDashboard('dashboard_426', 426), true);
  assert.equal(proposalTargetsDashboard(426, 426), true);
  assert.equal(proposalTargetsDashboard('dashboard_419', 426), false);
  assert.equal(proposalTargetsDashboard('dashboard_426', undefined), false);
});

test('keeps a stored optional param when the proposal omits its value', () => {
  const stored = layout();
  const card = stored.find((item) => item.i === 'card-1');
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  card.valueConfig.dataSourceParams = [{ name: 'status', alias_name: '状态', value: 'inactive' }];

  const kept = applyDashboardProposal({
    layout: stored,
    filters: filters(),
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          dataSourceParams: [{ name: 'status', alias_name: '状态' }],
        },
      }],
    },
  });
  assert.equal(kept.ok, true);
  if (!kept.ok) return;
  const keptCard = kept.layout.find((item) => item.i === 'card-1');
  const keptParam = keptCard && 'valueConfig' in keptCard
    ? keptCard.valueConfig?.dataSourceParams?.find((item) => item.name === 'status')
    : undefined;
  assert.equal(keptParam?.value, 'inactive');

  const cleared = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'card-1',
        valueConfig: {
          chartType: 'single',
          dataSource: 23,
          selectedFields: ['value'],
          dataSourceParams: [{ name: 'organization_id', alias_name: '组织', value: '' }],
        },
      }],
    },
  });
  assert.equal(cleared.ok, true);
  if (!cleared.ok) return;
  const clearedCard = cleared.layout.find((item) => item.i === 'card-1');
  const clearedParam = clearedCard && 'valueConfig' in clearedCard
    ? clearedCard.valueConfig?.dataSourceParams?.find((item) => item.name === 'organization_id')
    : undefined;
  assert.equal(clearedParam?.value, '');
});

test('a new widget with a matching groupId belongs to that new group', () => {
  const result = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g1', name: '总览指标' }],
      layout: [{
        i: 'card-new',
        name: '监控对象',
        groupId: 'g1',
        valueConfig: { chartType: 'single', dataSource: 11, selectedFields: ['total'] },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-new');
  assert.equal(card && 'groupId' in card ? card.groupId : 'missing', 'g1');
  const sections = buildDashboardSections(result.layout);
  assert.deepEqual(sections.groups.map((section) => section.group.i), ['g1']);
  assert.deepEqual(sections.groups[0]?.widgets.map((item) => item.i), ['card-new']);
  assert.deepEqual(sections.ungrouped.map((item) => item.i), []);
});

test('an existing widget keeps its group when groupId is omitted and leaves when groupId is null', () => {
  const canvas: DashboardLayoutItem[] = [
    { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '图表' },
    {
      i: 'card-1',
      x: 0,
      y: 2,
      w: 8,
      h: 4,
      groupId: 'group-1',
      name: '监控对象',
      valueConfig: { chartType: 'single', dataSource: 11, selectedFields: ['total'] },
    },
  ];
  const chart = {
    chartType: 'single' as const,
    dataSource: 11,
    selectedFields: ['total'],
  };
  const omitted = applyDashboardProposal({
    layout: canvas,
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'card-1', name: '监控对象', valueConfig: chart }],
    },
  });
  assert.equal(omitted.ok, true);
  if (!omitted.ok) return;
  const kept = omitted.layout.find((item) => item.i === 'card-1');
  assert.equal(kept && 'groupId' in kept ? kept.groupId : 'missing', 'group-1');

  const cleared = applyDashboardProposal({
    layout: canvas,
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'card-1', name: '监控对象', groupId: null, valueConfig: chart }],
    },
  });
  assert.equal(cleared.ok, true);
  if (!cleared.ok) return;
  const left = cleared.layout.find((item) => item.i === 'card-1');
  assert.equal(left && 'groupId' in left ? left.groupId : 'missing', null);
  assert.equal(cleared.layout.some((item) => item.i === 'group-1'), true);
});

test('an unmatched groupId is not kept and the rest of the widget is still applied', () => {
  const canvas: DashboardLayoutItem[] = [
    { i: 'group-1', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '图表' },
    {
      i: 'card-1',
      x: 0,
      y: 2,
      w: 8,
      h: 4,
      groupId: 'group-1',
      name: '监控对象',
      valueConfig: { chartType: 'single', dataSource: 11, selectedFields: ['total'] },
    },
  ];
  const result = applyDashboardProposal({
    layout: canvas,
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g1', name: '总览指标' }],
      layout: [
        {
          i: 'card-1',
          name: '监控对象',
          groupId: '不存在的组',
          valueConfig: { chartType: 'single', dataSource: 11, selectedFields: ['total'] },
        },
        {
          i: 'card-new',
          name: '监控实例',
          groupId: '不存在的组',
          valueConfig: { chartType: 'single', dataSource: 12, selectedFields: ['count'] },
        },
      ],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const kept = result.layout.find((item) => item.i === 'card-1');
  const created = result.layout.find((item) => item.i === 'card-new');
  assert.equal(kept && 'groupId' in kept ? kept.groupId : 'missing', 'group-1');
  assert.equal(kept && 'valueConfig' in kept ? kept.valueConfig?.selectedFields?.[0] : '', 'total');
  assert.equal(created && 'groupId' in created ? created.groupId : 'missing', null);
  assert.equal(created && 'valueConfig' in created ? created.valueConfig?.dataSource : 0, 12);
  assert.deepEqual(
    result.skips?.filter((item) => item.reason === 'group-unmatched').map((item) => item.i),
    ['card-1', 'card-new'],
  );
});

test('a title and height delta keeps valueConfig, position, width, and group membership', () => {
  const result = applyDashboardProposal({
    layout: layout(),
    filters: filters(),
    filterValues: { filter_organization: 'org-live' },
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'card-1', name: '故障', h: 6 }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'card-1');
  assert.equal(card && 'name' in card ? card.name : '', '故障');
  assert.equal(card && 'h' in card ? card.h : 0, 6);
  assert.equal(card && 'x' in card ? card.x : -1, 0);
  assert.equal(card && 'y' in card ? card.y : -1, 0);
  assert.equal(card && 'w' in card ? card.w : 0, 3);
  assert.equal(card && 'groupId' in card ? card.groupId : '', 'group-1');
  assert.deepEqual(card && 'valueConfig' in card ? card.valueConfig : {}, layout()[1].valueConfig);
});

test('sets displayLimit on an existing card that never stored it', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'rank-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '告警排行',
      valueConfig: {
        chartType: 'topN',
        dataSource: 4,
        topNLabelField: 'name',
        topNValueField: 'count',
        dataSourceParams: [{ name: 'limit', value: 5 }],
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'rank-1', valueConfig: { displayLimit: 10 } }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'rank-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.equal(card.valueConfig.displayLimit, 10);
  assert.equal(card.valueConfig.dataSource, 4);
  assert.equal(card.valueConfig.dataSourceParams?.[0]?.value, 5);
  assert.equal(card.valueConfig.topNLabelField, 'name');
});

test('keeps a multi-metric proposal value as an array', () => {
  const result = applyDashboardProposal({
    layout: [{
      i: 'metric-1',
      x: 0,
      y: 0,
      w: 8,
      h: 6,
      name: '监控指标',
      valueConfig: {
        chartType: 'line',
        dataSource: 7,
        selectedFields: ['value'],
        dataSourceParams: [{
          name: 'metric_id',
          alias_name: '指标',
          type: 'string',
          value: [12],
          inputConfig: { control: 'select', multiple: true, maxCount: 5 },
        }],
      },
    }],
    filters: [],
    filterValues: {},
    allocateId,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'metric-1',
        valueConfig: {
          dataSourceParams: [{ name: 'metric_id', value: [12, 21] }],
        },
      }],
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const card = result.layout.find((item) => item.i === 'metric-1');
  assert.ok(card && 'valueConfig' in card && card.valueConfig);
  if (!card || !('valueConfig' in card) || !card.valueConfig) return;
  assert.deepEqual(card.valueConfig.dataSourceParams?.[0]?.value, [12, 21]);
});

