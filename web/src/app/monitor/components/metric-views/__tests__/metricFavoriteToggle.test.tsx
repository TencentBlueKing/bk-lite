import React, { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { Modal } from 'antd';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MetricItem } from '@/app/monitor/types';
import { DirectoryFilterChecks } from '../directoryFilterChecks';
import { selectDirectoryGroups } from '../directoryQuery';
import LazyMetricItem from '../lazyMetricItem';
import {
  FAVORITE_KEY_SOFT_LIMIT,
  HOST_PROCESS_METRICS_TAB,
  metricFavoriteKey,
  resolveFavoriteToggle,
} from '../metricFavorites';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (_id: string, fallback?: string, values?: Record<string, unknown>) => {
      const template = fallback || _id;
      if (!values) return template;
      return template.replace(/\{(\w+)\}/g, (match, key: string) => {
        const value = values[key];
        return value == null ? match : String(value);
      });
    },
  }),
}));

vi.mock('@/app/monitor/hooks/useUnitTransform', () => ({
  useUnitTransform: () => ({ findUnitNameById: () => '' }),
}));

vi.mock('@/app/monitor/components/charts/lineChart', () => ({
  default: () => <div data-testid="chart" />,
}));

vi.mock('@/components/icon', () => ({
  default: () => <span data-testid="hint-icon" />,
}));

function metric(id: number, name: string): MetricItem {
  return {
    id,
    metric_group: 1,
    metric_object: 1,
    name,
    display_name: name,
    type: 'gauge',
    dimensions: [],
    viewData: [],
  };
}

const cardProps = {
  isLoading: false,
  isLoaded: false,
  isCancelled: false,
  isInViewport: false,
  onVisible: vi.fn(),
  onSearchClick: vi.fn(),
  onPolicyClick: vi.fn(),
  onXRangeChange: vi.fn(),
  onVisibilityChange: vi.fn(),
};

function FavoriteHarness() {
  const pluginId = 'plugin-1';
  const metrics = [metric(1, 'cpu'), metric(2, 'mem')];
  const [keys, setKeys] = useState<string[]>([]);
  const [favoritesOn, setFavoritesOn] = useState(false);
  const groups = [{ id: 1, display_name: 'group', child: metrics }];
  const visible = selectDirectoryGroups({
    groups,
    metricIds: [],
    favoritesOn,
    favoriteKeys: new Set(keys),
    pluginId,
    hideEmpty: false,
    painted: false,
    outcomes: new Map(),
  });

  const toggle = (item: MetricItem) => {
    const decision = resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId,
      metricName: item.name,
      keys,
      favoritesOn,
    });
    if (decision.type === 'apply') {
      setKeys(decision.habit.keys);
      return;
    }
    if (decision.type !== 'confirm-remove') {
      return;
    }
    Modal.confirm({
      title: '取消关注这个指标？',
      onOk: () => {
        setKeys((current) => current.filter((key) => key !== decision.key));
      },
    });
  };

  return (
    <div>
      <DirectoryFilterChecks
        favoritesOn={favoritesOn}
        favoritesDisabled={false}
        favoriteCount={keys.length}
        hideEmpty={false}
        onFavoritesChange={setFavoritesOn}
        onHideEmptyChange={() => undefined}
      />
      {metrics.map((item) => (
        <LazyMetricItem
          key={item.id}
          {...cardProps}
          item={item}
          starred={keys.includes(metricFavoriteKey(pluginId, item.name))}
          onToggleStar={toggle}
        />
      ))}
      <ul aria-label="可见指标">
        {visible.flatMap((group) => group.child || []).map((item) => (
          <li key={item.id}>{item.name}</li>
        ))}
      </ul>
    </div>
  );
}

