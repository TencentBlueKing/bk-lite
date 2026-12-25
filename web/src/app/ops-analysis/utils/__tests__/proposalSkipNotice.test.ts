import assert from 'node:assert/strict';
import test from 'node:test';

import zh from '@/app/ops-analysis/locales/zh.json';
import {
  explainProposalSkips,
  optionsSourceSkipKept,
  proposalSkipMessageParts,
} from '@/app/ops-analysis/utils/proposalSkipNotice';

const translate = (key: string, values: Record<string, string>) => {
  const [section, name] = key.split('.');
  const catalog = zh as Record<string, Record<string, string>>;
  const template = catalog[section]?.[name] || '';
  return template.replace(/\{(\w+)\}/g, (_, token: string) => values[token] ?? '');
};

const sentence = (skip: Parameters<typeof proposalSkipMessageParts>[0]) => (
  proposalSkipMessageParts(skip).map((part) => translate(part.key, part.values)).join('')
);

test('a skipped new chart names the card, the reason, and a card that was removed', () => {
  const text = sentence({
    i: 'radar-new',
    name: '新雷达',
    reason: 'radar-required',
    kept: false,
    removed: [{ i: 'old-line', name: '旧趋势' }],
  });
  assert.match(text, /新雷达 \(radar-new\)/);
  assert.match(text, /缺少指标或成对的数组字段，没有加上/);
  assert.match(text, /旧趋势 \(old-line\) 已被去掉/);
});

test('an existing card that stays unchanged says it was not modified', () => {
  const text = sentence({
    i: 'trend-1',
    name: '趋势',
    reason: 'radar-required',
    kept: true,
  });
  assert.match(text, /趋势 \(trend-1\)/);
  assert.match(text, /没有改上，仍保持原样/);
  assert.equal(text.includes('已被去掉'), false);
});

test('an illegal upstream uses the editor sentence and names the filter or parameter', () => {
  assert.equal(
    sentence({ i: 'device_id__string', name: '设备', reason: 'query-concat', kept: true }),
    '设备 (device_id__string) 查询入参只能整段引用，不能和字面量拼接，没有改上这条上游。',
  );
  assert.equal(
    sentence({ i: 'card-9', name: 'device_id', reason: 'query-missing', kept: true, ref: 'room_id' }),
    'device_id (card-9) 引用的参数不存在：room_id，没有改上这条上游。',
  );
  assert.equal(
    sentence({ i: 'port_id__string', name: '端口', reason: 'query-depth', kept: true, path: '机房 → 设备 → 机架 → 端口' }),
    '端口 (port_id__string) 查询入参依赖超过 3 级：机房 → 设备 → 机架 → 端口，没有改上这条上游。',
  );
  assert.equal(sentence({
    i: 'device_id__string',
    name: '设备',
    reason: 'query-concat',
    kept: true,
  }).includes('部分查询入参无效'), false);
});

test('an invalid options source keeps the old dropdown or writes none', () => {
  assert.equal(
    sentence({ i: 'device_id__string', name: '设备', reason: 'options-source-invalid', kept: true }),
    '设备 (device_id__string) 选项来源无效，没有改上选项源，仍保持原样。',
  );
  assert.equal(
    sentence({ i: 'card-9', name: 'device_id', reason: 'options-source-invalid', kept: false }),
    'device_id (card-9) 选项来源无效，没有写下拉。',
  );
});

test('an existing filter or parameter keeps its options source, a new one does not', () => {
  const filters = [{ id: 'device_id__string' }];
  const layout = [{
    i: 'card-9',
    valueConfig: { dataSourceParams: [{ name: 'device_id' }] },
  }];
  assert.equal(optionsSourceSkipKept({ i: 'device_id__string', name: '设备' }, filters, layout), true);
  assert.equal(optionsSourceSkipKept({ i: 'card-9', name: 'device_id' }, filters, layout), true);
  assert.equal(optionsSourceSkipKept({ i: 'card-9', name: 'room_id' }, filters, layout), false);
  assert.equal(optionsSourceSkipKept({ i: 'new-filter', name: '机房' }, filters, layout), false);
  assert.equal(optionsSourceSkipKept(
    { i: 'device_id', name: '设备' },
    [{ id: 'device_id__string', key: 'device_id' }],
    [],
  ), true);
  assert.equal(optionsSourceSkipKept(
    { i: 'mix', name: 'device_id' },
    [],
    [{ i: 'mix', valueConfig: { sources: [{ dataSourceParams: [{ name: 'device_id' }] }] } }],
  ), true);
});

