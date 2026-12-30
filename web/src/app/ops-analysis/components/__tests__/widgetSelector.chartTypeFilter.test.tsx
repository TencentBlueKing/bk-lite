import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import ComponentSelector from '@/app/ops-analysis/components/widgetSelector';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';

const getDataSourceBriefList = vi.hoisted(() => vi.fn());
const getTagList = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getDataSourceBriefList,
  }),
}));

vi.mock('@/app/ops-analysis/api/namespace', () => ({
  useNamespaceApi: () => ({
    getTagList,
  }),
}));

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

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const source = (
  id: number,
  name: string,
  chartType: string[],
) => ({
  id,
  name,
  desc: `${name}说明`,
  chart_type: chartType,
  hasAuth: true,
} as unknown as DatasourceItem);

const chartlessSource = source(9, 'CMDB 实例监控ID映射', []);
const lineSource = source(1, '云区域资源分布', ['line']);
const tableSource = source(2, '报表列表', ['table']);
const roomSource = source(3, '机房三维', ['room3D']);

beforeEach(() => {
  getTagList.mockResolvedValue([{ id: 11, name: 'CMDB' }]);
  getDataSourceBriefList.mockResolvedValue([
    chartlessSource,
    lineSource,
    tableSource,
    roomSource,
  ]);
});

describe('ComponentSelector 图表类型过滤', () => {
  it('添加组件时不展示当前画布没有可用图表的数据源，可点击有图表的数据源进入配置', async () => {
    const onOpenConfig = vi.fn();
    const user = userEvent.setup();
    render(
      <ComponentSelector visible onCancel={vi.fn()} onOpenConfig={onOpenConfig} />,
    );

    await screen.findByText('云区域资源分布');
    expect(screen.queryByText('CMDB 实例监控ID映射')).toBeNull();
    expect(screen.getByText('报表列表')).toBeTruthy();
    expect(screen.queryByText('机房三维')).toBeNull();

    await user.click(screen.getByText('云区域资源分布'));
    expect(onOpenConfig).toHaveBeenCalledTimes(1);
    expect(onOpenConfig).toHaveBeenCalledWith(expect.objectContaining({
      id: 1,
      dataSource: 1,
    }));
  });

  it('报表画布添加组件时只展示报表支持的图表数据源', async () => {
    render(
      <ComponentSelector
        visible
        surface="report"
        onCancel={vi.fn()}
        onOpenConfig={vi.fn()}
      />,
    );

    await screen.findByText('报表列表');
    expect(screen.queryByText('云区域资源分布')).toBeNull();
    expect(screen.queryByText('CMDB 实例监控ID映射')).toBeNull();
    expect(screen.queryByText('机房三维')).toBeNull();
  });

  it('添加组件时过滤后列表为空仍显示空态，标签切换和搜索仍可用', async () => {
    getDataSourceBriefList.mockImplementation(async (params?: { tags?: number; search?: string }) => {
      if (params?.search === '映射') return [chartlessSource];
      if (params?.tags === 11) return [chartlessSource];
      return [chartlessSource, lineSource];
    });
    const user = userEvent.setup();
    render(
      <ComponentSelector visible onCancel={vi.fn()} onOpenConfig={vi.fn()} />,
    );

    await screen.findByText('云区域资源分布');
    await user.click(screen.getByRole('menuitem', { name: 'CMDB' }));
    await screen.findByText('common.noData');
    expect(screen.queryByText('CMDB 实例监控ID映射')).toBeNull();

    await user.type(screen.getByPlaceholderText('common.search'), '映射{Enter}');
    await screen.findByText('common.noData');
    expect(screen.queryByText('CMDB 实例监控ID映射')).toBeNull();
  });

  it('数据变量选源时仍展示并可选中没有图表类型的数据源', async () => {
    const onPickSource = vi.fn();
    const user = userEvent.setup();
    render(
      <ComponentSelector
        visible
        hideSceneWidgets
        onCancel={vi.fn()}
        onPickSource={onPickSource}
      />,
    );

    await screen.findByText('CMDB 实例监控ID映射');
    expect(screen.getByText('云区域资源分布')).toBeTruthy();

    await user.click(screen.getByText('CMDB 实例监控ID映射'));
    expect(onPickSource).toHaveBeenCalledWith(expect.objectContaining({
      id: 9,
      chart_type: [],
    }));
  });
});
