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

const actionGaps = { icons: 8, groups: 16, buttons: 8 };
const filterMinWidth = 500;
const clusterGap = 16;
const fullActionWidth = assetToolbarClusterWidth(
  ['refresh', 'saved', 'transfer', 'subscription', 'export', 'create'],
  widths,
  actionGaps,
);
const containerFor = (available: number) => available + filterMinWidth + clusterGap + fullActionWidth;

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
  it('辅助组和业务组分别计算组内间距，跨组只加一次组间距', () => {
    const gaps = { icons: 2, groups: 8, buttons: 6 };
    const ids = ['refresh', 'saved', 'transfer', 'export', 'more', 'create'] as const;
    const total = widths.refresh + widths.saved + widths.transfer + widths.export + widths.more + widths.create;
    expect(assetToolbarClusterWidth(ids, widths, gaps)).toBe(total + 2 + 8 + 6 + 6 + 6);
    expect(assetToolbarClusterWidth(['export', 'more', 'create'], widths, gaps))
      .toBe(widths.export + widths.more + widths.create + 6 + 6);
  });

  it('筛选区和全部按钮都放得下时不展示更多', () => {
    expect(fit(containerFor(0))).toEqual({ collapsed: [], showMore: false });
  });

  it('数据订阅和导入导出记录一起进入更多，恢复宽度时一起展开', () => {
    expect(fit(containerFor(-1))).toEqual({
      collapsed: ['subscription', 'transfer'],
      showMore: true,
    });
    expect(fit(containerFor(0)).showMore).toBe(false);
  });

  it('搜索框仍能缩小时优先收纳次要操作，给输入留出空间', () => {
    const collapsedAuxWidth = assetToolbarClusterWidth(
      ['refresh', 'saved', 'export', 'more', 'create'],
      widths,
      actionGaps,
    );
    const result = fitAssetToolbar({
      containerWidth: filterMinWidth + 120 + clusterGap + collapsedAuxWidth,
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
    const collapsedAuxWidth = assetToolbarClusterWidth(
      ['refresh', 'saved', 'export', 'more', 'create'],
      widths,
      actionGaps,
    );
    const input = {
      filterMinWidth,
      filterPreferredWidth: filterMinWidth + 120,
      clusterGap,
      actionGaps,
      actionWidths: widths,
      includeExport: true,
    };
    const threshold = filterMinWidth + 120 + clusterGap + collapsedAuxWidth;
    expect(fitAssetToolbar({ ...input, containerWidth: threshold - 1 }).collapsed)
      .toEqual(['subscription', 'transfer', 'advanced']);
    expect(fitAssetToolbar({ ...input, containerWidth: threshold }).collapsed)
      .toEqual(['subscription', 'transfer']);
  });

  it('高级筛选仅显示图标时，释放的空间可保留导出按钮', () => {
    const collapsedAuxWidth = assetToolbarClusterWidth(
      ['refresh', 'saved', 'export', 'more', 'create'],
      widths,
      actionGaps,
    );
    const result = fitAssetToolbar({
      containerWidth: filterMinWidth + clusterGap + collapsedAuxWidth,
      filterMinWidth,
      filterPreferredWidth: filterMinWidth,
      clusterGap,
      actionGaps,
      actionWidths: { ...widths, advancedIcon: 32 },
      includeExport: true,
    });
    expect(result.collapsed).toEqual(['subscription', 'transfer']);
  });

  it('继续变窄时精简高级筛选后才收导出', () => {
    const afterAux = assetToolbarClusterWidth(
      ['refresh', 'saved', 'export', 'more', 'create'],
      widths,
      actionGaps,
    );
    const afterExport = assetToolbarClusterWidth(
      ['refresh', 'saved', 'more', 'create'],
      widths,
      actionGaps,
    );
    const preferred = filterMinWidth + 120;
    const input = {
      filterMinWidth,
      filterPreferredWidth: preferred,
      clusterGap,
      actionGaps,
      actionWidths: widths,
      includeExport: true,
    };
    expect(fitAssetToolbar({
      ...input,
      containerWidth: filterMinWidth + clusterGap + afterAux,
    }).collapsed).toEqual(['subscription', 'transfer', 'advanced']);
    expect(fitAssetToolbar({
      ...input,
      containerWidth: filterMinWidth + clusterGap + afterExport,
    }).collapsed).toEqual(['subscription', 'transfer', 'advanced', 'export']);
    expect(fitAssetToolbar({
      ...input,
      containerWidth: filterMinWidth + clusterGap + widths.refresh + widths.more + widths.create + actionGaps.groups + actionGaps.buttons,
    })).toEqual({
      collapsed: ['subscription', 'transfer', 'advanced', 'export', 'saved'],
      showMore: true,
    });
  });

  it('新建始终留在外面，极窄时也不收进更多', () => {
    expect(fit(containerFor(-400)).collapsed).not.toContain('create');
    expect(fit(containerFor(-400)).showMore).toBe(true);
  });

  it('没有导出权限时不给导出留位，也不会把它收进更多', () => {
    const noExportWidth = assetToolbarClusterWidth(
      ['refresh', 'saved', 'transfer', 'subscription', 'create'],
      widths,
      actionGaps,
    );
    expect(fit(filterMinWidth + clusterGap + noExportWidth, false)).toEqual({ collapsed: [], showMore: false });
    expect(fit(1, false)).toEqual({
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
