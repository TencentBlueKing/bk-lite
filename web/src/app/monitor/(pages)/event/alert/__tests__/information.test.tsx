import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TableDataItem } from '@/app/monitor/types';
import zh from '@/app/monitor/locales/zh.json';
import Information from '../information';

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value })
}));

const lineChartProps: Array<Record<string, unknown>> = [];

vi.mock('@/app/monitor/components/charts/lineChart', () => ({
  default: (props: Record<string, unknown>) => {
    lineChartProps.push(props);
    return <div data-testid="line-chart" />;
  }
}));

vi.mock('@/app/monitor/hooks/useUnitTransform', () => ({
  useUnitTransform: () => ({
    findUnitNameById: (value: unknown) => {
      const unit = typeof value === 'string' ? value.trim() : '';
      if (
        !unit ||
        unit === 'short' ||
        unit === 'none' ||
        unit === 'counts' ||
        unit.startsWith('[')
      ) {
        return '';
      }
      if (unit === 'percent') return '%';
      return unit;
    }
  })
}));

vi.mock('@/app/monitor/context/common', () => ({
  useCommon: () => ({ authOrganizations: [] })
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    patchMonitorAlert: vi.fn(),
    claimMonitorAlert: vi.fn(),
    assignMonitorAlert: vi.fn(),
    reassignMonitorAlert: vi.fn(),
    getAllUsers: vi.fn().mockResolvedValue([])
  })
}));

vi.mock('@/app/monitor/hooks', () => ({
  useLevelList: () => [{ value: 'critical', label: '严重' }]
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: React.PropsWithChildren) => <>{children}</>
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ userId: '7', username: 'testuser' })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => {
      const value = key
        .split('.')
        .reduce<unknown>((current, segment) => {
          if (!current || typeof current !== 'object') return undefined;
          return (current as Record<string, unknown>)[segment];
        }, zh);
      return typeof value === 'string' ? value : key;
    }
  })
}));

beforeEach(() => {
  lineChartProps.length = 0;
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  });
});

afterEach(cleanup);

