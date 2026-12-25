import assert from 'node:assert/strict';
import test from 'node:test';
import type { DashboardWidgetLayoutItem, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import { applyDashboardProposal } from '@/app/ops-analysis/utils/applyDashboardProposal';
import { restoreDisplayColumns } from '../columnProbing';
import { applyDashboardWidgetEdit, buildWidgetDraftConfig, buildWidgetSubmitConfig } from '../submitConfig';
import { applyOpenedValueConfigToFormValues, buildOpenedWidgetFormValues } from '../widgetConfigFormState';

const widget = (valueConfig: ValueConfig): DashboardWidgetLayoutItem => ({
  i: 'a', x: 0, y: 0, w: 12, h: 6, name: '用量', valueConfig,
});

const reopen = (item: DashboardWidgetLayoutItem) => applyOpenedValueConfigToFormValues(
  buildOpenedWidgetFormValues(item, { showChartThemeMode: true }), item.valueConfig, undefined,
);

test('单值图接收 AI 局部修改后切换表格，保存再打开保留自定义列和探测列', () => {
  const proposal = applyDashboardProposal({
    layout: [widget({
      chartType: 'single', dataSource: 1, selectedFields: ['cpu'], decimalPlaces: 2,
      singleStyle: { align: 'left' }, scalarCalc: { method: 'sum', field: 'cpu' },
    })],
    filters: [], filterValues: {}, allocateId: () => 'new',
    proposal: { schemaVersion: '1.0', layout: [{ i: 'a', valueConfig: { decimalPlaces: 0 } }] },
  });
  assert.ok(proposal.ok);
  const current = proposal.layout[0];
  assert.ok(current.itemType !== 'group');
  const form = reopen(current);
  assert.equal(form.singleStyle?.align, 'left');
  assert.equal(form.scalarCalcMethod, 'sum');
  assert.equal(form.decimalPlaces, 0);

  const columns = restoreDisplayColumns([
    { key: 'cpu', title: '自定义', visible: true, order: 0, width: 160 },
    { key: 'mem', title: 'mem', visible: true, order: 1 },
  ], [{ key: 'cpu', title: '处理器', value_type: 'number' }], [
    { id: '1', key: 'mem', title: '内存', visible: true, order: 0 },
  ]);
  assert.ok(columns.every(column => column.isDefault));
  const input = {
    values: { ...form, chartType: 'table' }, chartType: 'table',
    showChartThemeMode: true, showTableFilterFields: false, selectedFields: [],
    thresholdColors: [], filterBindings: {}, displayColumns: columns, filterFields: [],
  };
  const { config } = buildWidgetSubmitConfig(input);
  assert.ok(config);
  assert.deepEqual(buildWidgetDraftConfig(input), config);
  const saved = applyDashboardWidgetEdit(proposal.layout, 'a', config)?.[0];
  assert.ok(saved && saved.itemType !== 'group');
  assert.ok(!Object.hasOwn(saved.valueConfig!, 'singleStyle'));
  assert.ok(!Object.hasOwn(saved.valueConfig!, 'scalarCalc'));
  const fields = reopen(JSON.parse(JSON.stringify(saved))).tableConfig?.columns;
  assert.deepEqual(fields?.map(({ title, width }) => [title, width]), [['自定义', 160], ['内存', undefined]]);
});

test('组合图校验失败不产生布局，成功后整组写入，切回单图清除两路来源', () => {
  const old = widget({ chartType: 'single', dataSource: 9, singleStyle: { align: 'left' } });
  const other = { ...old, i: 'b' };
  const values = { name: '合成', chartType: 'composedLineBar' };
  const sources = ['line', 'bar'].map((chartType, i) => ({
    chartType, dataSource: i + 1, dimensionField: 'day', valueField: 'cpu',
    mergeTitle: chartType, x: 6 * i, y: 0, w: 6, h: 4, groupId: null,
  }));
  assert.equal(applyDashboardWidgetEdit([old], 'a', { ...values, sources: [sources[0]] }), undefined);
  const edited = applyDashboardWidgetEdit([old, other], 'a', { ...values, sources });
  assert.ok(edited && edited[0].itemType !== 'group');
  assert.equal(edited[1], other);
  assert.deepEqual(Object.keys(edited[0].valueConfig!), ['chartType', 'sources']);
  assert.deepEqual(reopen(edited[0]).sources?.map(s => [s.dataSource, s.x]), [[1, 0], [2, 6]]);
  const line = applyDashboardWidgetEdit(edited, 'a', { name: '单图', chartType: 'line', dataSource: 1 })?.[0];
  assert.ok(line && line.itemType !== 'group');
  assert.ok(!Object.hasOwn(line.valueConfig!, 'sources'));
  assert.equal(old.valueConfig?.dataSource, 9);
});
