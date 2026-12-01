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
    t: (_id: string, fallback?: string) => fallback || _id,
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
    expect(screen.getAllByRole('button', { name: '取消关注' })).toHaveLength(1);

    fireEvent.click(screen.getByRole('checkbox', { name: '我关注的指标' }));
    expect(screen.getByRole('list', { name: '可见指标' }).textContent).toBe('cpu');

    const confirm = vi.spyOn(Modal, 'confirm').mockImplementation((config) => {
      void config.onOk?.();
      return { destroy: () => undefined, update: () => undefined };
    });
    fireEvent.click(screen.getByRole('button', { name: '取消关注' }));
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
});
