import assert from 'node:assert/strict';
import test from 'node:test';

import { widgetContractDigest } from '@/app/ops-analysis/utils/applyDashboardProposal';
import { applyBarLineGuides } from '@/app/ops-analysis/utils/barLineGuides';
import { ChartDataTransformer } from '@/app/ops-analysis/utils/chartDataTransform';
import {
  applyChartDisplay,
  presentBar,
  readChartDisplay,
} from '@/app/ops-analysis/utils/chartDisplay';
import { formatVisibleChartValue } from '@/app/ops-analysis/utils/chartValueFormat';
import {
  activeOverlayFields,
  persistLineBarFormFields,
  persistLineBarOverlay,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  dashOverlayValueSplits,
  lineBarTooltipMarkerRadius,
  OVERLAY_CATEGORY_LABEL_INTERVAL,
  overlayDashedPointer,
  overlayLegendMark,
  overlaySeriesStack,
  planLineBarYAxis,
  presentConfiguredLineBar,
  restyleOverlayComboSeries,
} from '@/app/ops-analysis/utils/lineBarOverlay';
import { buildLineBarSeries, lineBarSeriesKeys, type LineBarSeriesStyle } from '@/app/ops-analysis/utils/lineBarSeries';
import * as echarts from 'echarts';
import { buildLineBarCsvTable } from '@/app/ops-analysis/utils/widgetCsvExport';
import { isMergeableLineBarConfig, listMergeCandidates } from '@/app/ops-analysis/composedLineBar/merge';
import { buildDashboardWidgetMenuKeys } from '@/app/ops-analysis/utils/widgetCsvMenu';
import { buildWidgetSubmitConfig } from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import { mergeScreenWidgetValueConfig } from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import {
  applyOpenedValueConfigToFormValues,
  buildOpenedWidgetFormValues,
} from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
import type { DashboardLayoutItem } from '@/app/ops-analysis/types/dashBoard';

const style: LineBarSeriesStyle = {
  scale: (value) => value,
  scaleFloat: (value) => value,
  usesScreenChartTheme: false,
  lineWidth: 2,
  lineOpacity: 1,
  lineShadowBlur: 0,
  lineShadowColor: 'transparent',
  panelBg: '#fff',
  barShadowBlur: 0,
  barShadowColor: 'transparent',
};

const rows = [
  { month: '三月', created: 2, desk: 1, defect: 4 },
  { month: '一月', created: 9, desk: 3, defect: 1 },
  { month: '二月', created: 4, desk: 8, defect: 1 },
];

const mapping = {
  dimensionField: 'month',
  valueField: 'created',
  overlayFields: ['desk', 'defect'],
};

test('overlay values may repeat the main metric and ignore the category column', () => {
  assert.deepEqual(
    activeOverlayFields({
      dimensionField: 'month',
      valueFields: ['created'],
      overlayFields: ['created', 'month', 'desk', 'desk'],
    }),
    ['created', 'desk'],
  );
  assert.deepEqual(
    activeOverlayFields({
      dimensionField: 'month',
      valueField: 'created',
      seriesField: 'stage',
      overlayFields: ['desk'],
    }),
    ['desk'],
  );
});

