import { describe, expect, it } from 'vitest';

import {
  assetToolbarClusterWidth,
  fitAssetToolbar,
  readClusterMinWidth,
  type AssetToolbarFitInput,
  type AssetToolbarWidths,
} from '../assetToolbarFit';

const widths: AssetToolbarWidths = {
  advanced: 112,
  advancedIcon: 48,
  saved: 32,
  refresh: 32,
  transfer: 32,
  subscription: 100,
  export: 80,
  create: 90,
  more: 72,
};

const actionGaps = { icons: 4, groups: 12, buttons: 8 };
const filterMinWidth = 500;
const clusterGap = 12;
// 预留完整的高级筛选、收藏、刷新及组内间距。
const containerFor = (available: number) => available + filterMinWidth + clusterGap + widths.advanced + widths.saved + widths.refresh + 4 + 4 + 12;

function fit(containerWidth: number, includeExport = true) {
  const input: AssetToolbarFitInput = {
    containerWidth,
    filterMinWidth,
    filterPreferredWidth: filterMinWidth,
    clusterGap,
    actionGaps,
    actionWidths: widths,
    includeExport,
  };
  return fitAssetToolbar(input);
}

describe('资产工具栏按实测宽度收起', () => {
  it('窄屏分别计算图标、分组和下拉按钮间距，折叠收藏后少算一个图标间距', () => {
    const gaps = { icons: 2, groups: 8, buttons: 6 };
    const ids = ['advancedIcon', 'refresh', 'export', 'more', 'create'] as const;
    const total = widths.advancedIcon + widths.refresh + widths.export + widths.more + widths.create;
    expect(assetToolbarClusterWidth(ids, widths, gaps)).toBe(total + 2 + 8 + 6 + 6);
    expect(assetToolbarClusterWidth(['advancedIcon', 'saved', ...ids.slice(1)], widths, gaps))
      .toBe(total + widths.saved + 2 + 2 + 8 + 6 + 6);
  });

  it('筛选区和全部按钮都放得下时不展示更多', () => {
    // 32+100+80+90 + 3*8 = 326
    expect(fit(containerFor(326))).toEqual({ collapsed: [], showMore: false });
  });

  it('数据订阅和导入导出记录一起进入更多，恢复宽度时一起展开', () => {
    for (const available of [325, 298, 258]) {
      expect(fit(containerFor(available))).toEqual({
        collapsed: ['subscription', 'transfer'],
        showMore: true,
      });
    }
    expect(fit(containerFor(326)).showMore).toBe(false);
  });

  it('搜索框仍能缩小时优先收纳次要操作，给输入留出空间', () => {
    const result = fitAssetToolbar({
      containerWidth: containerFor(380),
      filterMinWidth,
      filterPreferredWidth: filterMinWidth + 120,
      clusterGap,
      actionGaps,
      actionWidths: widths,
      includeExport: true,
    });
    expect(result.collapsed).toEqual(['subscription', 'transfer']);
  });

  it('输入区仍能放下最小宽度时就精简高级筛选，恢复常规宽度后展开', () => {
    const input = {
      filterMinWidth,
      filterPreferredWidth: filterMinWidth + 120,
      clusterGap,
      actionGaps,
      actionWidths: widths,
      includeExport: true,
    };
    const threshold = containerFor(258 + 120);
    expect(fitAssetToolbar({ ...input, containerWidth: threshold - 1 }).collapsed)
      .toEqual(['subscription', 'transfer', 'advanced']);
    expect(fitAssetToolbar({ ...input, containerWidth: threshold }).collapsed)
      .toEqual(['subscription', 'transfer']);
  });

  it('高级筛选仅显示图标时，释放的空间可保留导出按钮', () => {
    const result = fitAssetToolbar({
      containerWidth: containerFor(178),
      filterMinWidth,
      filterPreferredWidth: filterMinWidth,
      clusterGap,
      actionGaps,
      actionWidths: { ...widths, advancedIcon: 32 },
      includeExport: true,
    });
    expect(result.collapsed).toEqual(['subscription', 'transfer', 'advanced']);
  });

  it('继续变窄时精简高级筛选后才收导出', () => {
    expect(fit(containerFor(257))).toEqual({
      collapsed: ['subscription', 'transfer', 'advanced'],
      showMore: true,
    });
    expect(fit(containerFor(194)).collapsed).toEqual(['subscription', 'transfer', 'advanced']);
    expect(fit(containerFor(193)).collapsed).toEqual(['subscription', 'transfer', 'advanced', 'export']);
    expect(fit(containerFor(105))).toEqual({
      collapsed: ['subscription', 'transfer', 'advanced', 'export', 'saved'],
      showMore: true,
    });
  });

  it('新建始终留在外面，极窄时也不收进更多', () => {
    expect(fit(containerFor(1)).collapsed).not.toContain('create');
    expect(fit(containerFor(1)).showMore).toBe(true);
  });

  it('没有导出权限时不给导出留位，也不会把它收进更多', () => {
    // 32+100+90 + 2*8 = 238
    expect(fit(containerFor(238), false)).toEqual({ collapsed: [], showMore: false });
    expect(fit(containerFor(1), false)).toEqual({
      collapsed: ['subscription', 'transfer', 'advanced', 'saved'],
      showMore: true,
    });
  });

  it('宽度还没量到时先全部展开，避免首帧把按钮闪进更多', () => {
    expect(fit(0)).toEqual({ collapsed: [], showMore: false });
    expect(fitAssetToolbar({
      containerWidth: 2000,
      filterMinWidth,
      filterPreferredWidth: filterMinWidth,
      clusterGap,
      actionGaps,
      actionWidths: { ...widths, create: 0 },
      includeExport: true,
    })).toEqual({ collapsed: [], showMore: false });
  });
});

describe('筛选区最小宽度', () => {
  it('用子项 min-width 求和，嵌套弹性组递归，不把当前被压扁的宽度当成下限', () => {
    const root = document.createElement('div');
    root.style.display = 'flex';
    root.style.gap = '8px';

    const refresh = document.createElement('div');
    refresh.style.minWidth = '32px';

    const cluster = document.createElement('div');
    cluster.dataset.toolbarCluster = 'true';
    cluster.style.display = 'flex';
    cluster.style.gap = '8px';
    cluster.style.minWidth = '0px';
    cluster.style.width = '40px';

    const field = document.createElement('div');
    field.style.minWidth = '120px';
    const input = document.createElement('div');
    input.style.minWidth = '140px';
    input.style.maxWidth = '240px';
    cluster.append(field, input);

    const hidden = document.createElement('div');
    hidden.style.display = 'none';
    hidden.style.minWidth = '999px';

    root.append(refresh, cluster, hidden);
    document.body.append(root);

    expect(readClusterMinWidth(root)).toBe(32 + 8 + 120 + 8 + 140);
    expect(readClusterMinWidth(root, true)).toBe(32 + 8 + 120 + 8 + 240);
    root.remove();
  });
});