test('component switch and static options use their own sentences', () => {
  assert.equal(
    sentence({ i: 'note', name: '机房', reason: 'component-switch-unsupported', kept: true }),
    '机房 (note) 这种图不能用组件内切换，没有写上组件内切换。',
  );
  assert.equal(
    sentence({ i: 'card-9', name: '机房', reason: 'component-switch-extra', kept: true }),
    '机房 (card-9) 每个组件最多只能配置一个组件内切换，没有写上这个参数的组件内切换。',
  );
  assert.equal(
    sentence({ i: 'card-9', name: '机房', reason: 'component-switch-control', kept: true }),
    '机房 (card-9) 只有下拉或单选才能开启组件内切换，没有写上组件内切换。',
  );
  assert.equal(
    sentence({ i: 'device_id__string', name: '设备', reason: 'static-options-invalid', kept: true }),
    '设备 (device_id__string) 自定义选项不完整或选项值重复，没有改上，仍保持原样。',
  );
  assert.equal(
    sentence({ i: 'card-9', name: 'device_id', reason: 'static-options-invalid', kept: false }),
    'device_id (card-9) 自定义选项不完整或选项值重复，没有写选项。',
  );
  assert.equal(
    sentence({ i: 'note', name: '机房', reason: 'component-switch-unsupported', kept: true }).includes('部分查询入参无效'),
    false,
  );
});

test('an overlay conflict uses its own sentence and does not mention a removed card', () => {
  const text = sentence({
    i: 'trend-1',
    name: '请求趋势',
    reason: 'overlay-series-conflict',
    kept: true,
  });
  assert.equal(text, '请求趋势 (trend-1) 叠加改成多列后不能再保留系列字段，没有改上叠加，仍保持原样。');
  assert.equal(text.includes('部分查询入参无效'), false);
});

test('dashboard auto-scroll names the card and points at the screen canvas', () => {
  const text = sentence({
    i: 'rank-1',
    name: '告警排行',
    reason: 'dashboard-no-auto-scroll',
    kept: true,
  });
  assert.equal(text, '告警排行 (rank-1) 仪表盘里没有自动滚动，要到大屏画布中使用。');
  const explained = explainProposalSkips(
    [{ i: 'rank-1', name: '告警排行', reason: 'dashboard-no-auto-scroll', kept: false }],
    [{ i: 'old-line', name: '旧趋势' }],
    { layout: [{ i: 'old-line', removed: true }] },
  );
  assert.equal(explained[0]?.removed, undefined);
  assert.equal(sentence(explained[0]).includes('已被去掉'), false);
});

test('prepare skips are explained against the canvas before they are shown', () => {
  const explained = explainProposalSkips(
    [{ i: 'radar-new', name: '新雷达', reason: 'radar-required' }],
    [{ i: 'old-line', name: '旧趋势' }],
    {
      layout: [
        { i: 'old-line', removed: true },
        { i: 'radar-new', name: '新雷达' },
      ],
    },
  );
  assert.equal(explained[0]?.kept, false);
  assert.deepEqual(explained[0]?.removed, [{ i: 'old-line', name: '旧趋势' }]);
  assert.match(sentence(explained[0]), /没有加上/);
  assert.match(sentence(explained[0]), /已被去掉/);

  const filterOnly = explainProposalSkips(
    [{ i: 'not_a_param', name: '虚构', reason: 'filter-unmatched' }],
    [{ i: 'old-line', name: '旧趋势' }],
    { layout: [{ i: 'old-line', removed: true }] },
  );
  assert.equal(filterOnly[0]?.removed, undefined);
  assert.equal(sentence(filterOnly[0]).includes('已被去掉'), false);
});

test('a pending user param is not a canvas skip sentence', () => {
  assert.equal(
    sentence({ i: 'draft-6', name: '分类下模型实例数', reason: 'param-required' }),
    '',
  );
});

test('an unmatched group says the widget did not join and the rest was written', () => {
  const added = sentence({
    i: 'card-new',
    name: '监控实例',
    reason: 'group-unmatched',
    kept: false,
  });
  assert.match(added, /监控实例 \(card-new\)/);
  assert.match(added, /没有进入分组/);
  assert.match(added, /其余配置已写入/);

  const kept = sentence({
    i: 'card-1',
    name: '监控对象',
    reason: 'group-unmatched',
    kept: true,
  });
  assert.match(kept, /没有进入所写的分组/);
  assert.match(kept, /仍留在原来的分组/);
});