test('saving still requires a category and one main value', () => {
  const onlyOverlay = buildWidgetSubmitConfig({
    showChartThemeMode: false,
    showTableFilterFields: false,
    selectedFields: [],
    thresholdColors: [],
    filterBindings: {},
    displayColumns: [],
    filterFields: [],
    actions: [],
    chartType: 'line',
    values: {
      name: '工单',
      chartType: 'line',
      dimensionField: 'month',
      overlayFields: ['desk'],
    },
  });
  assert.equal(onlyOverlay.error, 'chartRoleFieldsRequired');

  const bareOverlay = buildWidgetSubmitConfig({
    showChartThemeMode: false,
    showTableFilterFields: false,
    selectedFields: [],
    thresholdColors: [],
    filterBindings: {},
    displayColumns: [],
    filterFields: [],
    actions: [],
    chartType: 'line',
    values: {
      name: '工单',
      chartType: 'line',
      overlayFields: ['count', 'desk'],
      overlaySeriesField: 'os',
      overlayRightAxis: true,
      overlayUnit: '次',
    },
  });
  assert.equal(bareOverlay.error, undefined);
  assert.equal(bareOverlay.config?.overlayFields, undefined);
  assert.equal(bareOverlay.config?.overlaySeriesField, undefined);
  assert.equal(bareOverlay.config?.overlayRightAxis, undefined);
  assert.equal(bareOverlay.config?.overlayUnit, undefined);
  assert.equal('overlayFields' in (bareOverlay.config ?? {}), false);
  assert.equal('overlayRightAxis' in (bareOverlay.config ?? {}), false);

  const saved = buildWidgetSubmitConfig({
    showChartThemeMode: false,
    showTableFilterFields: false,
    selectedFields: [],
    thresholdColors: [],
    filterBindings: {},
    displayColumns: [],
    filterFields: [],
    actions: [],
    chartType: 'line',
    values: {
      name: '工单',
      chartType: 'line',
      dimensionField: 'month',
      valueField: 'created',
      overlayFields: ['desk'],
      overlayRightAxis: true,
      overlayUnit: '次',
      overlayDecimalPlaces: 1,
    },
  });
  assert.equal(saved.error, undefined);
  assert.equal(saved.config?.valueFields, undefined);
  assert.equal(saved.config?.valueField, 'created');
  assert.deepEqual(saved.config?.overlayFields, ['desk']);
  assert.equal(saved.config?.overlayRightAxis, true);
  assert.equal(saved.config?.overlayUnit, '次');
  assert.equal(saved.config?.overlayDecimalPlaces, 1);
});

test('a main series field no longer clears the overlay', () => {
  const saved = persistLineBarOverlay({
    dimensionField: 'month',
    valueFields: ['created'],
    seriesField: 'stage',
    overlayFields: ['created', 'desk'],
    overlaySeriesField: 'team',
    overlayRightAxis: true,
    overlayUnit: '次',
  });
  assert.deepEqual(saved.overlayFields, ['created', 'desk']);
  assert.equal(saved.overlaySeriesField, undefined);
  assert.equal(saved.overlayRightAxis, true);
  const withSeries = persistLineBarOverlay({
    dimensionField: 'month',
    valueField: 'created',
    seriesField: 'stage',
    overlayFields: ['desk'],
    overlaySeriesField: 'team',
  });
  assert.deepEqual(withSeries.overlayFields, ['desk']);
  assert.equal(withSeries.overlaySeriesField, 'team');
  const conflict = buildWidgetSubmitConfig({
    showChartThemeMode: false,
    showTableFilterFields: false,
    selectedFields: [],
    thresholdColors: [],
    filterBindings: {},
    displayColumns: [],
    filterFields: [],
    actions: [],
    chartType: 'line',
    values: {
      name: '工单',
      chartType: 'line',
      dimensionField: 'month',
      valueField: 'created',
      overlayFields: ['desk', 'defect'],
      overlaySeriesField: 'team',
    },
  });
  assert.equal(conflict.error, 'lineBarSeriesFieldConflict');
  const main = persistLineBarFormFields({
    dimensionField: 'month',
    valueField: 'created',
  });
  assert.equal('fields' in main && main.fields.valueFields, undefined);
});

test('opening a legacy valueField does not invent valueFields', () => {
  const valueConfig = {
    chartType: 'line' as const,
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    overlayRightAxis: true as const,
  };
  const opened = applyOpenedValueConfigToFormValues(
    buildOpenedWidgetFormValues({
      i: 'chart',
      x: 0,
      y: 0,
      w: 4,
      h: 4,
      name: '工单',
      valueConfig,
    }, { showChartThemeMode: false }),
    valueConfig,
    undefined,
  );
  assert.equal(opened.valueFields, undefined);
  assert.deepEqual(opened.overlayFields, ['desk']);
  assert.equal(opened.overlayRightAxis, true);
});

test('wide overlay keeps the main series first and tags the other columns', () => {
  const chart = ChartDataTransformer.transformToLineBarData(rows, mapping);
  assert.deepEqual(chart.series?.map((series) => series.name), ['created', 'desk', 'defect']);
  assert.deepEqual(chart.series?.map((series) => series.overlay === true), [false, true, true]);
  assert.equal(chart.values, undefined);
});

