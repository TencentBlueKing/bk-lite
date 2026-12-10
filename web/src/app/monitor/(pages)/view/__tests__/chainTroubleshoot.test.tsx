import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import ChainTroubleshoot, { hopConclusion, hopIsExpanded } from '../chainTroubleshoot';

const apiMocks = vi.hoisted(() => ({
  getInstanceChain: vi.fn(),
  diagnoseInstanceChain: vi.fn()
}));

vi.mock('@/app/monitor/api/view', () => ({
  default: () => apiMocks
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value
  })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      return typeof value === 'string' ? value : key;
    }
  })
}));

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  apiMocks.getInstanceChain.mockReset();
  apiMocks.diagnoseInstanceChain.mockReset();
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
    expect(screen.queryByText('按顺序核对')).toBeNull();
  });
});