describe('resolveFavoriteToggle', () => {
  it('空心星点击后写入关注键，而不是走删除', () => {
    const decision = resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: 'cpu',
      keys: [],
      favoritesOn: false,
    });
    expect(decision.type).toBe('apply');
    if (decision.type !== 'apply') return;
    expect(decision.habit.keys).toEqual(['plugin-1:cpu']);
  });

  it('未开启「我关注的指标」时，实心星直接取消', () => {
    const decision = resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: 'cpu',
      keys: ['plugin-1:cpu'],
      favoritesOn: false,
    });
    expect(decision.type).toBe('apply');
    if (decision.type !== 'apply') return;
    expect(decision.habit.keys).toEqual([]);
  });

  it('筛选开启时，取消关注先确认', () => {
    const decision = resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: 'cpu',
      keys: ['plugin-1:cpu'],
      favoritesOn: true,
    });
    expect(decision).toEqual({ type: 'confirm-remove', key: 'plugin-1:cpu' });
  });

  it('进程伪页签、空名称和未就绪时忽略点击', () => {
    expect(resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: HOST_PROCESS_METRICS_TAB,
      metricName: 'cpu',
      keys: [],
      favoritesOn: false,
    }).type).toBe('ignore');
    expect(resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: '  ',
      keys: [],
      favoritesOn: false,
    }).type).toBe('ignore');
    expect(resolveFavoriteToggle({
      ready: false,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: 'cpu',
      keys: [],
      favoritesOn: false,
    }).type).toBe('ignore');
  });

  it('超过关注上限时不写入', () => {
    const keys = Array.from({ length: FAVORITE_KEY_SOFT_LIMIT }, (_, index) => `plugin-1:m${index}`);
    expect(resolveFavoriteToggle({
      ready: true,
      loadFailed: false,
      pluginId: 'plugin-1',
      metricName: 'overflow',
      keys,
      favoritesOn: false,
    }).type).toBe('over-limit');
  });
});