test('the same metric can be both a line and a bar with different colors', () => {
  const chart = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'month',
    valueFields: ['created'],
    overlayFields: ['created'],
  });
  assert.deepEqual(chart.series?.map((series) => series.name), ['created', 'created']);
  assert.deepEqual(chart.series?.map((series) => series.overlay === true), [false, true]);
  assert.deepEqual(chart.series?.[0]?.data, [2, 9, 4]);
  assert.deepEqual(chart.series?.[1]?.data, [2, 9, 4]);
  const painted = buildLineBarSeries({
    data: chart,
    role: 'line',
    overlayRole: 'bar',
    palette: ['#111111', '#222222'],
    singleSeriesName: 'value',
    style,
  });
  restyleOverlayComboSeries(painted, {
    plotWidth: 640,
    categoryCount: chart.categories.length,
    palette: ['#111111', '#222222'],
  });
  assert.equal(painted[0]?.itemStyle?.color, '#111111');
  assert.equal(painted[1]?.itemStyle?.color, '#222222');
  assert.notEqual(painted[0]?.itemStyle?.color, painted[1]?.itemStyle?.color);
  assert.notEqual(painted[0]?.name, painted[1]?.name);
  assert.equal(painted[0]?.displayName, 'created');
  assert.equal(painted[1]?.displayName, 'created');
  assert.equal(painted[0]?.type, 'line');
  assert.equal(painted[1]?.type, 'bar');
  assert.deepEqual(lineBarSeriesKeys([
    { name: 'created', id: 'main:created' },
    { name: 'desk', id: 'overlay:desk' },
  ]), ['created', 'desk']);
});

test('overlay can split by its own series field, including a different one from the main chart', () => {
  const longRows = [
    { month: '一月', created: 1, team: '甲', owner: '甲', desk: 3 },
    { month: '一月', created: 1, team: '乙', owner: '乙', desk: 4 },
    { month: '二月', created: 2, team: '甲', owner: '甲', desk: 5 },
  ];
  const overlaySeries = ChartDataTransformer.transformToLineBarData(longRows, {
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    overlaySeriesField: 'team',
  });
  assert.deepEqual(overlaySeries.categories, ['一月', '二月']);
  assert.deepEqual(overlaySeries.series?.map((series) => [series.name, series.overlay === true]), [
    ['created', false],
    ['甲', true],
    ['乙', true],
  ]);
  assert.deepEqual(overlaySeries.series?.[0]?.data, [2, 2]);
  assert.deepEqual(overlaySeries.series?.[1]?.data, [3, 5]);
  assert.deepEqual(overlaySeries.series?.[2]?.data, [4, null]);
  const blankCell = ChartDataTransformer.transformToLineBarData([
    { month: '一月', created: 1, team: '甲', desk: 3 },
    { month: '一月', created: '', team: '乙', desk: 4 },
    { month: '二月', created: 2, team: '甲', desk: 5 },
  ], {
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    overlaySeriesField: 'team',
  });
  assert.deepEqual(blankCell.series?.[0]?.data, [1, 2]);
  const disagreed = ChartDataTransformer.transformToLineBarData([
    { month: '一月', created: 1, team: '甲' },
    { month: '一月', created: 9, team: '乙' },
  ], {
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['created'],
    overlaySeriesField: 'team',
  });
  assert.deepEqual(disagreed.series?.[0]?.data, [10]);
  const bothSeries = ChartDataTransformer.transformToLineBarData(longRows, {
    dimensionField: 'month',
    valueField: 'created',
    seriesField: 'owner',
    overlayFields: ['desk'],
    overlaySeriesField: 'team',
  });
  assert.deepEqual(bothSeries.series?.map((series) => [series.name, series.overlay === true]), [
    ['甲', false],
    ['乙', false],
    ['甲', true],
    ['乙', true],
  ]);
  assert.deepEqual(bothSeries.series?.[0]?.data, [1, 2]);
  assert.deepEqual(bothSeries.series?.[2]?.data, [3, 5]);
  const mainSeriesOnly = ChartDataTransformer.transformToLineBarData(longRows, {
    dimensionField: 'month',
    valueField: 'created',
    seriesField: 'owner',
    overlayFields: ['desk'],
  });
  assert.deepEqual(mainSeriesOnly.series?.map((series) => series.overlay === true), [false, false, true]);
  assert.equal(mainSeriesOnly.series?.find((series) => series.overlay)?.name, 'desk');
});

