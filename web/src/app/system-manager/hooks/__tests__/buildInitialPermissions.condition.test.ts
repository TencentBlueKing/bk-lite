import { describe, expect, it } from 'vitest';
import { buildModuleTree } from '@/app/system-manager/constants/application';
import { buildInitialPermissions } from '../usePermissionData';
import type { PermissionConfig } from '@/app/system-manager/types/permission';

const catalog = [
  {
    name: 'instances',
    display_name: 'Instance',
    children: [{ name: 'host', display_name: 'Host' }],
  },
];

describe('buildInitialPermissions condition grants', () => {
  it('keeps CMDB instance conditionData when hydrating nested module values', () => {
    const permissions = buildInitialPermissions({
      moduleList: ['instances'],
      hasValue: true,
      moduleTree: buildModuleTree(catalog),
      value: {
        instances: {
          host: {
            type: 'specific',
            allEnabled: false,
            allPermissions: { view: false, operate: false },
            specificData: [],
            conditionData: [{
              id: 'condition:host-name',
              name: '按条件',
              view: true,
              operate: false,
              query_list: [{ field: 'inst_name', type: 'str=', value: 'web-1' }],
            }],
          },
        },
      },
    });

    const host = (permissions.instances as Record<string, PermissionConfig>).host;
    expect(host.conditionData).toEqual([{
      id: 'condition:host-name',
      name: '按条件',
      view: true,
      operate: false,
      query_list: [{ field: 'inst_name', type: 'str=', value: 'web-1' }],
    }]);
  });
});
