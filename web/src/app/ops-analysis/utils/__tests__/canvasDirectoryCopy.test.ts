import { describe, expect, it } from 'vitest';

import type { DirItem } from '@/app/ops-analysis/types';
import {
  buildCopyDirectoryTree,
  buildDirectoryEditPayload,
  collectDirectoryChainGroupIds,
  collectDirectoryExpandKeys,
  convergeCopyGroups,
  defaultCopyGroups,
  filterGroupTreeByAllowedIds,
  filterViewOnlyCanvasMenuKeys,
  getSidebarCanvasMenuKeys,
  getSidebarDirectoryMenuKeys,
  hasInstanceOperate,
  isBuiltinCanvasGroupEditable,
  isBuiltinDirectory,
  retainAllowedGroupIds,
  shouldShowCanvasCopyAction,
} from '../canvasDirectoryCopy';

const tree: DirItem[] = [
  {
    id: 'directory_1',
    data_id: '1',
    name: '根目录',
    type: 'directory',
    groups: [1, 2, 3],
    children: [
      {
        id: 'directory_2',
        data_id: '2',
        name: '子目录',
        type: 'directory',
        groups: [1, 2],
        children: [
          {
            id: 'dashboard_9',
            data_id: '9',
            name: '运营盘',
            type: 'dashboard',
            groups: [1],
          },
        ],
      },
      {
        id: 'directory_3',
        data_id: '3',
        name: '内置目录',
        type: 'directory',
        is_build_in: true,
        groups: [1],
        children: [
          {
            id: 'directory_4',
            data_id: '4',
            name: '内置下的用户目录',
            type: 'directory',
            groups: [1],
          },
        ],
      },
    ],
  },
];

describe('builtin directory visibility edit', () => {
  it('treats only builtin directories as organization-editable builtins', () => {
    expect(isBuiltinDirectory({ type: 'directory', is_build_in: true })).toBe(true);
    expect(isBuiltinDirectory({ type: 'directory', is_build_in: false })).toBe(false);
    expect(isBuiltinDirectory({ type: 'dashboard', is_build_in: true })).toBe(false);
  });

  it('offers only edit on builtin directories', () => {
    expect(getSidebarDirectoryMenuKeys({ type: 'directory', is_build_in: true })).toEqual(['edit']);
    expect(getSidebarDirectoryMenuKeys({ type: 'dashboard', is_build_in: true })).toEqual([]);
  });

  it('submits only groups when editing a builtin directory', () => {
    expect(
      buildDirectoryEditPayload(
        { type: 'directory', is_build_in: true },
        { name: '内置目录', desc: '不可改', groups: [1, 2] },
      ),
    ).toEqual({ groups: [1, 2] });
    expect(
      buildDirectoryEditPayload(
        { type: 'directory' },
        { name: '自定义目录', desc: '说明', groups: [1] },
      ),
    ).toEqual({ name: '自定义目录', desc: '说明', groups: [1] });
    expect(
      buildDirectoryEditPayload(
        { type: 'dashboard', is_build_in: true },
        { name: '内置盘', desc: '不可改', groups: [1] },
      ),
    ).toEqual({ groups: [1] });
    expect(
      buildDirectoryEditPayload(
        { type: 'report', is_build_in: true },
        { name: '内置报表', desc: '不可改', groups: undefined },
      ),
    ).toEqual({ groups: [] });
    expect(
      buildDirectoryEditPayload(
        { type: 'networkTopology', is_build_in: true },
        { name: '网络拓扑', desc: '说明', groups: [1] },
      ),
    ).toEqual({ name: '网络拓扑', desc: '说明', groups: [1] });
  });
});

describe('canvas copy menu', () => {
  it('offers copy on ordinary and builtin canvases, not directories', () => {
    expect(shouldShowCanvasCopyAction({ type: 'dashboard' })).toBe(true);
    expect(shouldShowCanvasCopyAction({ type: 'networkTopology' })).toBe(true);
    expect(shouldShowCanvasCopyAction({ type: 'directory' })).toBe(false);
    expect(
      getSidebarCanvasMenuKeys({
        type: 'dashboard',
        permissions: ['View', 'Operate'],
      }),
    ).toEqual(['edit', 'delete', 'copy', 'export', 'importUpdate']);
    expect(getSidebarCanvasMenuKeys({ type: 'dashboard' })).toEqual([
      'export',
      'addToCarousel',
    ]);
    expect(
      getSidebarCanvasMenuKeys({ type: 'dashboard', permissions: ['View'] }),
    ).toEqual(['export', 'addToCarousel']);
    expect(
      getSidebarCanvasMenuKeys({
        type: 'dashboard',
        is_build_in: true,
        permissions: ['View'],
      }),
    ).toEqual(['copy', 'export']);
    expect(getSidebarCanvasMenuKeys({ type: 'dashboard', is_build_in: true })).toEqual([
      'copy',
      'export',
    ]);
    expect(
      getSidebarCanvasMenuKeys(
        { type: 'networkTopology', is_build_in: true },
        { canEditCatalogue: true },
      ),
    ).toEqual(['copy', 'export', 'edit', 'delete']);
    expect(getSidebarCanvasMenuKeys({ type: 'directory' })).toEqual([]);
  });

  it('offers edit groups on the five builtin canvases only with catalogue edit permission', () => {
    const builtinTypes = ['dashboard', 'topology', 'architecture', 'screen', 'report'] as const;
    for (const type of builtinTypes) {
      expect(isBuiltinCanvasGroupEditable({ type, is_build_in: true })).toBe(true);
      expect(isBuiltinCanvasGroupEditable({ type, is_build_in: false })).toBe(false);
      expect(getSidebarCanvasMenuKeys({ type, is_build_in: true })).toEqual([
        'copy',
        'export',
      ]);
      expect(
        getSidebarCanvasMenuKeys({ type, is_build_in: true }, { canEditCatalogue: true }),
      ).toEqual(['editGroup', 'copy', 'export']);
    }
    expect(isBuiltinCanvasGroupEditable({ type: 'networkTopology', is_build_in: true })).toBe(
      false,
    );
    expect(isBuiltinCanvasGroupEditable({ type: 'directory', is_build_in: true })).toBe(false);
  });

  it('offers import update on every ordinary canvas and never on builtins', () => {
    const canvasTypes = ['dashboard', 'topology', 'architecture', 'screen', 'report', 'networkTopology'] as const;
    for (const type of canvasTypes) {
      expect(
        getSidebarCanvasMenuKeys({ type, permissions: ['View', 'Operate'] }),
      ).toContain('importUpdate');
      expect(getSidebarCanvasMenuKeys({ type, is_build_in: true })).not.toContain('importUpdate');
    }
    expect(getSidebarCanvasMenuKeys({ type: 'directory' })).not.toContain('importUpdate');
  });
});

