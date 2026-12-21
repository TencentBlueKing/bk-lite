import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import { Form } from 'antd';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import React from 'react';
import { IntlProvider } from 'react-intl';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { ComposedLineBarFields, ComposedSourceSwitch } from '../composedLineBarFields';
import InteractionLinkSection from '../interactionLinkSection';

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(cleanup);

const dataSource = {
  id: 11,
  name: '工单',
  field_schema: [
    { key: 'day', title: '日期', type: 'string' },
    { key: 'cpu', title: 'CPU', type: 'number' },
  ],
  params: [{ name: 'org', alias_name: '组织', type: 'string', filterType: 'params', value: '' }],
} as DatasourceItem;

const otherSource = {
  id: 12,
  name: '流量源',
  field_schema: [
    { key: 'day', title: '日期', type: 'string' },
    { key: 'n', title: '数量', type: 'number' },
  ],
  params: [],
} as DatasourceItem;

const sources = [
  {
    chartType: 'bar',
    dataSource: 11,
    dimensionField: 'day',
    valueFields: ['cpu'],
    mergeTitle: '验收·工单新建与处理',
    stackBars: true,
    params: { org: 'a' },
    interaction: { kind: 'data', name: '发起', url: 'https://example.com/a', openMode: 'sameTab' },
  },
  {
    chartType: 'line',
    dataSource: 12,
    dimensionField: 'day',
    valueFields: ['n'],
    mergeTitle: '验收·工单闭环按阶段',
    params: {},
    interaction: { kind: 'title', name: '对方', url: 'https://example.com/b', openMode: 'newTab' },
  },
];

const translate = (key: string) => ({
  'dashboard.composedGeometryBar': '柱状',
  'dashboard.composedGeometryLine': '折线',
  'dashboard.configPreviewUntitled': '未命名组件',
  'dashboard.interactionLinkType': '链接类型',
  'dashboard.interactionNone': '无',
  'dashboard.interactionTitleLink': '标题链接',
  'dashboard.interactionDataLink': '数据链接',
  'dashboard.interactionName': '名称',
  'dashboard.interactionUrl': '目标 URL',
  'dashboard.interactionOpenMode': '打开方式',
  'dashboard.interactionSameTab': '当前页',
  'dashboard.interactionNewTab': '新标签',
}[key] ?? key);

const Harness = ({ slot = 0 as 0 | 1 }) => {
  const [current, setCurrent] = React.useState<0 | 1>(slot);
  return (
    <IntlProvider locale="zh" messages={{}}>
      <Form initialValues={{ sources }}>
        <ComposedSourceSwitch t={translate} slot={current} onChange={setCurrent} />
        <ComposedLineBarFields
          t={(key) => key}
          slot={current}
          dataSources={[dataSource, otherSource]}
          filterDefinitions={[]}
          ensureDataSource={vi.fn(async () => dataSource)}
          onPickDataSource={() => undefined}
        />
        <InteractionLinkSection
          t={translate}
          chartType={sources[current].chartType}
          definitions={[]}
          rawData={undefined}
          namePrefix={['sources', current, 'interaction']}
        />
      </Form>
    </IntlProvider>
  );
};

describe('ComposedLineBarFields', () => {
  it('switches one source at a time and does not render a series checklist', async () => {
    const user = (await import('@testing-library/user-event')).default.setup();
    render(<Harness />);
    expect(screen.queryByText('dashboard.seriesToShow')).toBeNull();
    expect(screen.getByTestId('composed-source-switch').className).toContain('mb-3');
    expect(await screen.findByText('验收·工单新建与处理')).toBeTruthy();
    expect(screen.getByText('柱状')).toBeTruthy();
    expect(screen.getByDisplayValue('工单')).toBeTruthy();
    expect(screen.getByDisplayValue('https://example.com/a')).toBeTruthy();
    expect(screen.queryByDisplayValue('流量源')).toBeNull();
    expect(await screen.findByText('dashboard.stackBars')).toBeTruthy();

    await user.click(screen.getByText('验收·工单闭环按阶段'));
    expect(await screen.findByDisplayValue('流量源')).toBeTruthy();
    expect(screen.queryByDisplayValue('工单')).toBeNull();
    expect(screen.getByText('折线')).toBeTruthy();
    expect(screen.getByDisplayValue('https://example.com/b')).toBeTruthy();
  });
});

it('组合图两个数据源的同名筛选项可分别关闭联动，缺参时拦截刷新', async () => {
  const user = (await import('@testing-library/user-event')).default.setup();
  const ensureDataSource = vi.fn(async () => dataSource);
  const t = (key: string, fallback?: string, values?: { label: string }) =>
    fallback?.replace('{label}', values?.label ?? '') ?? translate(key);
  const onFilterChange = vi.fn();
  const linkedSources = [dataSource, otherSource].map((source) => ({
    ...source,
    params: [{ ...dataSource.params[0], filterType: 'filter' as const, required: true }],
  }));
  const definition = { id: 'org__string', key: 'org', name: '组织', type: 'string' as const, enabled: true, order: 0 };
  render(
    <IntlProvider locale="zh" messages={{}}>
      <Form initialValues={{ sources }}>
        {([0, 1] as const).map((slot) => (
          <ComposedLineBarFields
            key={slot}
            t={t}
            slot={slot}
            dataSources={linkedSources}
            filterDefinitions={[definition]}
            onFilterChange={onFilterChange}
            globalFilterValues={{ [definition.id]: 'global' }}
            ensureDataSource={ensureDataSource}
            onPickDataSource={() => undefined}
          />
        ))}
      </Form>
    </IntlProvider>,
  );
  const [first, second] = await screen.findAllByDisplayValue('global');
  const [toggle] = screen.getAllByRole('switch', { name: /组织/ });
  expect(screen.queryByText('paramInput.editButton')).toBeNull();
  await user.click(toggle);
  expect(onFilterChange).toHaveBeenCalled();
  expect(screen.getAllByText('paramInput.editButton')).toHaveLength(1);
  expect(first.hasAttribute('disabled')).toBe(false);
  expect(second.hasAttribute('disabled')).toBe(true);
  await user.clear(first);
  const [refresh] = screen.getAllByText('dashboard.refreshFields');
  await user.click(refresh);
  expect(ensureDataSource).not.toHaveBeenCalled();
  expect(await screen.findByText(/请补充必填参数.*组织/)).toBeTruthy();
  await user.type(first, 'local');
  await user.click(refresh);
  expect(ensureDataSource).toHaveBeenCalledWith(11);
  expect(screen.getByDisplayValue('global')).toBe(second);
});