test('an unsplit side sums each category when the other side splits by series', () => {
  const rows = [
    { business: '支付', os: 'linux', count: 10 },
    { business: '支付', os: 'windows', count: 30 },
    { business: '支付', os: 'mac', count: '' },
    { business: '订单', os: 'linux', count: 5 },
  ];
  const overlaySums = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'business',
    valueField: 'count',
    seriesField: 'os',
    overlayFields: ['count'],
  });
  assert.deepEqual(overlaySums.categories, ['支付', '订单']);
  assert.deepEqual(
    overlaySums.series?.filter((series) => series.overlay !== true).map((series) => series.name),
    ['linux', 'windows', 'mac'],
  );
  assert.deepEqual(overlaySums.series?.find((series) => series.overlay)?.name, 'count');
  assert.deepEqual(overlaySums.series?.find((series) => series.overlay)?.data, [40, 5]);
  assert.deepEqual(overlaySums.series?.find((series) => series.name === 'linux' && !series.overlay)?.data, [10, 5]);

  const mainSums = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'business',
    valueField: 'count',
    overlayFields: ['count'],
    overlaySeriesField: 'os',
  });
  assert.deepEqual(mainSums.series?.[0]?.name, 'count');
  assert.equal(mainSums.series?.[0]?.overlay, undefined);
  assert.deepEqual(mainSums.series?.[0]?.data, [40, 5]);
  assert.deepEqual(
    mainSums.series?.filter((series) => series.overlay).map((series) => series.name),
    ['linux', 'windows', 'mac'],
  );
});

test('several value fields follow the same row and sum rules as one value field', () => {
  const rows = [
    { business: '支付', os: 'linux', count: 10, desk: 1 },
    { business: '支付', os: 'windows', count: 30, desk: 4 },
    { business: '订单', os: 'linux', count: 5, desk: 2 },
  ];
  const plain = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'business',
    valueField: 'count',
  });
  const rowed = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'business',
    valueField: 'count',
    overlayFields: ['count', 'desk'],
  });
  assert.deepEqual(rowed.categories, plain.categories);
  assert.deepEqual(rowed.series?.[0]?.data, plain.values);
  assert.deepEqual(rowed.series?.[0]?.data, [10, 30, 5]);
  assert.deepEqual(rowed.series?.filter((series) => series.overlay).map((series) => [series.name, series.data]), [
    ['count', [10, 30, 5]],
    ['desk', [1, 4, 2]],
  ]);

  const summed = ChartDataTransformer.transformToLineBarData(rows, {
    dimensionField: 'business',
    valueField: 'count',
    seriesField: 'os',
    overlayFields: ['count', 'desk'],
  });
  assert.deepEqual(summed.categories, ['支付', '订单']);
  assert.deepEqual(summed.series?.filter((series) => series.overlay).map((series) => [series.name, series.data]), [
    ['count', [40, 5]],
    ['desk', [5, 2]],
  ]);
  assert.deepEqual(summed.series?.find((series) => series.name === 'linux')?.data, [10, 5]);
});

test('a time category skips count and sort for the overlaid chart', () => {
  const timed = [
    { month: '2024-03', created: 1, desk: 9 },
    { month: '2024-01', created: 8, desk: 1 },
  ];
  const source = {
    chartType: 'line' as const,
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    displayLimit: 1,
    sortByValue: true as const,
  };
  const chart = ChartDataTransformer.transformToLineBarData(timed, source);
  const presented = presentConfiguredLineBar(chart, source, {
    rawData: timed,
    mapping: source,
    otherName: '其他',
    chartType: 'line',
  });
  assert.deepEqual(presented.categories, chart.categories);
  assert.equal(presented.categories.includes('其他'), false);
});

