import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { buildFiltersFromDashboardLayout } from '../src/app/ops-analysis/(pages)/view/dashBoard/hooks/useDashboardLayoutSync';
import {
  buildFiltersFromScreenItems,
  syncScreenFilterBindings,
} from '../src/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import { buildFiltersFromNodes } from '../src/app/ops-analysis/(pages)/view/topology/utils/namespaceUtils';
import { buildFiltersFromReportSections } from '../src/app/ops-analysis/utils/reportBuilder';
import { buildDefaultFilterBindings } from '../src/app/ops-analysis/utils/widgetDataTransform';
import type {
  DashboardLayoutItem,
  UnifiedFilterDefinition,
} from '../src/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '../src/app/ops-analysis/types/dataSource';
import type { ScreenViewSets } from '../src/app/ops-analysis/types/screen';

const dateRangeDefault = { rangeType: 'last_30_days' } as const;
const dataSource = {
  id: 1,
  params: [
    {
      name: 'period',
      alias_name: 'Period',
      type: 'dateRange',
      filterType: 'filter',
      value: dateRangeDefault,
    },
  ],
} as DatasourceItem;
const staleDefinition: UnifiedFilterDefinition = {
  id: 'period__timeRange',
  key: 'period',
  name: 'Period',
  type: 'timeRange',
  defaultValue: null,
  order: 0,
  enabled: true,
};

const assertDateRangeDefinition = (
  definitions: UnifiedFilterDefinition[],
  host: string,
) => {
  assert.deepEqual(
    definitions.map(({ id, type }) => ({ id, type })),
    [{ id: 'period__dateRange', type: 'dateRange' }],
    `${host} must replace the stale timeRange definition with dateRange`,
  );
  assert.deepEqual(definitions[0].defaultValue, dateRangeDefault);
  assert.equal(Array.isArray(definitions[0].defaultValue), false);
};

const dashboardLayout = [
  {
    i: 'dashboard-widget',
    x: 0,
    y: 0,
    w: 4,
    h: 4,
    name: 'Dashboard widget',
    valueConfig: { dataSource: 1 },
  },
] as DashboardLayoutItem[];
const screenViewSets = {
  viewport: { width: 1920, height: 1080 },
  decorations: {},
  items: [
    {
      id: 'screen-widget',
      type: 'widget',
      chartType: 'line',
      title: 'Screen widget',
      x: 0,
      y: 0,
      w: 4,
      h: 4,
      zIndex: 1,
      valueConfig: {
        dataSource: 1,
        filterBindings: { period__timeRange: true },
      },
    },
  ],
} as ScreenViewSets;
const screenDefinitions = buildFiltersFromScreenItems({
  viewSets: screenViewSets,
  previousDefinitions: [staleDefinition],
  dataSources: [dataSource],
});
const [syncedItem] = syncScreenFilterBindings(screenViewSets, screenDefinitions, [dataSource]).items;
assert.ok('valueConfig' in syncedItem);
assert.deepEqual(
  syncedItem.valueConfig.filterBindings,
  { period__dateRange: true },
  'Screen must remove the stale timeRange binding and restore the dateRange binding',
);

const topologyGraph = {
  getNodes: () => [
    {
      getData: () => ({
        type: 'chart',
        valueConfig: { dataSource: 1 },
      }),
    },
  ],
};
const reportSections = [
  { id: 'report-widget', valueConfig: { name: 'Report widget', dataSource: 1 } },
];
const builders = {
  Dashboard: (dataSources: DatasourceItem[], previousDefinitions: UnifiedFilterDefinition[]) =>
    buildFiltersFromDashboardLayout({ layout: dashboardLayout, dataSources, previousDefinitions }),
  Screen: (dataSources: DatasourceItem[], previousDefinitions: UnifiedFilterDefinition[]) =>
    buildFiltersFromScreenItems({ viewSets: screenViewSets, dataSources, previousDefinitions }),
  Report: (dataSources: DatasourceItem[], previousDefinitions: UnifiedFilterDefinition[]) =>
    buildFiltersFromReportSections(reportSections, previousDefinitions, dataSources),
  Topology: (dataSources: DatasourceItem[], previousDefinitions: UnifiedFilterDefinition[]) =>
    buildFiltersFromNodes(topologyGraph as never, dataSources, previousDefinitions),
};

for (const [host, build] of Object.entries(builders)) {
  const definitions = build([dataSource], [staleDefinition]);
  assertDateRangeDefinition(definitions, host);
  const [date] = definitions;
  assert.notEqual(date.defaultValue, dateRangeDefault);
  for (const defaultValue of [null, 'last_30_days', ['2026-01-01', '2026-01-31']]) {
    assert.equal(build([dataSource], [{ ...date, defaultValue }])[0].defaultValue, null, host);
  }

  const interval = { ...dataSource.params[0], name: 'minutes', type: 'timeRange', value: 60 };
  const previous = { ...date, name: 'Saved', enabled: false, order: 5 };
  const result = build(
    [{ ...dataSource, params: [interval, ...dataSource.params] }],
    [previous, { ...staleDefinition, order: 7 }],
  );
  const added = ['minutes', host === 'Topology' ? 0 : 8, { selectValue: 60 }, true];
  const saved = ['period', 5, dateRangeDefault, false];
  assert.deepEqual(
    result.map(({ key, order, defaultValue, enabled }) => [key, order, defaultValue, enabled]),
    host === 'Topology' ? [added, saved] : [saved, added],
    host,
  );
  assert.equal(result.find(({ key }) => key === 'period')?.name, 'Saved');
}

const topologyDefinitions = buildFiltersFromNodes(
  topologyGraph as never,
  [dataSource],
  [staleDefinition],
);
assert.deepEqual(
  buildDefaultFilterBindings(
    dataSource.params,
    topologyDefinitions,
    { period__timeRange: true },
  ),
  { period__dateRange: true },
  'Topology must remove the stale timeRange binding and restore the dateRange binding',
);

const hostSources = [
  '../src/app/ops-analysis/(pages)/view/dashBoard/hooks/useDashboardLayoutSync.ts',
  '../src/app/ops-analysis/(pages)/view/screen/utils/layoutUtils.ts',
  '../src/app/ops-analysis/(pages)/view/topology/utils/namespaceUtils.ts',
  '../src/app/ops-analysis/utils/reportBuilder.ts',
].map((path) => readFileSync(new URL(path, import.meta.url), 'utf8'));

const builderSource = readFileSync(
  new URL('../src/app/ops-analysis/utils/buildCanvasFilterDefinitions.ts', import.meta.url),
  'utf8',
);
assert.match(builderSource, /validateDateRangeValue\(/);
hostSources.forEach((source) => assert.match(source, /buildCanvasFilterDefinitions\(/));
[builderSource, ...hostSources].forEach((source) => {
  assert.doesNotMatch(source, /resolveDateRange/);
  assert.doesNotMatch(source, /type:\s*['"]string['"]\s*\|\s*['"]timeRange['"]/);
});

console.log('ops analysis date range canvas binding tests passed');
