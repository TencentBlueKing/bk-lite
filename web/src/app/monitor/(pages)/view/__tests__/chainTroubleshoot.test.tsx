import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import ChainTroubleshoot, { hopConclusion, hopIsExpanded } from '../chainTroubleshoot';

const apiMocks = vi.hoisted(() => ({
  getInstanceChain: vi.fn(),
  diagnoseInstanceChain: vi.fn()
}));

const menuState = vi.hoisted(() => ({
  menus: [] as Array<{ name: string; url: string; icon: string; title: string; operation: string[] }>
}));

const coveredMenus = () => ([
  { name: 'node', url: '/node-manager/cloudregion/node', icon: '', title: 'node', operation: [] },
  { name: 'asset', url: '/monitor/integration/asset', icon: '', title: 'asset', operation: [] },
  { name: 'strategy', url: '/monitor/event/strategy', icon: '', title: 'strategy', operation: [] },
  { name: 'group', url: '/monitor/event/policy-group', icon: '', title: 'group', operation: [] },
  { name: 'channel', url: '/system-manager/channel', icon: '', title: 'channel', operation: [] }
]);

vi.mock('@/app/monitor/api/view', () => ({
  default: () => apiMocks
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: menuState.menus, loading: false })
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value
  })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, _fallback?: string, values?: Record<string, unknown>) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      if (typeof value !== 'string') return key;
      if (!values) return value;
      return value.replace(/\{(\w+)\}/g, (_match, token) => {
        const next = values[token];
        return next == null ? '' : String(next);
      });
    }
  })
}));

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  apiMocks.getInstanceChain.mockReset();
  apiMocks.diagnoseInstanceChain.mockReset();
  menuState.menus = coveredMenus();
});

describe('hopConclusion', () => {
  it('去掉停在某一步的前缀，其它结论保持原句', () => {
    expect(hopConclusion('停在 采集器 · 异常', 'collector')).toBe('异常');
    expect(hopConclusion('配置已在节点上', 'access')).toBe('配置已在节点上');
  });
});