test('discrete categories sort by the bar totals and the line follows', () => {
  const chart = ChartDataTransformer.transformToLineBarData(rows, mapping);
  const presented = presentBar(chart, { sortByValue: true }, {
    rawData: rows,
    mapping,
    otherName: '其他',
    barSeries: (series) => series.overlay === true,
  });
  assert.deepEqual(presented.categories, ['二月', '三月', '一月']);
  const line = presented.series?.find((series) => series.name === 'created');
  assert.deepEqual(line?.data, [4, 2, 9]);
});

test('the other bucket sums bars only and the line has no point there', () => {
  const chart = ChartDataTransformer.transformToLineBarData(rows, mapping);
  const presented = presentBar(chart, { displayLimit: 1, sortByValue: true }, {
    rawData: rows,
    mapping,
    otherName: '其他',
    barSeries: (series) => series.overlay === true,
  });
  assert.deepEqual(presented.categories, ['二月', '其他']);
  const desk = presented.series?.find((series) => series.name === 'desk');
  const defect = presented.series?.find((series) => series.name === 'defect');
  const line = presented.series?.find((series) => series.name === 'created');
  assert.equal(desk?.data[1], 4);
  assert.equal(defect?.data[1], 5);
  assert.equal(line?.data[1], null);
  assert.equal(line?.points?.length, 1);
});

test('overlay series take the other shape, the right axis, and stack only on bars', () => {
  const chart = ChartDataTransformer.transformToLineBarData(rows, mapping);
  const painted = buildLineBarSeries({
    data: chart,
    role: 'line',
    overlayRole: 'bar',
    palette: ['#111111', '#222222', '#333333'],
    singleSeriesName: 'value',
    style,
  });
  assert.deepEqual(painted.map((series) => series.type), ['line', 'bar', 'bar']);
  const plan = planLineBarYAxis({
    chartType: 'line',
    series: chart.series || [],
    rightAxis: true,
  });
  painted.forEach((series, index) => {
    series.yAxisIndex = plan.yAxisIndex[index];
  });
  assert.deepEqual(painted.map((series) => series.yAxisIndex), [0, 1, 1]);
  const option = {
    series: painted,
    yAxis: {},
    yAxes: [{}, {}],
  };
  applyBarLineGuides(option, {
    chart: 'line',
    display: {
      stackBars: true,
      referenceLines: [{ name: '基线', value: 3 as never }],
    },
    data: chart,
    seriesStack: overlaySeriesStack(painted, true),
    scale: (value) => value,
    scaleFloat: (value) => value,
  });
  assert.equal(option.series[0]?.stack, undefined);
  assert.equal(option.series[1]?.stack, 'total');
  assert.equal(option.series[2]?.stack, 'total');
  const guide = option.series.find((series) => series.id === 'ops-reference-guide');
  assert.equal(guide?.yAxisIndex, 0);
  assert.equal(lineBarTooltipMarkerRadius('bar', 2), '2px');
  assert.equal(lineBarTooltipMarkerRadius('line', 2), '50%');
});

test('an overlay with the right axis off does not take the 20x split', () => {
  const series = [
    { data: [1, 2] },
    { data: [100, 80] },
  ];
  const auto = planLineBarYAxis({ chartType: 'line', series, rightAxis: false });
  assert.equal(auto.mode, 'auto');
  assert.deepEqual(auto.yAxisIndex, [1, 0]);
  const held = planLineBarYAxis({
    chartType: 'line',
    series: [
      { overlay: false, data: [1, 2] },
      { overlay: true, data: [100, 80] },
    ],
    rightAxis: false,
  });
  assert.equal(held.mode, 'single');
  assert.deepEqual(held.yAxisIndex, [0, 0]);
  const opened = planLineBarYAxis({
    chartType: 'line',
    series: [
      { overlay: false, data: [1, 2] },
      { overlay: true, data: [100, 80] },
    ],
    rightAxis: true,
  });
  assert.equal(opened.mode, 'overlay');
  assert.deepEqual(opened.yAxisIndex, [0, 1]);
  assert.equal(planLineBarYAxis({
    chartType: 'bar',
    series,
    rightAxis: false,
  }).mode, 'single');
});