describe('指标卡星标与我关注的指标', () => {
  beforeEach(() => {
    class FakeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);
  });

  it('两套入口共用的卡片：点击空心星后变实心，筛选只留下已关注指标', () => {
    const { container } = render(<FavoriteHarness />);
    expect(container.querySelector('button button')).toBeNull();
    expect(screen.getByRole('list', { name: '可见指标' }).textContent).toContain('cpu');
    expect(screen.getByRole('list', { name: '可见指标' }).textContent).toContain('mem');

    fireEvent.click(screen.getAllByRole('button', { name: '关注' })[0]);
    expect(screen.getAllByRole('button', { name: '已关注' })).toHaveLength(1);

    fireEvent.click(screen.getByRole('checkbox', { name: '我关注的指标 (1)' }));
    expect(screen.getByRole('list', { name: '可见指标' }).textContent).toBe('cpu');

    const confirm = vi.spyOn(Modal, 'confirm').mockImplementation((config) => {
      void config.onOk?.();
      return { destroy: () => undefined, update: () => undefined };
    });
    fireEvent.click(screen.getByRole('button', { name: '已关注' }));
    expect(confirm).toHaveBeenCalled();
    expect(screen.getByRole('list', { name: '可见指标' }).textContent).toBe('');
    expect(screen.getAllByRole('button', { name: '关注' })).toHaveLength(2);
    confirm.mockRestore();
  });

  it('卡片 memo 不冻结后续换上的点击处理', () => {
    const item = metric(7, 'disk');
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = render(
      <LazyMetricItem {...cardProps} item={item} starred={false} onToggleStar={first} />,
    );
    rerender(
      <LazyMetricItem {...cardProps} item={item} starred={false} onToggleStar={second} />,
    );
    fireEvent.click(screen.getByRole('button', { name: '关注' }));
    expect(second).toHaveBeenCalledWith(item);
    expect(first).not.toHaveBeenCalled();
  });

  it('筛选勾选成组，不把两个 checkbox 拆开换行', () => {
    const { container } = render(
      <DirectoryFilterChecks
        favoritesOn={false}
        favoritesDisabled={false}
        favoriteCount={0}
        hideEmpty={false}
        onFavoritesChange={() => undefined}
        onHideEmptyChange={() => undefined}
      />,
    );
    const group = container.firstElementChild;
    expect(group?.className).toContain('whitespace-nowrap');
    expect(group?.className).toContain('items-center');
    expect(group?.className).toContain('shrink-0');
  });

  it('方案 D：标题纯左对齐，放大镜左侧是胶囊，已关注是浅蓝细边', () => {
    const item = metric(1, 'cpu_usage_total');
    item.display_name = 'CPU 使用率';
    const parentEvent = vi.fn();
    const { container, rerender } = render(
      <div onPointerDown={parentEvent} onClick={parentEvent}>
        <LazyMetricItem {...cardProps} item={item} starred={false} onToggleStar={vi.fn()} />
      </div>,
    );
    const card = container.querySelector('.w-\\[49\\%\\]') as HTMLElement;
    const header = card.querySelector('.justify-between') as HTMLElement;
    const title = header.firstElementChild as HTMLElement;
    const actions = header.lastElementChild as HTMLElement;
    expect(title.querySelector('button')).toBeNull();
    expect(title.textContent).toContain('CPU 使用率');
    expect(title.textContent).toContain('cpu_usage_total');
    expect(title.querySelector('.items-center')?.firstElementChild?.textContent).toContain('CPU 使用率');

    const capsule = actions.querySelector('button') as HTMLButtonElement;
    expect(capsule.className).toContain('rounded-full');
    expect(capsule.className).toContain('z-20');
    expect(capsule.className).toContain('cursor-pointer');
    expect(capsule.className).toContain('bg-[var(--color-fill-1)]');
    expect(capsule.className).toContain('border-[var(--color-border-1)]');
    expect(capsule.className).toContain('text-[var(--color-text-3)]');
    expect(capsule.textContent).toContain('关注');
    expect(capsule.getAttribute('aria-label')).toBe('关注');
    expect(card.className).toContain('border-[var(--color-border-1)]');
    expect(card.className).not.toContain('border-[#93c5fd]');
    expect(card.className).not.toContain('shadow-[0_1px_4px_rgba(37,99,235,0.08)]');
    fireEvent.pointerDown(capsule);
    fireEvent.click(capsule);
    expect(parentEvent).not.toHaveBeenCalled();

    rerender(
      <div onPointerDown={parentEvent} onClick={parentEvent}>
        <LazyMetricItem {...cardProps} item={item} starred onToggleStar={vi.fn()} />
      </div>,
    );
    const starredCard = container.querySelector('.w-\\[49\\%\\]') as HTMLElement;
    const starredCapsule = screen.getByRole('button', { name: '已关注' });
    expect(starredCapsule.className).toContain('rounded-full');
    expect(starredCapsule.className).toContain('bg-[#eff6ff]');
    expect(starredCapsule.className).toContain('border-[#bfdbfe]');
    expect(starredCapsule.className).toContain('text-[#2563eb]');
    expect(starredCapsule.textContent).toContain('已关注');
    expect(starredCard.className).toContain('border-[#93c5fd]');
    expect(starredCard.className).toContain('shadow-[0_1px_4px_rgba(37,99,235,0.08)]');
    expect(starredCard.className).not.toContain('border-[var(--color-border-1)]');
    expect(starredCard.className).not.toContain('shadow-[inset_3px_0_0_#2563eb]');
  });

  it('勾选框数量：0 不带括号，大于 0 带数量', () => {
    const { rerender } = render(
      <DirectoryFilterChecks
        favoritesOn={false}
        favoritesDisabled={false}
        favoriteCount={0}
        hideEmpty={false}
        onFavoritesChange={() => undefined}
        onHideEmptyChange={() => undefined}
      />,
    );
    expect(screen.getByRole('checkbox', { name: (name) => name === '我关注的指标' })).toBeTruthy();
    rerender(
      <DirectoryFilterChecks
        favoritesOn
        favoritesDisabled={false}
        favoriteCount={3}
        hideEmpty={false}
        onFavoritesChange={() => undefined}
        onHideEmptyChange={() => undefined}
      />,
    );
    expect(screen.getByRole('checkbox', { name: '我关注的指标 (3)' })).toBeTruthy();
  });
});