describe('copy directory tree', () => {
  it('keeps directory structure, omits builtin targets, and ignores canvases', () => {
    const options = buildCopyDirectoryTree(tree);
    expect(options).toEqual([
      {
        title: '根目录',
        value: 1,
        key: 1,
        disabled: false,
        children: [
          {
            title: '子目录',
            value: 2,
            key: 2,
            disabled: false,
          },
          {
            title: '内置下的用户目录',
            value: 4,
            key: 4,
            disabled: false,
          },
        ],
      },
    ]);
  });
});

describe('directory chain groups', () => {
  it('intersects groups along the directory chain', () => {
    expect(collectDirectoryChainGroupIds(tree, 2)).toEqual([1, 2]);
    expect(collectDirectoryExpandKeys(tree, 2)).toEqual(['directory_1', 'directory_2']);
  });

  it('keeps only groups inside the ancestor intersection when editing a builtin canvas', () => {
    const chain: DirItem[] = [
      {
        id: 'directory_10',
        data_id: '10',
        name: '祖先',
        type: 'directory',
        groups: [1, 2],
        children: [
          {
            id: 'directory_11',
            data_id: '11',
            name: '父目录',
            type: 'directory',
            groups: [2, 9],
            children: [
              {
                id: 'dashboard_12',
                data_id: '12',
                name: '内置盘',
                type: 'dashboard',
                is_build_in: true,
                groups: [2, 9],
              },
            ],
          },
        ],
      },
    ];
    const allowed = collectDirectoryChainGroupIds(chain, '11');
    expect(allowed).toEqual([2]);
    expect(retainAllowedGroupIds([2, 9], allowed)).toEqual([2]);
    expect(
      filterGroupTreeByAllowedIds(
        [
          { title: '允许', value: 2, key: 2 },
          { title: '越界', value: 9, key: 9 },
        ],
        allowed,
      ).map((node) => node.value),
    ).toEqual([2]);
  });
});

describe('instance operate', () => {
  it('fails closed when permissions are missing and keeps Operate explicit', () => {
    expect(hasInstanceOperate(undefined)).toBe(false);
    expect(hasInstanceOperate(null)).toBe(false);
    expect(hasInstanceOperate(['View'])).toBe(false);
    expect(hasInstanceOperate(['View', 'Operate'])).toBe(true);
  });

  it('filters view-only sidebar keys from the shared helper', () => {
    expect(
      filterViewOnlyCanvasMenuKeys(
        { type: 'dashboard', permissions: ['View'] },
        ['edit', 'delete', 'copy', 'export', 'importUpdate', 'addToCarousel'],
      ),
    ).toEqual(['export', 'addToCarousel']);
    expect(
      filterViewOnlyCanvasMenuKeys(
        { type: 'dashboard', permissions: ['View', 'Operate'] },
        ['edit', 'export', 'addToCarousel'],
      ),
    ).toEqual(['edit', 'export', 'addToCarousel']);
  });
});

describe('copy groups defaults', () => {
  it('defaults to the current org when it is allowed, then converges on directory switch', () => {
    expect(defaultCopyGroups([1, 2], 1)).toEqual([1]);
    expect(defaultCopyGroups([2, 3], 1)).toEqual([]);
    expect(convergeCopyGroups([1, 8], [2, 3], 2)).toEqual([2]);
    expect(convergeCopyGroups([2], [2, 3], 1)).toEqual([2]);
  });
});

describe('filter group tree', () => {
  it('keeps allowed orgs and disables ancestors that are only structural', () => {
    const filtered = filterGroupTreeByAllowedIds(
      [
        {
          title: '集团',
          value: 10,
          key: 10,
          children: [
            { title: '允许', value: 1, key: 1 },
            { title: '越界', value: 99, key: 99 },
          ],
        },
      ],
      [1],
    );
    expect(filtered).toEqual([
      {
        title: '集团',
        value: 10,
        key: 10,
        disabled: true,
        children: [{ title: '允许', value: 1, key: 1, disabled: false }],
      },
    ]);
  });
});