test('a line without overlay still drops bar-side slots, and keeps them once overlay is set', () => {
  const line: Record<string, unknown> = { stackBars: true, displayLimit: 2 };
  applyChartDisplay(line, {
    chartType: 'line',
    stackBars: true,
    displayLimit: 2,
  });
  assert.equal('stackBars' in line, false);
  const overlaid: Record<string, unknown> = {};
  applyChartDisplay(overlaid, {
    chartType: 'line',
    overlayFields: ['desk'],
    stackBars: true,
    displayLimit: 2,
    sortByValue: true,
  });
  assert.equal(overlaid.stackBars, true);
  assert.equal(overlaid.displayLimit, 2);
  assert.equal(readChartDisplay({
    chartType: 'line',
    overlayFields: ['desk'],
    stackBars: true,
  }).stackBars, true);
  assert.equal(readChartDisplay({
    chartType: 'line',
    seriesField: 'stage',
    overlayFields: ['desk'],
    stackBars: true,
  }).stackBars, true);
});

test('charts that already overlay are not merge candidates and cannot start a merge', () => {
  const layout: DashboardLayoutItem[] = [
    {
      i: 'a',
      x: 0,
      y: 0,
      w: 4,
      h: 4,
      name: '主图',
      valueConfig: {
        chartType: 'line',
        dimensionField: 'month',
        valueField: 'created',
        overlayFields: ['desk'],
      },
    },
    {
      i: 'b',
      x: 4,
      y: 0,
      w: 4,
      h: 4,
      name: '对照',
      valueConfig: {
        chartType: 'bar',
        dimensionField: 'month',
        valueField: 'created',
      },
    },
  ];
  assert.equal(isMergeableLineBarConfig(layout[0]?.valueConfig), false);
  assert.equal(isMergeableLineBarConfig(layout[1]?.valueConfig), true);
  assert.equal(buildDashboardWidgetMenuKeys({
    surface: 'dashboard',
    isEditMode: true,
    chartType: 'line',
    valueConfig: layout[0]?.valueConfig,
  }).includes('merge'), false);
  assert.deepEqual(listMergeCandidates(layout, 'b'), []);
  assert.deepEqual(listMergeCandidates(layout, 'a'), [
    { id: 'b', title: '对照', chartType: 'bar' },
  ]);
});

test('csv keeps one column per series and formats the right axis on its own', () => {
  const table = buildLineBarCsvTable(rows, {
    chartType: 'line',
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    overlayRightAxis: true,
    overlayUnit: '次',
    unit: '单',
  }, {
    dimension: '维度',
    time: '时间',
    value: '数值',
    seriesValue: '系列',
    other: '其他',
  });
  assert.deepEqual(table.headers, ['month', 'created (单)', 'desk (次)']);
  const repeated = buildLineBarCsvTable(rows, {
    chartType: 'line',
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['created'],
  }, {
    dimension: '维度',
    time: '时间',
    value: '数值',
    seriesValue: '系列',
    other: '其他',
  });
  assert.deepEqual(repeated.headers, ['month', 'created', 'created 2']);
  assert.equal(table.rows[0]?.[1], formatVisibleChartValue(2, { unit: '单' }));
  assert.equal(table.rows[0]?.[2], formatVisibleChartValue(1, { unit: '次' }));
});

test('screen save deletes a cleared overlay field', () => {
  const saved = mergeScreenWidgetValueConfig({
    chartType: 'line',
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: ['desk'],
    overlaySeriesField: 'team',
    overlayRightAxis: true,
    overlayUnit: '次',
  }, {
    name: '工单',
    chartType: 'line',
    dimensionField: 'month',
    valueField: 'created',
    overlayFields: [],
    overlayRightAxis: false,
  }, 'line');
  assert.equal('overlayFields' in saved, false);
  assert.equal('overlaySeriesField' in saved, false);
  assert.equal('overlayRightAxis' in saved, false);
  assert.equal('overlayUnit' in saved, false);
});

