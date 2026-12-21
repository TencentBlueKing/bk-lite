import { resolveRoleTreeLabel } from '@/app/system-manager/utils/roleTreeUtils';
import { describe, expect, it } from 'vitest';
import { clientsForRoleTree, processRoleTreeData } from '@/app/system-manager/utils/userFormUtils';

const data = [{ id: 1, name: 'cmdb', children: [
  { id: 10, name: 'module_admin', builtin: 'module' },
  { id: 11, name: 'module_auditor', builtin: 'module' },
  { id: 12, name: 'normal' },
] }];

describe('user role tree module-role visibility', () => {
  it('hides module roles unless the platform superuser explicitly enables them', () => {
    expect(processRoleTreeData(data)[0].children?.map((node) => node.key)).toEqual([12]);
    expect(processRoleTreeData(data, 'External', false)[0].children?.map((node) => node.key)).toEqual([12]);
    expect(processRoleTreeData(data, 'External', true)[0].children?.map((node) => node.key)).toEqual([10, 11, 12]);
  });
});

it('keeps console out of the client list used to load a role tree', () => {
  expect(clientsForRoleTree([
    { name: 'cmdb' },
    { name: 'ops-console' },
    { name: 'monitor' },
  ]).map((client) => client.name)).toEqual(['cmdb', 'monitor']);
});

it('labels a module role from the user tree without the parent app name', () => {
  const nodes = processRoleTreeData([{ ...data[0], display_name: '资产管理', is_build_in: true }], 'External', true);
  const node = nodes[0].children?.[0];
  expect(node).toBeDefined();
  const t = (key: string, fallback?: string) => {
    if (key === 'apps.cmdb') return 'CMDB';
    if (key === 'system.role.moduleAdmin') return '模块管理员';
    return fallback || key;
  };
  if (node) expect(resolveRoleTreeLabel(node, t)).toBe('模块管理员');
});
