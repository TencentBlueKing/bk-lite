import assert from 'node:assert/strict';
import test from 'node:test';

import type { ScreenItem, ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import { applyScreenProposal } from '../applyScreenProposal';
import { diffScreenWrite } from '../screenWriteDiff';

const widget = (id: string, title: string, frame: 'panel' | 'bare' = 'panel'): ScreenWidgetItem => ({
  id,
  kind: 'widget',
  type: 'widget',
  chartType: 'single',
  title,
  x: 40,
  y: 40,
  w: 440,
  h: 180,
  zIndex: 1,
  valueConfig: {
    chartType: 'single',
    dataSource: 189,
    selectedFields: ['instance_count'],
    appearance: { frame },
  },
});

test('a bare frame stays on the named widget and the other widget is unchanged', () => {
  const before = [widget('host', '主机总数'), widget('pie', '资源类型分布')];
  const applied = applyScreenProposal({
    viewSets: {
      viewport: { width: 1920, height: 1080 },
      items: before,
      decorations: { showTitle: false, showClock: false },
    },
    filters: [],
    filterValues: {},
    proposal: {
      schemaVersion: '1.0',
      items: [{ id: 'host', kind: 'widget', chartType: 'single', valueConfig: { appearance: { frame: 'bare' } } }],
    },
    allocateId: (preferred) => preferred || 'new',
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const host = applied.viewSets.items.find((item) => item.id === 'host') as ScreenWidgetItem;
  const pie = applied.viewSets.items.find((item) => item.id === 'pie') as ScreenWidgetItem;
  assert.equal(host.valueConfig.appearance?.frame, 'bare');
  assert.equal(host.valueConfig.dataSource, 189);
  assert.deepEqual(host.valueConfig.selectedFields, ['instance_count']);
  assert.equal(pie.valueConfig.appearance?.frame, 'panel');
  assert.equal(pie.title, '资源类型分布');
  assert.deepEqual(diffScreenWrite(
    { schemaVersion: '1.0', items: [{ id: 'host', valueConfig: { appearance: { frame: 'bare' } } }] },
    before,
    applied.viewSets.items,
  ), []);
});

test('a frame the editor does not accept is reported with panel and bare', () => {
  const before = [widget('host', '主机总数')];
  const proposal = {
    schemaVersion: '1.0',
    items: [{
      id: 'host',
      title: '主机总数',
      valueConfig: { appearance: { frame: 'none' as 'panel' } },
    }],
  };
  const corrections = diffScreenWrite(proposal, before, before);
  assert.deepEqual(corrections, [{
    i: 'host',
    name: '主机总数',
    field: 'valueConfig.appearance.frame',
    values: ['panel', 'bare'],
  }]);
});

test('a new widget without an id is not reported as a missing frame', () => {
  const before = [widget('host', '主机总数')];
  const created = widget('generated', '新增', 'bare');
  const corrections = diffScreenWrite(
    {
      schemaVersion: '1.0',
      items: [{ kind: 'widget', chartType: 'single', valueConfig: { appearance: { frame: 'bare' } } }],
    },
    before,
    [...before, created],
  );
  assert.deepEqual(corrections, []);
});

test('an illegal frame without an id is still reported', () => {
  const before = [widget('host', '主机总数')];
  const corrections = diffScreenWrite(
    { schemaVersion: '1.0', items: [{ valueConfig: { appearance: { frame: 'none' as 'panel' } } }] },
    before,
    before,
  );
  assert.deepEqual(corrections, [{
    field: 'valueConfig.appearance.frame',
    values: ['panel', 'bare'],
  }]);
});

test('a decoration title that did not become a title frame is reported as titleFrame', () => {
  const before: ScreenItem[] = [widget('host', '主机总数')];
  const corrections = diffScreenWrite(
    { schemaVersion: '1.0', decorations: { showTitle: true, title: 'CMDB 资源概览' } },
    before,
    before,
  );
  assert.deepEqual(corrections, [{
    field: 'kind',
    values: ['titleFrame'],
    name: 'CMDB 资源概览',
  }]);
});
