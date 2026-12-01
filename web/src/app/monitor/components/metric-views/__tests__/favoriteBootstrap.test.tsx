import React, { useCallback, useRef, useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { message, Modal } from 'antd';
import { describe, expect, it, vi } from 'vitest';
import type { IndexViewItem, MetricItem } from '@/app/monitor/types';
import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import { buildGroupedMetricSelectOptions } from '../../metricSelectOptions';
import { DirectoryFilterChecks } from '../directoryFilterChecks';
import { selectDirectoryGroups } from '../directoryQuery';
import {
  canQueryDirectoryMetrics,
  countEffectiveFavorites,
  favoriteFilterLabel,
  favoritesOnAfterCatalogChange,
  metricNamesByIds,
  selectionIncludesUnfavorited,
} from '../metricFavorites';
import { useCatalogGate, useFavoriteDirectory } from '../useFavoriteDirectory';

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

function groupsOf(names: string[]): IndexViewItem[] {
  return [{
    id: 1,
    display_name: 'group',
    child: names.map((name, index) => metric(index + 1, name)),
  } as IndexViewItem];
}

function checkedBox(name: string | RegExp | ((value: string) => boolean)) {
  return screen.getByRole('checkbox', { name }) as HTMLInputElement;
}

function visibleNames(input: {
  groups: IndexViewItem[];
  favoritesOn: boolean;
  keys: Set<string>;
  pluginId: string;
}) {
  return selectDirectoryGroups({
    groups: input.groups,
    metricIds: [],
    favoritesOn: input.favoritesOn,
    favoriteKeys: input.keys,
    pluginId: input.pluginId,
    hideEmpty: false,
    painted: false,
    outcomes: new Map(),
  }).flatMap((group) => group.child || []).map((item) => item.name).join(',');
}

function BootHarness(props: {
  objectId?: string;
  pluginId?: string;
  groups: IndexViewItem[];
  catalogBusy: boolean;
  instanceId?: string;
  habit: unknown;
  refreshToken?: number;
  saveUserHabit?: (habitKey: string, habitValue: Record<string, unknown>) => Promise<unknown>;
}) {
  const habitRef = useRef(props.habit);
  habitRef.current = props.habit;
  const saveRef = useRef(props.saveUserHabit);
  saveRef.current = props.saveUserHabit;
  const queried = useRef<string[]>([]);
  const getUserHabit = useCallback(() => Promise.resolve(habitRef.current), []);
  const saveUserHabit = useCallback(async (habitKey: string, habitValue: Record<string, unknown>) => {
    if (saveRef.current) {
      return saveRef.current(habitKey, habitValue);
    }
  }, []);
  const directory = useFavoriteDirectory({
    favoriteObjectId: props.objectId ?? 'obj-1',
    pluginId: props.pluginId ?? 'plugin-1',
    groups: props.groups,
    catalogBusy: props.catalogBusy,
    instanceId: props.instanceId ?? 'inst-1',
    getUserHabit,
    saveUserHabit,
  });
  const names = directory.queriesReady
    ? visibleNames({
      groups: props.groups,
      favoritesOn: directory.favoritesOn,
      keys: directory.favoriteKeySet,
      pluginId: props.pluginId ?? 'plugin-1',
    })
    : '';
  if (directory.queriesReady) {
    queried.current = queried.current.concat(names);
  }

  return (
    <div>
      <DirectoryFilterChecks
        favoritesOn={directory.favoritesOn}
        favoritesDisabled={!directory.queriesReady || directory.favoritesLoadFailed}
        favoriteCount={directory.effectiveFavoriteCount}
        hideEmpty={false}
        onFavoritesChange={directory.handleFavoritesSwitch}
        onHideEmptyChange={() => undefined}
      />
      <div data-testid="phase">{directory.queriesReady ? 'ready' : 'held'}</div>
      <div data-testid="visible">{directory.queriesReady ? names : 'held'}</div>
      <div data-testid="queried">{queried.current.filter(Boolean).join('|')}</div>
      <div data-testid="refresh">{props.refreshToken ?? 0}</div>
      <div data-testid="count">{directory.effectiveFavoriteCount}</div>
      <button type="button" onClick={() => directory.releaseFavoritesIfSelectionLeaves(['cpu'])}>
        select-cpu
      </button>
      <button type="button" onClick={() => directory.releaseFavoritesIfSelectionLeaves(['cpu', 'mem'])}>
        select-mixed
      </button>
      {props.groups.flatMap((group) => group.child || []).map((item) => (
        <button key={item.id} type="button" onClick={() => directory.handleToggleStar(item)}>
          {`star-${item.name}`}
        </button>
      ))}
    </div>
  );
}

describe('关注目录初始默认', () => {
  it('有效关注数量按当前目录交集计算，0 不带括号', () => {
    const keys = new Set(['plugin-1:cpu', 'plugin-1:gone', 'other:cpu']);
    expect(countEffectiveFavorites({
      groups: groupsOf(['cpu', 'mem']),
      pluginId: 'plugin-1',
      favoriteKeys: keys,
    })).toBe(1);
    expect(countEffectiveFavorites({
      groups: groupsOf(['cpu']),
      pluginId: '',
      favoriteKeys: keys,
    })).toBe(0);
    expect(favoriteFilterLabel('我关注的指标', 0)).toBe('我关注的指标');
    expect(favoriteFilterLabel('Favorite metrics', 3)).toBe('Favorite metrics (3)');
    expect(favoritesOnAfterCatalogChange({ favoritesOn: true, effectiveCount: 0 })).toBe(false);
    expect(favoritesOnAfterCatalogChange({ favoritesOn: true, effectiveCount: 2 })).toBe(true);
    expect(canQueryDirectoryMetrics({
      favoriteObjectId: 'obj-1',
      favoritesReady: true,
      bootstrapReady: false,
    })).toBe(false);
    expect(zh.monitor.views.favoriteMetricsCount).toBe('我关注的指标 ({count})');
    expect(en.monitor.views.favoriteMetricsCount).toBe('Favorite metrics ({count})');
    expect(zh.monitor.views.favorited).toBe('已关注');
    expect(en.monitor.views.favorite).toBe('Favorite');
    expect(zh.monitor.views.favoriteFilterCleared).toBe('所选指标包含未关注项，已自动取消「我关注的指标」筛选');
    expect(en.monitor.views.favoriteFilterCleared).toBe(
      'Selected metrics include unfavorited items; cleared the "Favorite metrics" filter.',
    );
    expect(zh.monitor.views.favoriteNoneYet).toBe('暂无已关注的指标，请先去关注指标');
    expect(en.monitor.views.favoriteNoneYet).toBe('No favorite metrics yet. Please favorite metrics first.');
    expect(zh.monitor.views.favoriteSelectionCleared).toBe('已清空未关注的指标筛选，切换为我关注的指标');
    expect(en.monitor.views.favoriteSelectionCleared).toBe(
      'Cleared unfavorited metric selection and switched to favorite metrics.',
    );
    expect(selectionIncludesUnfavorited({
      pluginId: 'plugin-1',
      favoriteKeys: keys,
      names: ['cpu'],
    })).toBe(false);
    expect(selectionIncludesUnfavorited({
      pluginId: 'plugin-1',
      favoriteKeys: keys,
      names: ['cpu', 'mem'],
    })).toBe(true);
  });

  it('目录未落地前不查询，落地后有交集则默认只查关注', async () => {
    const groups = groupsOf(['cpu', 'mem', 'disk']);
    const { rerender } = render(
      <BootHarness
        groups={groups}
        catalogBusy
        habit={{ keys: ['plugin-1:cpu', 'plugin-1:mem'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('held');
    });
    expect(screen.getByTestId('visible').textContent).toBe('held');
    expect(screen.getByTestId('queried').textContent).toBe('');

    rerender(
      <BootHarness
        groups={groups}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu', 'plugin-1:mem'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    expect(screen.getByTestId('visible').textContent).toBe('cpu,mem');
    expect(screen.getByTestId('queried').textContent?.split('|').every((item) => item === 'cpu,mem')).toBe(true);
    expect(screen.getByTestId('queried').textContent).not.toContain('disk');
    expect(checkedBox('我关注的指标 (2)').checked).toBe(true);
  });

  it('没有有效关注时保持全量，勾选框不带数字', async () => {
    render(
      <BootHarness
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:missing'], favoritesOn: true }}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    expect(screen.getByTestId('visible').textContent).toBe('cpu,mem');
    expect(checkedBox((name) => name === '我关注的指标').checked).toBe(false);
  });

  it('手动取消后，刷新和切时间不自动勾回；切实例会重置并重新勾选', async () => {
    const groups = groupsOf(['cpu', 'mem']);
    const habit = { keys: ['plugin-1:cpu'], favoritesOn: false };
    const { rerender } = render(
      <BootHarness groups={groups} catalogBusy={false} instanceId="aix" habit={habit} refreshToken={0} />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    fireEvent.click(checkedBox('我关注的指标 (1)'));
    expect(checkedBox('我关注的指标 (1)').checked).toBe(false);

    rerender(
      <BootHarness groups={groupsOf(['cpu', 'mem'])} catalogBusy instanceId="aix" habit={habit} refreshToken={1} />,
    );
    rerender(
      <BootHarness groups={groupsOf(['cpu', 'mem'])} catalogBusy={false} instanceId="aix" habit={habit} refreshToken={2} />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('refresh').textContent).toBe('2');
    });
    expect(checkedBox('我关注的指标 (1)').checked).toBe(false);
    expect(screen.getByTestId('visible').textContent).toBe('cpu,mem');

    rerender(
      <BootHarness groups={groupsOf(['cpu', 'mem'])} catalogBusy instanceId="linux" habit={habit} refreshToken={3} />,
    );
    expect(screen.getByTestId('phase').textContent).toBe('held');
    rerender(
      <BootHarness groups={groupsOf(['cpu', 'mem'])} catalogBusy={false} instanceId="linux" habit={habit} refreshToken={4} />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    expect(screen.getByTestId('visible').textContent).toBe('cpu');
  });

  it('取消最后一个有效关注后回到全量', async () => {
    const confirm = vi.spyOn(Modal, 'confirm').mockImplementation((config) => {
      void config.onOk?.();
      return { destroy: () => undefined, update: () => undefined };
    });
    render(
      <BootHarness
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    fireEvent.click(screen.getByRole('button', { name: 'star-cpu' }));
    await waitFor(() => {
      expect(checkedBox((name) => name === '我关注的指标').checked).toBe(false);
    });
    expect(screen.getByTestId('visible').textContent).toBe('cpu,mem');
    expect(confirm).toHaveBeenCalled();
    confirm.mockRestore();
  });

  it('换对象类型后重新按新目录决定默认勾选', async () => {
    const { rerender } = render(
      <BootHarness
        objectId="obj-1"
        groups={groupsOf(['cpu'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    fireEvent.click(checkedBox('我关注的指标 (1)'));
    rerender(
      <BootHarness
        objectId="obj-2"
        groups={groupsOf(['cpu'])}
        catalogBusy
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
      />,
    );
    expect(screen.getByTestId('phase').textContent).toBe('held');
    rerender(
      <BootHarness
        objectId="obj-2"
        groups={groupsOf(['cpu'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
  });

  it('切到 0 关注页签回全量且不记取消，切回有关注页签会重新勾选', async () => {
    const habit = { keys: ['plugin-1:cpu'], favoritesOn: false };
    const { rerender } = render(
      <BootHarness
        pluginId="plugin-1"
        instanceId="linux"
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy={false}
        habit={habit}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    rerender(
      <BootHarness
        pluginId="plugin-2"
        instanceId="linux"
        groups={groupsOf(['disk'])}
        catalogBusy
        habit={habit}
      />,
    );
    expect(screen.getByTestId('phase').textContent).toBe('held');
    rerender(
      <BootHarness
        pluginId="plugin-2"
        instanceId="linux"
        groups={groupsOf(['disk'])}
        catalogBusy={false}
        habit={habit}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    expect(checkedBox((name) => name === '我关注的指标').checked).toBe(false);
    expect(screen.getByTestId('visible').textContent).toBe('disk');

    rerender(
      <BootHarness
        pluginId="plugin-1"
        instanceId="linux"
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy
        habit={habit}
      />,
    );
    expect(screen.getByTestId('phase').textContent).toBe('held');
    rerender(
      <BootHarness
        pluginId="plugin-1"
        instanceId="linux"
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy={false}
        habit={habit}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    expect(screen.getByTestId('visible').textContent).toBe('cpu');
  });

  it('Linux 切到没有关注的 AIX 目录时回全量，再切回 Linux 会重新勾选', async () => {
    const habit = { keys: ['plugin-1:cpu'], favoritesOn: false };
    const { rerender } = render(
      <BootHarness instanceId="linux" groups={groupsOf(['cpu', 'mem'])} catalogBusy={false} habit={habit} />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    rerender(
      <BootHarness instanceId="aix" groups={groupsOf(['disk'])} catalogBusy habit={habit} />,
    );
    expect(screen.getByTestId('phase').textContent).toBe('held');
    rerender(
      <BootHarness instanceId="aix" groups={groupsOf(['disk'])} catalogBusy={false} habit={habit} />,
    );
    await waitFor(() => {
      expect(checkedBox((name) => name === '我关注的指标').checked).toBe(false);
    });
    expect(screen.getByTestId('visible').textContent).toBe('disk');
    rerender(
      <BootHarness instanceId="linux" groups={groupsOf(['cpu', 'mem'])} catalogBusy={false} habit={habit} />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
  });

  it('下拉选中未关注项时取消筛选并记下来，只选已关注项则保持勾选', async () => {
    const info = vi.spyOn(message, 'info').mockImplementation(() => ({}) as never);
    render(
      <BootHarness
        groups={groupsOf(['cpu', 'mem'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
      />,
    );
    await waitFor(() => {
      expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    });
    fireEvent.click(screen.getByRole('button', { name: 'select-cpu' }));
    expect(checkedBox('我关注的指标 (1)').checked).toBe(true);
    expect(info).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'select-mixed' }));
    expect(checkedBox('我关注的指标 (1)').checked).toBe(false);
    expect(screen.getByTestId('visible').textContent).toBe('cpu,mem');
    expect(info).toHaveBeenCalledWith('所选指标包含未关注项，已自动取消「我关注的指标」筛选');
    info.mockClear();

    fireEvent.click(screen.getByRole('button', { name: 'select-cpu' }));
    expect(checkedBox('我关注的指标 (1)').checked).toBe(false);
    expect(info).not.toHaveBeenCalled();
    info.mockRestore();
  });

  it('没有有效关注时勾选只提示，不勾上也不保存', async () => {
    const save = vi.fn(async () => undefined);
    const info = vi.spyOn(message, 'info').mockImplementation(() => ({}) as never);
    render(
      <BootHarness
        groups={groupsOf(['mem'])}
        catalogBusy={false}
        habit={{ keys: ['plugin-1:cpu'], favoritesOn: false }}
        saveUserHabit={save}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    fireEvent.click(checkedBox((name) => name === '我关注的指标'));
    expect(checkedBox((name) => name === '我关注的指标').checked).toBe(false);
    expect(screen.getByTestId('visible').textContent).toBe('mem');
    expect(save).not.toHaveBeenCalled();
    expect(info).toHaveBeenCalledWith('暂无已关注的指标，请先去关注指标');
    info.mockRestore();
  });
});

function CountHarness() {
  const full = groupsOf(['cpu', 'mem', 'disk']);
  const [picked, setPicked] = useState<string[]>([]);
  const getUserHabit = useCallback(
    () => Promise.resolve({ keys: ['plugin-1:cpu'], favoritesOn: false }),
    [],
  );
  const saveUserHabit = useCallback(async () => undefined, []);
  const directory = useFavoriteDirectory({
    favoriteObjectId: 'obj-1',
    pluginId: 'plugin-1',
    groups: full,
    catalogBusy: false,
    instanceId: 'linux',
    getUserHabit,
    saveUserHabit,
  });
  const shown = picked.length
    ? full.flatMap((group) => group.child || []).filter((item) => picked.includes(item.name)).map((item) => item.name)
    : full.flatMap((group) => group.child || []).map((item) => item.name);
  return (
    <div>
      <span data-testid="count">{directory.effectiveFavoriteCount}</span>
      <span data-testid="shown">{shown.join(',')}</span>
      <button type="button" onClick={() => setPicked(['mem'])}>pick-mem</button>
    </div>
  );
}

function SelectionHarness() {
  const full = groupsOf(['cpu', 'mem']);
  const [metricIds, setMetricIds] = useState<number[]>([]);
  const [shownGroups, setShownGroups] = useState(full);
  const getUserHabit = useCallback(
    () => Promise.resolve({ keys: ['plugin-1:cpu'], favoritesOn: false }),
    [],
  );
  const saveUserHabit = useCallback(async () => undefined, []);
  const directory = useFavoriteDirectory({
    favoriteObjectId: 'obj-1',
    pluginId: 'plugin-1',
    groups: full,
    catalogBusy: false,
    instanceId: 'linux',
    getUserHabit,
    saveUserHabit,
  });
  const names = directory.queriesReady
    ? selectDirectoryGroups({
      groups: shownGroups,
      metricIds,
      favoritesOn: directory.favoritesOn,
      favoriteKeys: directory.favoriteKeySet,
      pluginId: 'plugin-1',
      hideEmpty: false,
      painted: false,
      outcomes: new Map(),
    }).flatMap((group) => group.child || []).map((item) => item.name).join(',')
    : '';
  const checkFavorites = () => {
    const selectedNames = metricNamesByIds(full, metricIds);
    if (directory.handleFavoritesSwitch(true, selectedNames)) {
      setMetricIds([]);
      setShownGroups(full);
    }
  };
  return (
    <div>
      <div data-testid="phase">{directory.queriesReady ? 'ready' : 'held'}</div>
      <div data-testid="ids">{metricIds.join(',')}</div>
      <div data-testid="visible">{names}</div>
      <button
        type="button"
        onClick={() => {
          directory.releaseFavoritesIfSelectionLeaves(['mem']);
          setMetricIds([2]);
          setShownGroups(full.map((group) => ({
            ...group,
            child: (group.child || []).filter((item) => item.name === 'mem'),
          })));
        }}
      >
        pick-mem
      </button>
      <button
        type="button"
        onClick={() => {
          directory.handleFavoritesSwitch(false);
          setMetricIds([1]);
        }}
      >
        uncheck-keep-cpu
      </button>
      <button type="button" onClick={checkFavorites}>check-favorites</button>
    </div>
  );
}

describe('搜索下拉与关注计数', () => {
  it('选中指标后有效关注数仍按完整目录计算', async () => {
    render(<CountHarness />);
    await waitFor(() => {
      expect(screen.getByTestId('count').textContent).toBe('1');
    });
    fireEvent.click(screen.getByRole('button', { name: 'pick-mem' }));
    expect(screen.getByTestId('shown').textContent).toBe('mem');
    expect(screen.getByTestId('count').textContent).toBe('1');
  });

  it('下拉里已关注指标带蓝色星标，搜索仍按名称匹配', () => {
    const groups = groupsOf(['cpu', 'mem']);
    groups[0].child![0].display_name = 'CPU 使用率';
    const favorited = buildGroupedMetricSelectOptions(groups, '', {
      pluginId: 'plugin-1',
      keys: new Set(['plugin-1:cpu']),
    });
    const leaves = favorited.flatMap((group) => (group.options || []) as Array<{ value: number; label: React.ReactNode }>);
    expect(leaves.map((item) => item.value)).toEqual([1, 2]);
    const { container, rerender } = render(<div>{leaves[0].label}</div>);
    const mark = container.querySelector('[data-favorite-mark="true"]');
    expect(mark).toBeTruthy();
    expect(mark?.className).toContain('text-[#2563eb]');
    rerender(<div>{leaves[1].label}</div>);
    expect(container.querySelector('[data-favorite-mark="true"]')).toBeNull();

    const searched = buildGroupedMetricSelectOptions(groups, 'mem', {
      pluginId: 'plugin-1',
      keys: new Set(['plugin-1:cpu']),
    });
    const found = searched.flatMap((group) => (group.options || []) as Array<{ name: string }>);
    expect(found.map((item) => item.name)).toEqual(['mem']);
  });

  it('已选未关注指标后再勾选，会清空已选并展示全部已关注', async () => {
    const info = vi.spyOn(message, 'info').mockImplementation(() => ({}) as never);
    render(<SelectionHarness />);
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    fireEvent.click(screen.getByRole('button', { name: 'pick-mem' }));
    expect(screen.getByTestId('ids').textContent).toBe('2');
    expect(screen.getByTestId('visible').textContent).toBe('mem');
    info.mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'check-favorites' }));
    expect(screen.getByTestId('ids').textContent).toBe('');
    expect(screen.getByTestId('visible').textContent).toBe('cpu');
    expect(info).toHaveBeenCalledWith('已清空未关注的指标筛选，切换为我关注的指标');
    info.mockRestore();
  });

  it('已选指标全都已关注时，再勾选保留左侧已选', async () => {
    const info = vi.spyOn(message, 'info').mockImplementation(() => ({}) as never);
    render(<SelectionHarness />);
    await waitFor(() => {
      expect(screen.getByTestId('phase').textContent).toBe('ready');
    });
    fireEvent.click(screen.getByRole('button', { name: 'uncheck-keep-cpu' }));
    expect(screen.getByTestId('ids').textContent).toBe('1');
    info.mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'check-favorites' }));
    expect(screen.getByTestId('ids').textContent).toBe('1');
    expect(screen.getByTestId('visible').textContent).toBe('cpu');
    expect(info).not.toHaveBeenCalled();
    info.mockRestore();
  });
});

function GateHarness(props: { identity: string }) {
  const gate = useCatalogGate(props.identity);
  return (
    <button type="button" onClick={() => gate.settleCatalog(props.identity)}>
      {gate.catalogPending ? 'pending' : 'settled'}
    </button>
  );
}

describe('目录门闩', () => {
  it('身份变化后要重新等待，settle 别的身份不算落地', () => {
    const { rerender } = render(<GateHarness identity="obj:plugin:inst" />);
    expect(screen.getByRole('button').textContent).toBe('pending');
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByRole('button').textContent).toBe('settled');
    rerender(<GateHarness identity="obj:plugin:inst-2" />);
    expect(screen.getByRole('button').textContent).toBe('pending');
  });
});
