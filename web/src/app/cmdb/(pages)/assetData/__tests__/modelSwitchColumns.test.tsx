import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AliveScope } from 'react-activation';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { OrgScopeContent } from '@/app/(core)/OrgScopeContent';
import AssetData from '../page';

const { api, modelList } = vi.hoisted(() => ({
  modelList: [
    { model_id: 'host', classification_id: 'host_manage', model_name: '主机', icn: 'host' },
    { model_id: 'switch', classification_id: 'network_device', model_name: '交换机', icn: 'switch' },
  ],
  api: {
    getClassificationList: vi.fn(),
    getModelAssociationTypes: vi.fn(),
    getModelAssociations: vi.fn(),
    getModelAttrList: vi.fn(),
    getModelAttrGroupsFullInfo: vi.fn(),
    getInstanceProxys: vi.fn(),
    searchInstances: vi.fn(),
    getModelInstanceCount: vi.fn(),
    getInstanceShowFieldDetail: vi.fn(),
    setInstanceShowFieldSettings: vi.fn(),
    deleteInstance: vi.fn(),
    batchDeleteInstances: vi.fn(),
    getCollectTaskNames: vi.fn(),
  },
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: { id: '9', name: 'Org' }, userId: 'user-1' }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [], loading: false }),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/cmdb/assetData',
  useSearchParams: () => new URLSearchParams('modelId=host&classificationId=host_manage'),
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useModelApi: () => ({
    getModelAssociationTypes: api.getModelAssociationTypes,
    getModelAssociations: api.getModelAssociations,
    getModelAttrList: api.getModelAttrList,
    getModelAttrGroupsFullInfo: api.getModelAttrGroupsFullInfo,
  }),
  useClassificationApi: () => ({ getClassificationList: api.getClassificationList }),
  useInstanceApi: () => ({
    getInstanceProxys: api.getInstanceProxys,
    searchInstances: api.searchInstances,
    getModelInstanceCount: api.getModelInstanceCount,
    getInstanceShowFieldDetail: api.getInstanceShowFieldDetail,
    setInstanceShowFieldSettings: api.setInstanceShowFieldSettings,
    deleteInstance: api.deleteInstance,
    batchDeleteInstances: api.batchDeleteInstances,
  }),
  useCollectApi: () => ({ getCollectTaskNames: api.getCollectTaskNames }),
}));

vi.mock('@/app/module-link/api', () => ({
  useModuleLinkApi: () => ({ createCmdbMonitorTask: vi.fn() }),
}));

vi.mock('@/app/cmdb/context/common', () => ({
  useCommon: () => ({ modelList, userList: [] }),
  useCmdbUserList: () => [],
}));

vi.mock('@/app/cmdb/hooks/useTransferTasks', () => ({
  useTransferTasks: () => ({
    tasks: [],
    error: '',
    loading: false,
    canSubmit: true,
    refresh: vi.fn(),
    submitted: vi.fn(),
  }),
}));

vi.mock('@/app/cmdb/hooks/useFollowedAssets', () => ({
  useFollowedAssets: () => ({
    isFollowed: () => false,
    followAsset: vi.fn(),
    unfollowAsset: vi.fn(),
  }),
}));

vi.mock('@/app/cmdb/hooks/useSubscription', () => ({
  useSubscriptionMutation: () => ({ submitting: false, createRule: vi.fn() }),
  useQuickSubscribeDefaults: () => ({
    source: 'drawer',
    model_id: '',
    model_name: '',
    filter_type: 'instances',
    instance_filter: { instance_uuids: [] },
    name: '',
    organization: 0,
    recipients: { users: [] },
  }),
}));

