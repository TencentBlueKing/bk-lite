import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { AliveScope } from 'react-activation';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { OrgScopeContent } from '@/app/(core)/OrgScopeContent';
import useAssetDataStore from '@/app/cmdb/store/useAssetDataStore';
import AssetData from '../page';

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
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useModelApi: () => ({
    getModelAssociationTypes: vi.fn(),
    getModelAssociations: vi.fn(),
    getModelAttrList: vi.fn(),
    getModelAttrGroupsFullInfo: vi.fn(),
  }),
  useClassificationApi: () => ({ getClassificationList: vi.fn() }),
  useInstanceApi: () => ({
    getInstanceProxys: vi.fn(),
    searchInstances: vi.fn(),
    getModelInstanceCount: vi.fn(),
    getInstanceShowFieldDetail: vi.fn(),
    setInstanceShowFieldSettings: vi.fn(),
    deleteInstance: vi.fn(),
    batchDeleteInstances: vi.fn(),
  }),
  useCollectApi: () => ({ getCollectTaskNames: vi.fn() }),
}));

vi.mock('@/app/module-link/api', () => ({
  useModuleLinkApi: () => ({ createCmdbMonitorTask: vi.fn() }),
}));

vi.mock('@/app/cmdb/context/common', () => ({
  useCommon: () => ({ modelList: [], userList: [] }),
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

vi.mock('@/components/permission', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('@/components/group-tree-select', () => ({
  default: ({
    value,
    onChange,
  }: {
    value?: number[];
    onChange?: (next: number[]) => void;
  }) => (
    <div>
      <span data-testid="organization">{JSON.stringify(value ?? [])}</span>
      <button type="button" onClick={() => onChange?.([7])}>pick-org</button>
    </div>
  ),
}));

vi.mock('@/components/custom-table', () => ({ default: () => null }));
vi.mock('../list/searchFilter', () => ({ default: () => null, SavedFiltersMenu: () => null }));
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

const keptStore = {
  query_list: [{ field: 'inst_name', type: 'str*', value: 'kept-name' }],
  advanced_filter: {
    logic: 'AND' as const,
    conditions: [{ path: [] as string[], field: 'inst_name', type: 'str=', value: 'kept' }],
  },
  searchAttr: 'ip_addr',
  case_sensitive: true,
  cloud_list: [{ proxy_id: 'proxy-kept', proxy_name: 'kept-region' }],
  collectTaskMap: { '9': 'kept-task' },
  collectTaskRouteMap: { '9': { plugin: 'kept-plugin', category: 'kept-category' } },
  collectTaskOptions: [{ id: '9', name: 'kept-task' }],
  user_configs: { cmdb_saved_filters: { host: [{ id: 'saved', name: 'saved', filters: [] }] } },
  needRefresh: true,
};

function Frame({ scopeKey }: { scopeKey: string }) {
  return (
    <OrgScopeContent scopeKey={scopeKey}>
      <AliveScope>
        <AssetData />
      </AliveScope>
    </OrgScopeContent>
  );
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
  useAssetDataStore.setState(keptStore);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useAssetDataStore.setState({
    query_list: [],
    advanced_filter: null,
    searchAttr: 'inst_name',
    case_sensitive: false,
    cloud_list: [],
    collectTaskMap: {},
    collectTaskRouteMap: {},
    collectTaskOptions: [],
    user_configs: {},
    needRefresh: false,
  });
});

describe('asset list org scope', () => {
  it('clears the page organization filter on remount and keeps unrelated store fields', () => {
    const view = render(<Frame scopeKey="9:0" />);

    expect(screen.getByTestId('organization').textContent).toBe('[]');
    fireEvent.click(screen.getByRole('button', { name: 'pick-org', hidden: true }));
    expect(screen.getByTestId('organization').textContent).toBe('[7]');

    view.rerender(<Frame scopeKey="10:1" />);

    expect(screen.getByTestId('organization').textContent).toBe('[]');
    expect(useAssetDataStore.getState().query_list).toEqual(keptStore.query_list);
    expect(useAssetDataStore.getState().advanced_filter).toEqual(keptStore.advanced_filter);
    expect(useAssetDataStore.getState().searchAttr).toBe('ip_addr');
    expect(useAssetDataStore.getState().case_sensitive).toBe(true);
    expect(useAssetDataStore.getState().cloud_list).toEqual(keptStore.cloud_list);
    expect(useAssetDataStore.getState().collectTaskMap).toEqual(keptStore.collectTaskMap);
    expect(useAssetDataStore.getState().collectTaskRouteMap).toEqual(keptStore.collectTaskRouteMap);
    expect(useAssetDataStore.getState().collectTaskOptions).toEqual(keptStore.collectTaskOptions);
    expect(useAssetDataStore.getState().user_configs).toEqual(keptStore.user_configs);
    expect(useAssetDataStore.getState().needRefresh).toBe(true);
  });
});