test('month-grain categories stay YYYY-MM and day or hour grain does not collapse', () => {
  assert.equal(ChartDataTransformer.formatTimeValue('2024-01'), '2024-01');
  assert.equal(ChartDataTransformer.formatTimeValue('2024/1'), '2024-01');
  const day = ChartDataTransformer.formatTimeValue('2024-01-15');
  assert.match(day, /^2024-01-15/);
  const hour = ChartDataTransformer.formatTimeValue('2024-01-15 13:05:00');
  assert.equal(hour.includes('2024-01-15') && hour.endsWith('2024-01'), false);
  assert.notEqual(hour, '2024-01');
  const chart = ChartDataTransformer.transformToLineBarData(
    [
      { month: '2024-01', created: 1 },
      { month: '2024-02', created: 2 },
    ],
    { dimensionField: 'month', valueField: 'created' },
  );
  assert.deepEqual(chart.categories, ['2024-01', '2024-02']);
});

test('overlay lines drop the area fill and use hollow dots; a pure line keeps the area', () => {
  const pure = buildLineBarSeries({
    data: { categories: ['2024-01'], values: [1] },
    role: 'line',
    palette: ['#111111'],
    singleSeriesName: 'value',
    style,
  });
  assert.ok(pure[0]?.areaStyle);
  assert.equal(pure[0]?.itemStyle?.color, undefined);
  const pureBar = buildLineBarSeries({
    data: { categories: ['2024-01'], values: [4] },
    role: 'bar',
    palette: ['#111111'],
    singleSeriesName: 'value',
    style,
  });
  assert.equal(pureBar[0]?.itemStyle?.color, undefined);

  const mixed = buildLineBarSeries({
    data: {
      categories: ['2024-01', '2024-02'],
      series: [
        { name: 'bars', data: [1, 2] },
        { name: 'lines', data: [3, 4], overlay: true },
      ],
    },
    role: 'bar',
    overlayRole: 'line',
    palette: ['#111111', '#222222'],
    singleSeriesName: 'value',
    style,
  });
  restyleOverlayComboSeries(mixed, {
    plotWidth: 640,
    categoryCount: 2,
    palette: ['#111111', '#222222'],
  });
  assert.equal('areaStyle' in (mixed[1] ?? {}), false);
  assert.equal(mixed[1]?.symbol, 'emptyCircle');
  assert.equal(mixed[1]?.showSymbol, true);
  assert.ok((mixed[1]?.z ?? 0) > (mixed[0]?.z ?? 0));
  assert.equal(mixed[0]?.type, 'bar');
  assert.equal(mixed[0]?.itemStyle?.color, '#111111');
  assert.equal(mixed[1]?.itemStyle?.color, '#222222');
  assert.equal(mixed[1]?.lineStyle?.color, '#222222');

  const palette = ['#5470C6', '#91CC75', '#FAC858', '#EE6666'];
  const screenStyle = { ...style, usesScreenChartTheme: true, barShadowBlur: 8, barShadowColor: '#123456' };
  const combo = buildLineBarSeries({
    data: {
      categories: ['2024-08'],
      series: [
        { name: '新建工单数', data: [300] },
        { name: '服务台处理', data: [110] },
        { name: '产品缺陷', data: [30], overlay: true },
        { name: '开发修复', data: [6000], overlay: true },
      ],
    },
    role: 'line',
    overlayRole: 'bar',
    palette,
    singleSeriesName: 'value',
    style: screenStyle,
  });
  const untouchedBar = combo[2]?.itemStyle?.borderRadius;
  restyleOverlayComboSeries(combo, {
    plotWidth: 640,
    categoryCount: 1,
    palette,
  });
  combo.forEach((series, index) => {
    assert.equal(series.itemStyle?.color, palette[index]);
  });
  assert.equal(combo[0]?.lineStyle?.color, palette[0]);
  assert.equal(combo[1]?.lineStyle?.color, palette[1]);
  assert.equal('areaStyle' in (combo[0] ?? {}), false);
  assert.deepEqual(combo[2]?.itemStyle?.borderRadius, untouchedBar);
  assert.equal(combo[3]?.itemStyle?.shadowBlur, 8);
  assert.equal(combo[3]?.itemStyle?.shadowColor, '#123456');
  const legendColors = palette.slice(0, combo.length);
  legendColors.forEach((color, index) => {
    assert.equal(combo[index]?.itemStyle?.color, color);
  });
  assert.equal(overlayLegendMark('line'), 'line');
  assert.equal(overlayLegendMark('bar'), undefined);
  assert.equal(OVERLAY_CATEGORY_LABEL_INTERVAL, 'auto');
  const yAxis = [
    { splitLine: { show: true, lineStyle: { type: 'solid', color: '#ccc' } } },
    { splitLine: { show: true, lineStyle: { type: 'solid' } } },
  ];
  dashOverlayValueSplits(yAxis);
  assert.equal(yAxis[0]?.splitLine.lineStyle.type, 'dashed');
  assert.equal(yAxis[1]?.splitLine.show, false);
  assert.equal(overlayDashedPointer('#888', 1).type, 'line');
  assert.equal(overlayDashedPointer('#888', 1).lineStyle.type, 'dashed');
});

