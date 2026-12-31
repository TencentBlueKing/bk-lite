import { describe, expect, it } from 'vitest';

import { hasInstanceOperate } from '../canvasDirectoryCopy';
import { canPersistCanvasRefreshInterval } from '../canvasRefreshInterval';
import type { RecentCanvasRecord } from '../recentCanvasStorage';
import fs from 'node:fs';
import {
  resolveRecentCanvasItem,
  syncCanvasSelectionAccess,
} from '../recentCanvasSelection';
import type { DirItem } from '@/app/ops-analysis/types';

const recent = (overrides: Partial<RecentCanvasRecord> = {}): RecentCanvasRecord => ({
  id: 'dir-11',
  dataId: '101',
  type: 'dashboard',
  name: '经营盘',
  viewedAt: 1,
  ...overrides,
});

const treeNode = (overrides: Partial<DirItem> = {}): DirItem => ({
  id: 'dir-11',
  data_id: '101',
  name: '经营盘',
  type: 'dashboard',
  is_build_in: false,
  permissions: ['View', 'Operate'],
  ...overrides,
});

const tree: DirItem[] = [
  {
    id: 'folder-1',
    data_id: '1',
    name: '目录',
    type: 'directory',
    children: [treeNode()],
  },
];

describe('recent canvas selection permissions', () => {
  it('keeps Operate when opening a recent canvas that exists in the directory tree', () => {
    const selected = resolveRecentCanvasItem(recent(), tree);

    expect(selected.permissions).toEqual(['View', 'Operate']);
    expect(selected.is_build_in).toBe(false);
    expect(hasInstanceOperate(selected.permissions)).toBe(true);
    expect(
      canPersistCanvasRefreshInterval({
        shareMode: false,
        isBuiltIn: Boolean(selected.is_build_in),
        hasEditPermission: hasInstanceOperate(selected.permissions),
      }),
    ).toBe(true);
  });

  it('keeps view-only when the matched recent canvas only has View', () => {
    const selected = resolveRecentCanvasItem(recent(), [
      treeNode({ permissions: ['View'] }),
    ]);

    expect(selected.permissions).toEqual(['View']);
    expect(hasInstanceOperate(selected.permissions)).toBe(false);
    expect(
      canPersistCanvasRefreshInterval({
        shareMode: false,
        isBuiltIn: Boolean(selected.is_build_in),
        hasEditPermission: hasInstanceOperate(selected.permissions),
      }),
    ).toBe(false);
  });

  it('syncs Operate from the tree or canvas detail when the opened item has no permissions yet', () => {
    const opened = resolveRecentCanvasItem(recent(), []);
    expect(hasInstanceOperate(opened.permissions)).toBe(false);

    const fromTree = syncCanvasSelectionAccess(opened, treeNode());
    expect(hasInstanceOperate(fromTree.permissions)).toBe(true);

    const fromDetail = syncCanvasSelectionAccess(opened, {
      id: '101',
      data_id: '101',
      name: '经营盘',
      type: 'dashboard',
      permissions: ['View', 'Operate'],
      is_build_in: false,
    });
    expect(hasInstanceOperate(fromDetail.permissions)).toBe(true);
  });

  it('syncs view-only detail onto an opened item and does not grant Operate', () => {
    const opened = resolveRecentCanvasItem(recent(), []);
    const synced = syncCanvasSelectionAccess(opened, {
      data_id: '101',
      type: 'dashboard',
      permissions: ['View'],
      is_build_in: false,
    });

    expect(synced.permissions).toEqual(['View']);
    expect(hasInstanceOperate(synced.permissions)).toBe(false);
  });

  it('opens recent canvases through the directory node and syncs missing access fields', () => {
    const page = fs.readFileSync(
      'src/app/ops-analysis/(pages)/view/page.tsx',
      'utf8',
    );
    expect(page).toContain('resolveRecentCanvasItem(item, directoryTreeRef.current)');
    expect(page).toContain('syncCanvasSelectionAccess');
    expect(page).toContain('onTreeLoaded={handleDirectoryTreeLoaded}');
  });
});