describe('ChainTroubleshoot', () => {
  it('停在采集器时只展开这一步，并给出下一步', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        { key: 'access', state: 'pass', summary: '配置已在节点上' },
        {
          key: 'collector',
          state: 'stop',
          summary: '停在 采集器 · 异常',
          next_step: '打开该节点的 Telegraf 日志，看最近的错误',
          advice_kind: 'action',
          advice_items: ['打开该节点的 Telegraf 日志，看最近的错误']
        },
        { key: 'data', state: 'pending', summary: '尚未排查' },
        { key: 'scan', state: 'pending', summary: '尚未排查' },
        { key: 'notice', state: 'pending', summary: '尚未排查' }
      ]
    });

    const { container } = render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    expect(await screen.findByText('打开该节点的 Telegraf 日志，看最近的错误')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.getByText('先做')).toBeTruthy();
    expect(screen.queryByText('下一步')).toBeNull();
    expect(screen.getAllByText('异常')).toHaveLength(2);
    expect(screen.getAllByText('停在这里')).toHaveLength(1);
    expect(container.querySelector('[data-hop="collector"]')?.textContent).toContain('异常');
    expect(screen.queryByText('停在 采集器 · 异常')).toBeNull();
    expect(screen.getByText('先处理停住的这一步。恢复后再核对数据、扫描和通知。')).toBeTruthy();
    expect(screen.getByText('配置已在节点上')).toBeTruthy();
    expect((screen.getByRole('button', { name: '排查' }) as HTMLButtonElement).disabled).toBe(true);
    expect(container.querySelector('[data-hop="collector"]')?.getAttribute('data-expanded')).toBe('true');
    expect(container.querySelector('[data-hop="access"]')?.getAttribute('data-expanded')).toBe('false');
    expect(container.querySelector('[data-hop="data"]')?.getAttribute('data-expanded')).toBe('false');
    expect(container.querySelector('[data-hop="notice"]')?.getAttribute('data-expanded')).toBe('false');
  });

  it('通过和不适用保持一行，不出现下一步', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        { key: 'access', state: 'pass', summary: '配置已在节点上' },
        { key: 'collector', state: 'pass', summary: '节点在线，Telegraf 正常' },
        { key: 'data', state: 'pass', summary: '最近样本 14:00' },
        { key: 'scan', state: 'pass', summary: '覆盖策略最近一次扫描没有失败' },
        { key: 'notice', state: 'na', summary: '近 24 小时无告警' }
      ]
    });

    const { container } = render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    expect(await screen.findByText('节点在线，Telegraf 正常')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.queryByText('先做')).toBeNull();
    expect(screen.queryByText('按顺序核对')).toBeNull();
    expect(screen.getByText('先看接入和采集器。点排查后才会核对数据、扫描和通知。')).toBeTruthy();
    expect((screen.getByRole('button', { name: '排查' }) as HTMLButtonElement).disabled).toBe(false);
    expect(container.querySelectorAll('[data-expanded="true"]')).toHaveLength(0);
  });

  it('待排查和未检查不因为带了建议就展开', () => {
    expect(
      hopIsExpanded({
        key: 'data',
        state: 'pending',
        summary: '尚未排查',
        advice_kind: 'check',
        advice_items: ['不该出现']
      })
    ).toBe(false);
    expect(hopIsExpanded({ key: 'scan', state: 'unchecked', summary: '前面已经停住' })).toBe(false);
    expect(
      hopIsExpanded({
        key: 'scan',
        state: 'stop',
        summary: '没有策略覆盖',
        advice_kind: 'action',
        advice_items: ['把实例加入已有策略组，或新建一条覆盖它的策略']
      })
    ).toBe(true);
  });

  it('原因没钉死时按顺序核对，轨道上长结论仍显示状态', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        { key: 'access', state: 'pass', summary: '配置已在节点上' },
        { key: 'collector', state: 'pass', summary: '节点在线，Telegraf 正常' },
        {
          key: 'data',
          state: 'stop',
          summary: '节点 node-a 近 10 分钟没有CPU的数据',
          advice_kind: 'check',
          advice_items: ['看采集器日志里的报错', '查采集目标是否通', '核对账号和凭据']
        },
        { key: 'scan', state: 'pending', summary: '尚未排查' },
        { key: 'notice', state: 'pending', summary: '尚未排查' }
      ]
    });

    const { container } = render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    expect(await screen.findByText('按顺序核对')).toBeTruthy();
    const items = screen.getAllByRole('listitem').map((item) => item.textContent);
    expect(items.slice(-3)).toEqual(['看采集器日志里的报错', '查采集目标是否通', '核对账号和凭据']);
    expect(container.querySelector('[data-hop="data"]')?.textContent).toContain('停在这里');
    expect(container.querySelector('[data-hop="data"]')?.textContent).not.toContain('看采集器日志里的报错');
  });

  it('还在进行的一步用先等', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        { key: 'access', state: 'pass', summary: '配置已在节点上' },
        {
          key: 'collector',
          state: 'stop',
          summary: '停在 采集器 · 安装中',
          advice_kind: 'wait',
          advice_items: ['等安装完成后再看']
        },
        { key: 'data', state: 'unchecked', summary: '前面已经停住' },
        { key: 'scan', state: 'unchecked', summary: '前面已经停住' },
        { key: 'notice', state: 'unchecked', summary: '前面已经停住' }
      ]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    expect(await screen.findByText('先等')).toBeTruthy();
    expect(screen.getByText('等安装完成后再看')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.queryByText('按顺序核对')).toBeNull();
  });

  it('按 kind 新开节点链接，不根据中文句子猜目的地', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        stoppedCollector('打开该节点的 Telegraf 日志，看最近的错误', [{
          item_index: 0,
          kind: 'node',
          purpose: 'log',
          title: 'fusion-collector · 172.19.0.4',
          node_id: 'node-1',
          node_ip: '172.19.0.4',
          cloud_region_id: 3
        }])
      ]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    const link = await screen.findByRole('link', { name: 'fusion-collector · Telegraf 日志' });
    const url = new URL(link.getAttribute('href') || '', 'http://local');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener');
    expect(link.getAttribute('title')).toBe('在新标签页打开');
    expect(url.pathname).toBe('/node-manager/cloudregion/node');
    expect(url.searchParams.get('node_id')).toBe('node-1');
    expect(url.searchParams.get('node_ip')).toBe('172.19.0.4');
    expect(url.searchParams.get('cloud_region_id')).toBe('3');
    expect(url.searchParams.get('panel')).toBe('log');
    expect(url.searchParams.has('name')).toBe(false);
    expect(screen.getByText('打开该节点的 Telegraf 日志，看最近的错误')).toBeTruthy();
  });

  it('启动只定位节点，地址里没有 panel 和云区域标题', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        stoppedCollector('打开该节点的 Telegraf 日志，看最近的错误', [{
          item_index: 0,
          kind: 'node',
          purpose: 'start',
          title: 'fusion-collector · 172.19.0.4',
          node_id: 'node-1',
          node_ip: '172.19.0.4',
          cloud_region_id: 3
        }])
      ]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);

    const link = await screen.findByRole('link', { name: 'fusion-collector · 启动 Telegraf' });
    const url = new URL(link.getAttribute('href') || '', 'http://local');
    expect(url.searchParams.has('panel')).toBe(false);
    expect(url.searchParams.has('name')).toBe(false);
    expect(url.searchParams.get('node_id')).toBe('node-1');
  });

  it('没有菜单、未知 kind 或缺云区域时不渲染链接，句子保留', async () => {
    menuState.menus = coveredMenus().filter((item) => item.url !== '/node-manager/cloudregion/node');
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        stoppedCollector('打开该节点的 Telegraf 日志，看最近的错误', [{
          item_index: 0,
          kind: 'node',
          purpose: 'log',
          title: 'fusion-collector · 172.19.0.4',
          node_id: 'node-1',
          node_ip: '172.19.0.4',
          cloud_region_id: 3
        }])
      ]
    });

    const { unmount } = render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    expect(await screen.findByText('打开该节点的 Telegraf 日志，看最近的错误')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    unmount();

    menuState.menus = coveredMenus();
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        stoppedCollector('打开该节点的 Telegraf 日志，看最近的错误', [
          { item_index: 0, kind: 'launch', purpose: 'log', node_id: 'node-1', cloud_region_id: 3 },
          {
            item_index: 0,
            kind: 'node',
            purpose: 'log',
            title: 'fusion-collector · 172.19.0.4',
            node_id: 'node-1',
            node_ip: '172.19.0.4',
            cloud_region_id: null
          }
        ])
      ]
    });
    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    expect(await screen.findByText('打开该节点的 Telegraf 日志，看最近的错误')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('核对清单的链接只跟在对应那一条下面', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [{
        key: 'data',
        state: 'stop',
        summary: '节点 node-a 近 10 分钟没有CPU的数据',
        advice_kind: 'check',
        advice_items: ['看采集器日志里的报错', '查采集目标是否通', '核对账号和凭据'],
        advice_links: [{
          item_index: 0,
          kind: 'node',
          purpose: 'log',
          title: 'node-a · 10.1.1.9',
          node_id: 'n1',
          node_ip: '10.1.1.9',
          cloud_region_id: 7
        }]
      }]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    expect(await screen.findByText('按顺序核对')).toBeTruthy();
    const items = screen.getAllByRole('listitem').slice(-3);
    expect(items[0].textContent).toContain('看采集器日志里的报错');
    expect(items[0].querySelector('a')?.getAttribute('href')).toContain('panel=log');
    expect(items[1].querySelector('a')).toBeNull();
    expect(items[2].querySelector('a')).toBeNull();
  });

  it('未知状态的第二句用采集器日志', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [{
        key: 'collector',
        state: 'stop',
        summary: '停在 采集器 · 未知的',
        advice_kind: 'check',
        advice_items: ['刷新节点状态', '仍是未知就看采集器日志'],
        advice_links: [
          {
            item_index: 0,
            kind: 'node',
            purpose: 'refresh',
            title: 'fusion-collector · 172.19.0.4',
            node_id: 'node-1',
            node_ip: '172.19.0.4',
            cloud_region_id: 3
          },
          {
            item_index: 1,
            kind: 'node',
            purpose: 'log',
            title: 'fusion-collector · 172.19.0.4',
            node_id: 'node-1',
            node_ip: '172.19.0.4',
            cloud_region_id: 3
          }
        ]
      }]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    const refresh = await screen.findByRole('link', { name: 'fusion-collector', exact: true });
    const log = screen.getByRole('link', { name: 'fusion-collector · 采集器日志' });
    expect(new URL(refresh.getAttribute('href') || '', 'http://local').searchParams.has('panel')).toBe(false);
    expect(new URL(log.getAttribute('href') || '', 'http://local').searchParams.get('panel')).toBe('log');
    expect(screen.getByText('刷新节点状态')).toBeTruthy();
    expect(screen.getByText('仍是未知就看采集器日志')).toBeTruthy();
  });

  it('没有策略覆盖时新开策略组和新建策略，新建不带实例', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [{
        key: 'scan',
        state: 'stop',
        summary: '没有策略覆盖',
        advice_kind: 'action',
        advice_items: ['把实例加入已有策略组，或新建一条覆盖它的策略'],
        advice_links: [
          {
            item_index: 0,
            kind: 'policy_group',
            monitor_object_id: 25,
            monitor_object_name: '主机',
            instance_id: '10.1.1.1'
          },
          {
            item_index: 0,
            kind: 'policy_create',
            monitor_object_id: 25,
            monitor_object_name: '主机',
            instance_id: '10.1.1.1'
          }
        ]
      }]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    const group = await screen.findByRole('link', { name: '加入策略组' });
    const create = screen.getByRole('link', { name: '新建单策略' });
    expect(new URL(group.getAttribute('href') || '', 'http://local').searchParams.get('objId')).toBe('25');
    const created = new URL(create.getAttribute('href') || '', 'http://local');
    expect(created.pathname).toBe('/monitor/event/strategy/detail');
    expect(created.searchParams.get('type')).toBe('add');
    expect(created.searchParams.get('monitorName')).toBe('主机');
    expect(created.searchParams.has('id')).toBe(false);
    expect(created.search).not.toContain('10.1.1.1');
    expect(screen.getByText('把实例加入已有策略组，或新建一条覆盖它的策略')).toBeTruthy();
  });

  it('扫描失败把原因写在策略行上，被锁跳过的策略不是链接', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [{
        key: 'scan',
        state: 'warn',
        summary: '扫描失败',
        advice_kind: 'action',
        advice_items: ['打开失败的策略'],
        advice_links: [{
          item_index: 0,
          kind: 'policy',
          policy_id: 8,
          policy_name: '磁盘',
          monitor_object_id: 25,
          monitor_object_name: '主机'
        }],
        evidence: {
          policies: [
            {
              id: 8,
              name: '磁盘',
              last_scan_result: 'failed',
              last_scan_detail: { reason_code: 'query_timeout' }
            },
            { id: 9, name: '内存', last_scan_result: 'locked' }
          ]
        }
      }]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    const link = await screen.findByRole('link', { name: '磁盘' });
    const url = new URL(link.getAttribute('href') || '', 'http://local');
    expect(url.searchParams.get('type')).toBe('edit');
    expect(url.searchParams.get('id')).toBe('8');
    expect(url.searchParams.get('monitorName')).toBe('主机');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener');
    expect(screen.getByText('查询超时')).toBeTruthy();
    expect(screen.getByText('内存').closest('a')).toBeNull();
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('通知卡只给一条渠道链接', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [{
        key: 'notice',
        state: 'stop',
        summary: '通知失败',
        advice_links: [{ item_index: 0, kind: 'channel' }],
        evidence: {
          alerts: [
            {
              alert_id: 1,
              title: '磁盘空间不足',
              notice_result: {
                channels: [{ channel_id: 1, name: '邮件', status: 'failed', next_step: '检查渠道配置和接收人' }]
              }
            },
            {
              alert_id: 2,
              title: 'CPU 过高',
              notice_result: {
                channels: [{ channel_id: 2, name: '短信', status: 'failed', next_step: '检查渠道配置和接收人' }]
              }
            }
          ]
        }
      }]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    const link = await screen.findByRole('link', { name: '通知渠道' });
    expect(link.getAttribute('href')).toBe('/system-manager/channel');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener');
    expect(screen.getAllByText('检查渠道配置和接收人', { exact: false })).toHaveLength(2);
    expect(screen.getByText('磁盘空间不足')).toBeTruthy();
    expect(screen.queryByText('#1')).toBeNull();
    expect(screen.queryByText('#2')).toBeNull();
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('更换节点带 action=reassign，采集配置不带', async () => {
    apiMocks.getInstanceChain.mockResolvedValue({
      hops: [
        stoppedCollector('采集节点已删除', [{
          item_index: 0,
          kind: 'asset_reassign',
          instance_id: '10.1.1.1',
          instance_name: '本地 PostgreSQL',
          monitor_object_id: 25
        }], 'access'),
        stoppedCollector('节点上没有这份配置', [{
          item_index: 0,
          kind: 'asset_config',
          instance_id: '10.1.1.1',
          instance_name: '本地 PostgreSQL',
          monitor_object_id: 25
        }])
      ]
    });

    render(<ChainTroubleshoot monitorObject="os" instanceId="10.10.41.149" />);
    const reassign = await screen.findByRole('link', { name: '更换采集节点' });
    const config = screen.getByRole('link', { name: '打开采集配置' });
    const reassignUrl = new URL(reassign.getAttribute('href') || '', 'http://local');
    const configUrl = new URL(config.getAttribute('href') || '', 'http://local');
    expect(reassignUrl.pathname).toBe('/monitor/integration/asset');
    expect(reassignUrl.searchParams.get('action')).toBe('reassign');
    expect(reassignUrl.searchParams.get('instance_id')).toBe('10.1.1.1');
    expect(reassignUrl.searchParams.get('instance_name')).toBe('本地 PostgreSQL');
    expect(configUrl.searchParams.get('action')).toBeNull();
    expect(configUrl.searchParams.get('instance_id')).toBe('10.1.1.1');
    expect(configUrl.searchParams.get('instance_name')).toBe('本地 PostgreSQL');
  });
});

function stoppedCollector(
  sentence: string,
  adviceLinks: Array<Record<string, unknown>>,
  key = 'collector'
) {
  return {
    key,
    state: 'stop',
    summary: key === 'collector' ? '停在 采集器 · 异常' : sentence,
    advice_kind: 'action',
    advice_items: [sentence],
    advice_links: adviceLinks
  };
}