describe('告警详情信息', () => {
  it('使用语言包标题展示告警维度', () => {
    const formData = {
      id: 'alert-1',
      status: 'closed',
      level: 'critical',
      updated_at: '2026-08-19 10:00:00',
      start_event_time: '2026-08-19 09:00:00',
      content: 'CPU 使用率过高',
      monitor_instance_name: 'node-01',
      alert_type: 'threshold',
      metric: {
        display_name: 'CPU 使用率',
        dimensions: [{ name: 'instance', description: '实例' }]
      },
      dimensions: { instance: 'node-01' },
      policy: {
        monitor_object: 1,
        organizations: [],
        name: 'CPU 策略',
        notice: false,
        notice_users: [],
        threshold: [],
        query_condition: { type: 'metric' }
      },
      permission: ['Operate', 'Detail']
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[
          { id: 1, name: 'host', display_name: '主机', icon: '' }
        ]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('维度')).toBeTruthy();
    expect(screen.queryByText('monitor.events.dimension')).toBeNull();
    expect(screen.getByText('实例:')).toBeTruthy();
    expect(screen.getAllByText('node-01')).toHaveLength(2);
  });

  it('空处理人的活跃告警展示认领、分派和关闭', () => {
    const formData = {
      id: 'alert-2',
      status: 'new',
      handlers: [],
      permission: ['Operate', 'Detail'],
      policy: { notice: false, query_condition: { type: 'metric' } },
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    const claim = screen.getByRole('button', { name: /^认\s*领$/ });
    const assign = screen.getByRole('button', { name: /^分\s*派$/ });
    const close = screen.getByRole('button', { name: /^关\s*闭$/ });
    expect(claim.className).toContain('ant-btn-link');
    expect(assign.className).toContain('ant-btn-link');
    expect(close.className).toContain('ant-btn-link');
    expect(close.className).not.toContain('ant-btn-dangerous');
    expect(screen.queryByRole('button', { name: /^转\s*派$/ })).toBeNull();
  });

  it('已有处理人的活跃告警不展示认领和分派', () => {
    const formData = {
      id: 'alert-3',
      status: 'new',
      handlers: [7],
      handlers_display: ['Bob(bob)'],
      permission: ['Operate', 'Detail'],
      policy: { notice: false, query_condition: { type: 'metric' } },
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('Bob(bob)')).not.toBeNull();
    expect(screen.queryByRole('button', { name: /^认\s*领$/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^分\s*派$/ })).toBeNull();
    expect(screen.getByRole('button', { name: /^转\s*派$/ })).not.toBeNull();
    expect(screen.getByRole('button', { name: /^关\s*闭$/ })).not.toBeNull();
  });

  it('不是当前处理人时不展示关闭', () => {
    const formData = {
      id: 'alert-5',
      status: 'new',
      handlers: [8],
      handlers_display: ['Alice(alice)'],
      permission: ['Operate', 'Detail'],
      policy: { notice: false, query_condition: { type: 'metric' } },
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.queryByRole('button', { name: /^关\s*闭$/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^转\s*派$/ })).toBeNull();
  });

  it('does not throw when objects is omitted or empty and falls back to --', () => {
    const formData = {
      id: 'alert-4',
      status: 'closed',
      level: 'critical',
      content: '磁盘告警',
      monitor_instance_name: 'node-02',
      policy: {
        monitor_object: 1,
        organizations: [],
        name: 'Disk',
        notice: false,
        notice_users: [],
        query_condition: { type: 'metric' },
      },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    expect(() =>
      render(
        <Information
          formData={formData}
          chartData={[]}
          userList={[]}
          onClose={vi.fn()}
          trapData={{}}
        />,
      ),
    ).not.toThrow();
    expect(screen.getAllByText('--').length).toBeGreaterThan(0);

    cleanup();

    expect(() =>
      render(
        <Information
          formData={formData}
          chartData={[]}
          objects={[]}
          userList={[]}
          onClose={vi.fn()}
          trapData={{}}
        />,
      ),
    ).not.toThrow();
  });

  it('still shows the object display name when objects is provided', () => {
    const formData = {
      id: 'alert-5',
      status: 'closed',
      level: 'critical',
      content: '磁盘告警',
      monitor_instance_name: 'node-02',
      policy: {
        monitor_object: 1,
        organizations: [],
        name: 'Disk',
        notice: false,
        notice_users: [],
        query_condition: { type: 'metric' },
      },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[{ id: 1, name: 'Host', display_name: '主机', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />,
    );
    expect(screen.getAllByText('主机').length).toBeGreaterThan(0);
    expect(screen.getByText('资产类型')).toBeTruthy();
  });

  it('组策略在名称旁标识并禁用编辑', () => {
    const formData = {
      id: 'alert-group',
      status: 'new',
      level: 'critical',
      content: '磁盘写入速率过高',
      monitor_instance_name: 'fusion-collector',
      policy: {
        id: 14,
        monitor_object: 1,
        organizations: [],
        name: '磁盘写入速率过高',
        policy_group: { id: 8, name: 'Host默认告警' },
        notice: true,
        notice_users: [],
        query_condition: { type: 'metric' },
      },
      policy_permission: ['Edit'],
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[{ id: 1, name: 'Host', display_name: '主机', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getAllByText('磁盘写入速率过高').length).toBeGreaterThan(0);
    expect(screen.getByText('组策略')).toBeTruthy();
    expect(screen.getByText('组策略').closest('a')).toBeNull();
    expect(screen.getByRole('link', { name: '磁盘写入速率过高' }).getAttribute('href')).toBe(
      '/monitor/event/policy-group?objId=1&groupId=8'
    );
    expect((screen.getByRole('button', { name: '编辑' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('组策略有规则编号时名称打开这条规则', () => {
    const formData = {
      id: 'alert-group-rule',
      status: 'new',
      level: 'critical',
      content: '成功率过低',
      monitor_instance_name: 'https://bklite.ai',
      policy: {
        id: 14,
        monitor_object: 1,
        organizations: [],
        name: '拨测成功率过低',
        policy_group: { id: 8, name: 'Host默认告警', rule_id: 21 },
        notice: true,
        notice_users: [],
        query_condition: { type: 'metric' },
      },
      policy_permission: ['Edit'],
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[{ id: 1, name: 'Host', display_name: '主机', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    const href = screen.getByRole('link', { name: '拨测成功率过低' }).getAttribute('href') || '';
    const params = new URL(href, 'http://localhost').searchParams;
    expect(params.get('type')).toBe('groupRule');
    expect(params.get('id')).toBe('14');
    expect(params.get('groupId')).toBe('8');
    expect(params.get('ruleId')).toBe('21');
    expect(screen.getByText('组策略').closest('a')).toBeNull();
    expect((screen.getByRole('button', { name: '编辑' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('策略已删除时名称保持纯文本', () => {
    const formData = {
      id: 'alert-deleted-policy',
      status: 'new',
      content: '已关闭',
      policy: {
        name: '已删除策略',
        monitor_object: 1,
        notice: false,
        query_condition: { type: 'metric' },
      },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[{ id: 1, name: 'Host', display_name: '主机', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('已删除策略').closest('a')).toBeNull();
    expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
  });

  it('单策略名称旁没有组策略标识，编辑可点', () => {
    const formData = {
      id: 'alert-standalone',
      status: 'new',
      level: 'critical',
      content: 'CPU 高',
      monitor_instance_name: 'node-01',
      policy: {
        id: 3,
        monitor_object: 1,
        organizations: [],
        name: 'CPU 策略',
        policy_group: null,
        notice: false,
        notice_users: [],
        query_condition: { type: 'metric' },
      },
      policy_permission: ['Edit'],
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        objects={[{ id: 1, name: 'Host', display_name: '主机', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByRole('link', { name: 'CPU 策略' })).toBeTruthy();
    const href = screen.getByRole('link', { name: 'CPU 策略' }).getAttribute('href') || '';
    const params = new URL(href, 'http://localhost').searchParams;
    expect(params.get('type')).toBe('edit');
    expect(params.get('id')).toBe('3');
    expect(screen.queryByText('组策略')).toBeNull();
    expect((screen.getByRole('button', { name: '编辑' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('单图标题下的数值收成两位小数并去掉尾随 0', () => {
    const formData = {
      id: 'alert-overlay',
      status: 'new',
      metric: { display_name: 'HTTP响应时间' },
      policy: {
        id: 3,
        monitor_object: 1,
        name: '响应时间',
        notice: false,
        query_condition: { type: 'metric' },
      },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        chartUnit="s"
        chartOverlay={{ currentValue: 2.03112868, baselineValue: 2.1, comparedValue: 50 }}
        objects={[{ id: 1, name: 'Website', display_name: '网站', icon: '' }]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('HTTP响应时间（s）')).toBeTruthy();
    expect(screen.getByText('当前值: 2.03 · 对照值: 2.1 · 比较值: 50')).toBeTruthy();
    expect(screen.queryByText(/2\.03112868/)).toBeNull();
    expect(screen.queryByText(/1000/)).toBeNull();
  });

  it('大于等于 1000 的标题数值仍保留两位小数', () => {
    const formData = {
      id: 'alert-overlay-thousand',
      status: 'new',
      metric: { display_name: '计数' },
      policy: { notice: false, query_condition: { type: 'metric' } },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        chartUnit="none"
        chartOverlay={{ currentValue: 1000.126, comparedValue: 1000 }}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('计数')).toBeTruthy();
    expect(screen.queryByText('计数（）')).toBeNull();
    expect(screen.queryByText(/计数（/)).toBeNull();
    expect(screen.getByText('当前值: 1000.13 · 比较值: 1000')).toBeTruthy();
  });

  it('没有单位或枚举单位时标题不画括号', () => {
    const formData = {
      id: 'alert-enum-unit',
      status: 'new',
      metric: { display_name: '拨测结果' },
      policy: { notice: false, query_condition: { type: 'metric' } },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        chartUnit='[{"id":0,"name":"成功"}]'
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('拨测结果')).toBeTruthy();
    expect(screen.queryByText(/拨测结果（/)).toBeNull();
  });

  it('单点成功率用目录单位显示百分号', () => {
    const formData = {
      id: 'alert-success-rate',
      status: 'new',
      metric: { display_name: '单点成功率' },
      policy: { notice: false, query_condition: { type: 'metric' } },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        chartUnit="percent"
        chartOverlay={{ currentValue: null, comparedValue: null }}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('单点成功率（%）')).toBeTruthy();
    expect(screen.queryByText(/当前值/)).toBeNull();
  });

  it('多条件页签补单位，并且不加当前值这一行', async () => {
    const formData = {
      id: 'alert-multi',
      status: 'new',
      metric: { display_name: '组合' },
      policy: { notice: false, query_condition: { type: 'multi' } },
      permission: ['Detail'],
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[]}
        chartOverlay={{ currentValue: 2.03112868, comparedValue: 2.03112868 }}
        conditionCharts={[
          {
            ref: 'a',
            label: '单点成功率',
            unit: 'percent',
            threshold: [],
            data: [],
          },
          {
            ref: 'b',
            label: 'HTTP响应时间',
            unit: 's',
            threshold: [],
            data: [],
          },
          {
            ref: 'c',
            label: 'HTTP响应状态码',
            unit: '',
            threshold: [],
            data: [],
          },
        ]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(screen.getByText('单点成功率（%）')).toBeTruthy();
    expect(screen.queryByText(/当前值/)).toBeNull();

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: 'b HTTP响应时间' }));
    expect(screen.getByText('HTTP响应时间（s）')).toBeTruthy();
    await user.click(screen.getByRole('tab', { name: 'c HTTP响应状态码' }));
    expect(screen.getByText('HTTP响应状态码')).toBeTruthy();
    expect(screen.queryByText(/HTTP响应状态码（/)).toBeNull();
  });

  it('单指标图和多条件图都带上操作标记，关闭晚于末点时扩展右边界', () => {
    const formData = {
      id: 'alert-markers',
      status: 'closed',
      alert_type: 'alert',
      metric: { display_name: 'CPU' },
      policy: { notice: false, query_condition: { type: 'metric' }, threshold: [] },
      permission: ['Detail']
    } as unknown as TableDataItem;
    const markers = [
      { time: 200, label: '认领' },
      { time: 400, label: '关闭' }
    ];

    const { rerender } = render(
      <Information
        formData={formData}
        chartData={[{ time: 100, value1: 1 }, { time: 320, value1: 2 }]}
        chartXAxisDomain={[100, 320]}
        operationMarkers={markers}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(lineChartProps.at(-1)?.operationMarkers).toEqual(markers);
    expect(lineChartProps.at(-1)?.xAxisDomain).toEqual([100, 400]);

    rerender(
      <Information
        formData={{
          ...formData,
          policy: { notice: false, query_condition: { type: 'multi' } }
        }}
        chartData={[]}
        chartXAxisDomain={[100, 320]}
        operationMarkers={markers}
        conditionCharts={[
          {
            ref: 'a',
            label: 'CPU',
            unit: '',
            threshold: [],
            data: [{ time: 100, value1: 1 }, { time: 320, value1: 2 }]
          }
        ]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(lineChartProps.at(-1)?.operationMarkers).toEqual(markers);
    expect(lineChartProps.at(-1)?.xAxisDomain).toEqual([100, 400]);
  });

  it('没有操作事件时不传标记，也不改原来的横轴', () => {
    const formData = {
      id: 'alert-plain',
      status: 'new',
      alert_type: 'alert',
      metric: { display_name: 'CPU' },
      policy: { notice: false, query_condition: { type: 'metric' }, threshold: [] },
      permission: ['Detail']
    } as unknown as TableDataItem;

    render(
      <Information
        formData={formData}
        chartData={[{ time: 100, value1: 1 }]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    expect(lineChartProps.at(-1)?.operationMarkers).toBeUndefined();
    expect(lineChartProps.at(-1)?.xAxisDomain).toBeUndefined();
  });

  it('阈值告警的单指标图和多条件图都传入断档门槛，无数据告警不传', () => {
    const formData = {
      id: 'alert-gap',
      status: 'new',
      alert_type: 'alert',
      start_event_time: '2026-01-01T00:00:00Z',
      metric: { display_name: 'CPU' },
      policy: { notice: false, query_condition: { type: 'metric' }, threshold: [] },
      permission: ['Detail']
    } as unknown as TableDataItem;

    const { rerender } = render(
      <Information
        formData={formData}
        chartData={[{ time: 100, value1: 1 }, { time: 160, value1: 2 }]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );

    const firstThreshold = lineChartProps.at(-1)?.gapBreakThreshold;
    expect(typeof firstThreshold).toBe('function');

    rerender(
      <Information
        formData={formData}
        chartData={[{ time: 100, value1: 1 }, { time: 160, value1: 2 }]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );
    expect(lineChartProps.at(-1)?.gapBreakThreshold).toBe(firstThreshold);

    rerender(
      <Information
        formData={{
          ...formData,
          policy: { notice: false, query_condition: { type: 'multi' } }
        }}
        chartData={[]}
        conditionCharts={[
          {
            ref: 'a',
            label: 'CPU',
            unit: '',
            threshold: [],
            data: [{ time: 100, value1: 1 }, { time: 160, value1: 2 }]
          }
        ]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );
    expect(typeof lineChartProps.at(-1)?.gapBreakThreshold).toBe('function');

    rerender(
      <Information
        formData={{
          ...formData,
          alert_type: 'no_data'
        }}
        chartData={[{ time: 100, value1: 1 }]}
        objects={[]}
        userList={[]}
        onClose={vi.fn()}
        trapData={{}}
      />
    );
    expect(lineChartProps.at(-1)?.gapBreakThreshold).toBeUndefined();
  });
});

