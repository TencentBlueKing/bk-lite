import { describe, expect, it } from 'vitest';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { buildMergedMenuRows } from '../userMergedMenusOverlay';
import type { MergedRoleMenuGroup } from '@/app/system-manager/utils/permissionMenuTitles';

const t = (key: string, _fallback?: string, values?: Record<string, string>) => {
  if (key === 'system.user.form.permissionSourceFrom') {
    return values?.roles || key;
  }
  return key;
};

const tree: TreeDataNode[] = [
  {
    key: 'cmdb',
    title: 'CMDB',
    children: [{ key: 12, title: 'ops' }],
  },
  {
    key: 'node',
    title: '节点管理',
    children: [{ key: 21, title: 'viewer' }],
  },
];

describe('buildMergedMenuRows', () => {
  it('omits apps that have no granted menus', () => {
    const grouped: MergedRoleMenuGroup[] = [
      { appKey: 'cmdb', menus: ['asset-View'], roleIds: [12] },
    ];
    const rows = buildMergedMenuRows(tree, grouped, [12], new Map([['asset', '资产']]), t);
    expect(rows.map((row) => row.key)).toEqual(['cmdb']);
    expect(rows.some((row) => row.source === 'system.user.form.permissionUnauthorized')).toBe(false);
    expect(rows[0].children?.map((child) => child.menuTitle)).toEqual(['资产']);
  });

  it('expands an implicit-all app into every menu with operations checked', () => {
    const withAdmin: TreeDataNode[] = [{
      key: 'cmdb',
      title: 'CMDB',
      children: [{ key: 13, title: 'admin' }],
    }];
    const rows = buildMergedMenuRows(withAdmin, [], [13], new Map(), t, {
      cmdb: [{ name: 'asset', display_name: '资产', operation: ['View', 'Add'] }],
    });
    expect(rows).toHaveLength(1);
    expect(rows[0].children?.map((child) => child.menuTitle)).toEqual(['资产']);
    expect(rows[0].children?.[0].operations.every((operation) => operation.granted)).toBe(true);
    expect(rows[0].source).not.toBe('system.user.form.appAdminTip');
  });

  it('checks only view operations for a module auditor', () => {
    const withAuditor: TreeDataNode[] = [{
      key: 'cmdb',
      title: 'CMDB',
      children: [{ key: 14, title: 'module_auditor' }],
    }];
    const rows = buildMergedMenuRows(withAuditor, [], [14], new Map(), t, {
      cmdb: [{ name: 'asset', display_name: '资产', operation: ['View', 'Add'] }],
    });
    const operations = rows[0].children?.[0].operations || [];
    expect(operations.find((operation) => operation.key === 'View')?.granted).toBe(true);
    expect(operations.find((operation) => operation.key === 'Add')?.granted).toBe(false);
  });

  it('omits leftover groups that have no menus to expand', () => {
    const grouped: MergedRoleMenuGroup[] = [
      { appKey: 'missing-app', menus: [], roleIds: [99] },
    ];
    const rows = buildMergedMenuRows(tree, grouped, [12], new Map(), t);
    expect(rows).toEqual([]);
  });
});
