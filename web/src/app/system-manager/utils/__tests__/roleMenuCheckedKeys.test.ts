import { describe, expect, it } from 'vitest';
import type { Menu } from '@/app/system-manager/types/application';
import {
  allCheckedKeys,
  applyMenuOperationToggle,
  canEditSharedRoleMenus,
  copiedRoleCheckedKeys,
  checkedKeysToStoredMenus,
  filterMenusWithGrants,
  menuNodeCheckState,
  flattenMenuRows,
  implicitRoleAccessTip,
  restrictRowsToGranted,
  roleHasImplicitAllMenus,
  permissionSelectionSignature,
  storedMenusToCheckedKeys,
  viewOnlyCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';

const menus: Menu[] = [
  {
    name: 'asset',
    operation: ['View', 'Add', 'Edit'],
    children: [{ name: 'model', operation: ['View', 'Operate'] }],
  },
  { name: 'setting', operation: ['View', 'Edit'] },
];

describe('roleMenuCheckedKeys', () => {
  it('treats permission selection as unchanged when only order differs', () => {
    const saved = { asset: ['Add', 'View'], model: [] };
    const edited = { model: [''], asset: ['View', 'Add'] };
    expect(permissionSelectionSignature(saved)).toBe(permissionSelectionSignature(edited));
    expect(permissionSelectionSignature({ asset: ['View'] })).not.toBe(permissionSelectionSignature(saved));
  });

  it('round-trips stored menus and checked keys', () => {
    const stored = ['asset-View', 'asset-Add', 'model-Operate'];
    const checked = storedMenusToCheckedKeys(stored);
    expect(checked).toEqual({ asset: ['View', 'Add'], model: ['Operate'] });
    expect(checkedKeysToStoredMenus(checked)).toEqual(stored);
  });

  it('builds view-only and all-operation maps from the menu tree', () => {
    expect(viewOnlyCheckedKeys(menus)).toEqual({
      asset: ['View'],
      model: ['View'],
      setting: ['View'],
    });
    expect(allCheckedKeys(menus)).toEqual({
      asset: ['View', 'Add', 'Edit'],
      model: ['View', 'Operate'],
      setting: ['View', 'Edit'],
    });
  });

  it('keeps parent rows when only a child is granted', () => {
    const filtered = filterMenusWithGrants(menus, { model: ['View'] });
    expect(filtered.map((menu) => menu.name)).toEqual(['asset']);
    expect(filtered[0].children?.map((child) => child.name)).toEqual(['model']);
  });

  it('flattens nested menus into two-column rows', () => {
    expect(flattenMenuRows(menus).map((row) => row.name)).toEqual(['asset', 'model', 'setting']);
  });

  it('keeps only granted operations when restricting rows', () => {
    const rows = restrictRowsToGranted(flattenMenuRows(menus), {
      asset: ['View'],
      setting: ['View', 'Edit'],
    });
    expect(rows).toEqual([
      { name: 'asset', title: 'asset', operations: ['View'] },
      { name: 'setting', title: 'setting', operations: ['View', 'Edit'] },
    ]);
  });

  it('copies admin as all operations even when stored menus are empty', () => {
    expect(copiedRoleCheckedKeys('admin', menus, [])).toEqual(allCheckedKeys(menus));
    expect(copiedRoleCheckedKeys('guest', menus, ['asset-View'])).toEqual({ asset: ['View'] });
  });

  it('describes implicit admin and module roles instead of listing stored menus', () => {
    const t = (key: string) => key;
    expect(roleHasImplicitAllMenus('admin')).toBe(true);
    expect(implicitRoleAccessTip('admin', 'CMDB', t)).toBe('system.user.form.appAdminTip');
    expect(implicitRoleAccessTip('module_auditor', 'CMDB', t)).toBe('system.role.moduleAuditorDesc');
  });

  it('blocks inherited, admin and module roles from editing shared menus', () => {
    expect(canEditSharedRoleMenus('ops', false)).toBe(true);
    expect(canEditSharedRoleMenus('ops', true)).toBe(false);
    expect(canEditSharedRoleMenus('admin', false)).toBe(false);
    expect(canEditSharedRoleMenus('module_admin', false)).toBe(false);
  });

  it('checks a view operation when another operation is turned on', () => {
    expect(applyMenuOperationToggle({}, 'asset', 'Add', true, ['View', 'Add', 'Edit'])).toEqual({
      asset: ['Add', 'View'],
    });
    expect(applyMenuOperationToggle({ asset: ['View'] }, 'asset', 'Add', true, ['View', 'Add'])).toEqual({
      asset: ['View', 'Add'],
    });
    expect(applyMenuOperationToggle({}, 'script', 'Operate', true, ['查看脚本', 'Operate'])).toEqual({
      script: ['Operate', '查看脚本'],
    });
  });

  it('clears the menu when a view operation is turned off and leaves other operations when a non-view is turned off', () => {
    expect(applyMenuOperationToggle({ asset: ['View', 'Add', 'Edit'] }, 'asset', 'View', false, ['View', 'Add', 'Edit'])).toEqual({
      asset: [],
    });
    expect(applyMenuOperationToggle({ script: ['查看脚本', 'Operate'] }, 'script', '查看脚本', false, ['查看脚本', 'Operate'])).toEqual({
      script: [],
    });
    expect(applyMenuOperationToggle({ asset: ['View', 'Add'] }, 'asset', 'Add', false, ['View', 'Add'])).toEqual({
      asset: ['View'],
    });
  });

  it('counts every descendant when deciding a parent checkbox', () => {
    const tree: Menu = {
      name: 'root',
      children: [{
        name: 'group',
        children: [{ name: 'leaf', operation: ['View', 'Add'] }],
      }],
    };
    expect(menuNodeCheckState(tree, { leaf: ['View', 'Add'] })).toEqual({ checked: true, indeterminate: false });
    expect(menuNodeCheckState(tree, { leaf: ['View'] })).toEqual({ checked: false, indeterminate: true });
    expect(menuNodeCheckState(tree, {})).toEqual({ checked: false, indeterminate: false });
  });
});