test('a long table with no series on either side keeps every row, matching the chart without overlay', () => {
  const longRows = [
    { business: '支付', count: 10 },
    { business: '支付', count: 30 },
    { business: '订单', count: 5 },
  ];
  const plain = ChartDataTransformer.transformToLineBarData(longRows, {
    dimensionField: 'business',
    valueField: 'count',
  });
  const overlaid = ChartDataTransformer.transformToLineBarData(longRows, {
    dimensionField: 'business',
    valueField: 'count',
    overlayFields: ['count'],
  });
  assert.deepEqual(plain.values, [10, 30, 5]);
  assert.deepEqual(overlaid.series?.map((series) => series.overlay === true), [false, true]);
  assert.deepEqual(overlaid.series?.[0]?.data, [10, 30, 5]);
  assert.deepEqual(overlaid.series?.[1]?.data, [10, 30, 5]);
  assert.deepEqual(overlaid.categories, plain.categories);
});

test('turning the right axis off still leaves yAxis 0 for every series', () => {
  const xAxis = { type: 'category' as const, data: ['支付', '订单'] };
  const open = {
    xAxis,
    yAxis: [{ type: 'value' as const }, { type: 'value' as const }],
    series: [
      { id: 'main:count', name: 'main:count', type: 'bar' as const, data: [10, 5], yAxisIndex: 0 },
      { id: 'overlay:count', name: 'overlay:count', type: 'line' as const, data: [10, 5], yAxisIndex: 1 },
    ],
    legend: { show: false, selected: {} },
  };
  const closed = {
    xAxis,
    yAxis: { type: 'value' as const },
    series: [
      { id: 'main:count', name: 'main:count', type: 'bar' as const, data: [10, 5], yAxisIndex: 0 },
      { id: 'overlay:count', name: 'overlay:count', type: 'line' as const, data: [10, 5], yAxisIndex: 0 },
    ],
    legend: { show: false, selected: {} },
  };
  const chart = echarts.init(null, null, { renderer: 'svg', ssr: true, width: 400, height: 300 });
  try {
    chart.setOption(open);
    chart.renderToSVGString();
    chart.setOption(closed, { notMerge: false, replaceMerge: ['series', 'xAxis', 'yAxis', 'legend'] });
    chart.renderToSVGString();
    assert.equal(chart.getModel().getComponent('yAxis', 0) != null, true);
    assert.equal(chart.getModel().getSeriesCount(), 2);
  } finally {
    chart.dispose();
  }
});

test('the contract digest changes when an overlay field changes', () => {
  const base = {
    chartType: 'line' as const,
    dimensionField: 'month',
    valueField: 'created',
  };
  assert.notEqual(
    widgetContractDigest(base),
    widgetContractDigest({ ...base, overlayFields: ['desk'] }),
  );
  assert.notEqual(
    widgetContractDigest({ ...base, overlayFields: ['desk'] }),
    widgetContractDigest({ ...base, overlayFields: ['desk'], overlayRightAxis: true }),
  );
  assert.notEqual(
    widgetContractDigest({ ...base, overlayFields: ['desk'] }),
    widgetContractDigest({ ...base, overlayFields: ['desk'], overlaySeriesField: 'team' }),
  );
});