vi.mock('@/app/cmdb/utils/collectTask', () => ({
  ensureCollectTaskMap: vi.fn().mockResolvedValue({}),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: () => true }),
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('@/components/group-tree-select', () => ({
  default: () => null,
}));

vi.mock('@/components/custom-table', () => ({
  default: ({
    dataSource = [],
    columns = [],
  }: {
    dataSource?: Array<Record<string, unknown>>;
    columns?: Array<{
      key?: React.Key;
      dataIndex?: string;
      render?: (value: unknown, record: Record<string, unknown>, index: number) => React.ReactNode;
    }>;
  }) => (
    <div data-testid="asset-table">
      {dataSource.map((row, index) => (
        <div key={String(row.inst_uuid)}>
          {columns.map((column) => (
            <span key={String(column.key)}>
              {column.render
                ? column.render(row[column.dataIndex ?? ''], row, index)
                : String(row[column.dataIndex ?? ''] ?? '')}
            </span>
          ))}
        </div>
      ))}
    </div>
  ),
}));

vi.mock('../list/searchFilter', () => ({ default: () => null }));
vi.mock('../list/savedFilters', () => ({
  SavedFiltersMenu: () => null,
  useSavedFilterItems: () => [],
}));
vi.mock('../list/filterBar', () => ({ default: () => null }));
vi.mock('../list/advancedFilterDrawer', () => ({ default: () => null, AdvancedFilterChips: () => null }));
vi.mock('../list/relationQuickFilters', () => ({ default: () => null }));
vi.mock('../list/selectionActionBar', () => ({ default: () => null }));
vi.mock('../list/fieldModal', () => ({ default: () => null }));
vi.mock('../list/importInst', () => ({ default: () => null }));
vi.mock('../components/exportModal', () => ({ default: () => null }));
vi.mock('../detail/relationships/selectInstance', () => ({ default: () => null }));
vi.mock('@/app/cmdb/components/transfer/TransferDrawer', () => ({ default: () => null }));
vi.mock('@/app/cmdb/components/subscription/subscriptionDrawer', () => ({ default: () => null }));
vi.mock('@/app/cmdb/components/subscription/subscriptionRuleForm', () => ({ default: () => null }));

const hostAttrs = [
  { attr_id: 'inst_name', attr_name: '实例名', attr_type: 'str', is_required: true, editable: true, option: {} },
  { attr_id: 'sn', attr_name: '序列号', attr_type: 'str', is_required: false, editable: true, option: {} },
];

const switchAttrs = [
  { attr_id: 'inst_name', attr_name: '实例名', attr_type: 'str', is_required: true, editable: true, option: {} },
  {
    attr_id: 'sn',
    attr_name: '序列号',
    attr_type: 'table',
    is_required: false,
    editable: true,
    option: [
      { column_id: 'oid', column_name: 'OID', column_type: 'str', order: 1 },
      { column_id: 'serial', column_name: 'Serial', column_type: 'str', order: 2 },
      { column_id: 'entity', column_name: 'Entity', column_type: 'str', order: 3 },
    ],
  },
];

beforeEach(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: () => ({
      matches: false,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }),
  });
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });

  api.getClassificationList.mockResolvedValue([
    { classification_id: 'host_manage', classification_name: '逻辑主机', count: 1, list: [] },
    { classification_id: 'network_device', classification_name: '网络设备', count: 1, list: [] },
  ]);
  api.getModelAssociationTypes.mockResolvedValue([]);
  api.getModelAssociations.mockResolvedValue([]);
  api.getModelInstanceCount.mockResolvedValue({ host: 1, switch: 1 });
  api.getModelAttrGroupsFullInfo.mockResolvedValue({ groups: [] });
  api.getInstanceProxys.mockResolvedValue([]);
  api.getCollectTaskNames.mockResolvedValue([]);
  api.getModelAttrList.mockImplementation(async (modelId: string) => (
    modelId === 'switch' ? switchAttrs : hostAttrs
  ));
  api.getInstanceShowFieldDetail.mockImplementation(async (modelId: string) => (
    modelId === 'host' ? { show_fields: ['inst_name', 'sn'] } : { show_fields: ['inst_name', 'sn'] }
  ));
  api.searchInstances.mockImplementation(async ({ model_id: modelId }: { model_id: string }) => {
    if (modelId === 'switch') {
      return {
        count: 1,
        insts: [{
          inst_uuid: 'switch-1',
          inst_name: '10.10.69.245-switch',
          sn: [{ oid: '1.3.6', serial: 'SW-245', entity: 'chassis' }],
        }],
      };
    }
    return {
      count: 1,
      insts: [{ inst_uuid: 'host-1', inst_name: 'host-a', sn: 'HOST-SN' }],
    };
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('asset list model switch', () => {
  it('从主机切到交换机后仍能渲染表格序列号，页面不崩溃', async () => {
    render(
      <OrgScopeContent scopeKey="9:0">
        <AliveScope>
          <AssetData />
        </AliveScope>
      </OrgScopeContent>,
    );

    expect(await screen.findByText('host-a')).toBeTruthy();
    expect(screen.getByText('HOST-SN')).toBeTruthy();

    fireEvent.click(document.querySelector('[data-asset-model-id="switch"]') as HTMLElement);

    await waitFor(() => {
      expect(screen.getByText('10.10.69.245-switch')).toBeTruthy();
    });
    expect(screen.queryByText('HOST-SN')).toBeNull();
  });
});
