import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import { ObjectItem } from '@/app/monitor/types';
import ViewPage from '../page';
import ViewHive from '../viewHive';
import ViewList from '../viewList';
import {
  INTEGRATION_ACCESS_PERMISSION,
  INTEGRATION_LIST_PATH,
  buildIntegrationListHref,
  hasActiveInstanceQuery,
} from '../integrationOnboard';

const nav = vi.hoisted(() => ({ push: vi.fn() }));
const access = vi.hoisted(() => ({ setting: true }));
const api = vi.hoisted(() => ({
  getMonitorObject: vi.fn(),
  getMonitorMetrics: vi.fn(),
  getInstanceList: vi.fn(),
  getEffectivePlugins: vi.fn(),
  getPolicyGroups: vi.fn(),
  joinPolicyGroup: vi.fn(),
  leavePolicyGroup: vi.fn(),
  getInstanceSearch: vi.fn(),
  getInstanceDisplayMetrics: vi.fn(),
  getInstanceQueryParams: vi.fn(),
  getViewColumnPreference: vi.fn(),
  saveViewColumnPreference: vi.fn(),
}));

function readMessage(catalog: unknown, key: string): string {
  const value = key.split('.').reduce<unknown>((current, segment) => {
    if (!current || typeof current !== 'object') return undefined;
    return (current as Record<string, unknown>)[segment];
  }, catalog);
  return typeof value === 'string' ? value : '';
}

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => readMessage(zh, key) || key,
  }),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: (permissionPath?: string) => ({
    hasPermission: (required: string[]) =>
      access.setting &&
      permissionPath === INTEGRATION_LIST_PATH &&
      required.includes(INTEGRATION_ACCESS_PERMISSION),
  }),
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => nav,
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/monitor/view',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ isLoading: false }),
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    getMonitorObject: api.getMonitorObject,
    getMonitorMetrics: api.getMonitorMetrics,
    getInstanceList: api.getInstanceList,
    getEffectivePlugins: api.getEffectivePlugins,
  }),
}));

vi.mock('@/app/monitor/api/integration', () => ({
  default: () => ({
    getPolicyGroups: api.getPolicyGroups,
    joinPolicyGroup: api.joinPolicyGroup,
    leavePolicyGroup: api.leavePolicyGroup,
  }),
}));

vi.mock('@/app/monitor/api/view', () => ({
  default: () => ({
    getInstanceSearch: api.getInstanceSearch,
    getInstanceDisplayMetrics: api.getInstanceDisplayMetrics,
    getInstanceQueryParams: api.getInstanceQueryParams,
    getViewColumnPreference: api.getViewColumnPreference,
    saveViewColumnPreference: api.saveViewColumnPreference,
  }),
}));

vi.mock('@/components/permission', () => ({
  default: (props: { children?: unknown }) => props.children ?? null,
}));

vi.mock('@/components/catalog-scope-segmented', () => ({
  default: () => null,
}));

vi.mock('@/components/time-selector', () => ({
  default: () => null,
}));

vi.mock('@/components/custom-table', () => ({
  default: (props: {
    locale?: { emptyText?: unknown };
    dataSource?: Array<{ instance_name?: string }>;
  }) => {
    const rows = props.dataSource || [];
    if (rows.length) {
      return rows.map((row) => row.instance_name || '');
    }
    return props.locale?.emptyText ?? null;
  },
}));

vi.mock('@/app/monitor/components/charts/hexgrid', () => ({
  default: () => null,
}));

vi.mock('@/app/monitor/components/treeSelector', () => ({
  default: () => null,
}));

vi.mock('../viewModal', () => ({
  default: () => null,
}));

vi.mock('../../integration/asset/editInstance', () => ({
  default: () => null,
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value,
  }),
}));

vi.mock('@/app/monitor/hooks/useUnitTransform', () => ({
  useUnitTransform: () => ({ getEnumValueUnit: () => '' }),
}));

const EMPTY_OBJECT_GUIDE = '请先到集成中接入采集。';
const EMPTY_INSTANCE_GUIDE = '暂无监控实例。接入采集后，实例会出现在这里。';
const GO_TO_INTEGRATION = '去接入';

const hostObject = {
  id: 42,
  name: 'Host',
  type: 'OS',
  level: 'base',
  description: '',
  display_name: '主机',
} as ObjectItem;

const podObject = {
  id: 7,
  name: 'Pod',
  type: 'K8S',
  level: 'base',
  description: '',
  display_name: 'Pod',
  display_fields: [],
} as ObjectItem;

function installBrowserStubs() {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal('ResizeObserver', ResizeObserverStub);
}

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  access.setting = true;
  nav.push.mockReset();
  api.getMonitorObject.mockReset();
  api.getMonitorObject.mockResolvedValue([]);
  api.getMonitorMetrics.mockReset();
  api.getMonitorMetrics.mockResolvedValue({ items: [] });
  api.getInstanceList.mockReset();
  api.getInstanceList.mockResolvedValue({ results: [], count: 0 });
  api.getEffectivePlugins.mockReset();
  api.getEffectivePlugins.mockResolvedValue([]);
  api.getPolicyGroups.mockReset();
  api.getPolicyGroups.mockResolvedValue([]);
  api.joinPolicyGroup.mockReset();
  api.leavePolicyGroup.mockReset();
  api.getInstanceSearch.mockReset();
  api.getInstanceSearch.mockResolvedValue({ results: [], count: 0 });
  api.getInstanceDisplayMetrics.mockReset();
  api.getInstanceDisplayMetrics.mockResolvedValue({ results: [] });
  api.getInstanceQueryParams.mockReset();
  api.getInstanceQueryParams.mockResolvedValue({});
  api.getViewColumnPreference.mockReset();
  api.getViewColumnPreference.mockResolvedValue(null);
  api.saveViewColumnPreference.mockReset();
  api.saveViewColumnPreference.mockResolvedValue(undefined);
  installBrowserStubs();
});

describe('integration onboard copy', () => {
  it('中英文都有空对象、空实例和去接入文案', () => {
    const keys = [
      'monitor.views.noMonitorObject',
      'monitor.views.emptyObjectGuide',
      'monitor.views.emptyInstanceGuide',
      'monitor.views.goToIntegration',
    ];
    keys.forEach((key) => {
      const chinese = readMessage(zh, key);
      const english = readMessage(en, key);
      expect(chinese).not.toBe('');
      expect(english).not.toBe('');
      expect(english).not.toBe(chinese);
    });
    expect(readMessage(zh, 'monitor.views.noMonitorObject')).toBe('暂无监控对象');
    expect(readMessage(zh, 'monitor.views.emptyObjectGuide')).toBe(EMPTY_OBJECT_GUIDE);
    expect(readMessage(zh, 'monitor.views.emptyInstanceGuide')).toBe(EMPTY_INSTANCE_GUIDE);
    expect(readMessage(zh, 'monitor.views.goToIntegration')).toBe(GO_TO_INTEGRATION);
    expect(readMessage(en, 'monitor.views.goToIntegration')).toBe('Go to onboarding');
  });
});

describe('buildIntegrationListHref', () => {
  it('没有对象时进集成列表，有对象时带上 objId', () => {
    expect(buildIntegrationListHref()).toBe('/monitor/integration/list');
    expect(buildIntegrationListHref(42)).toBe('/monitor/integration/list?objId=42');
    expect(buildIntegrationListHref(42)).not.toContain('/monitor/integration/object');
  });
});

describe('hasActiveInstanceQuery', () => {
  it('搜索、未分组、集群、节点和列过滤都算已有筛选', () => {
    expect(hasActiveInstanceQuery({})).toBe(false);
    expect(hasActiveInstanceQuery({ searchText: '  ' })).toBe(false);
    expect(hasActiveInstanceQuery({ searchText: 'db' })).toBe(true);
    expect(hasActiveInstanceQuery({ unassignedOnly: true })).toBe(true);
    expect(hasActiveInstanceQuery({ colony: ['10'] })).toBe(true);
    expect(hasActiveInstanceQuery({ node: 'node-a' })).toBe(true);
    expect(hasActiveInstanceQuery({ columnFilters: { 'asset.ip': ['10.0.0.1'] } })).toBe(true);
    expect(hasActiveInstanceQuery({ columnFilters: { 'asset.ip': [] } })).toBe(false);
  });
});

describe('监控视图去接入', () => {
  it('没有监控对象时保留原句，并给出接入引导', async () => {
    const user = userEvent.setup();
    render(<ViewPage />);

    expect(await screen.findByText('暂无监控对象')).toBeTruthy();
    expect(screen.getByText(EMPTY_OBJECT_GUIDE)).toBeTruthy();
    const button = screen.getByRole('button', { name: GO_TO_INTEGRATION });
    expect(button.className).toContain('ant-btn-primary');

    await user.click(button);
    expect(nav.push).toHaveBeenCalledWith('/monitor/integration/list');
    expect(String(nav.push.mock.calls[0][0])).not.toContain('objId');
    expect(String(nav.push.mock.calls[0][0])).not.toContain('/monitor/integration/object');
  });

  it('没有 Setting 权限时不显示空对象的去接入', async () => {
    access.setting = false;
    render(<ViewPage />);

    expect(await screen.findByText('暂无监控对象')).toBeTruthy();
    expect(screen.getByText(EMPTY_OBJECT_GUIDE)).toBeTruthy();
    expect(screen.queryByRole('button', { name: GO_TO_INTEGRATION })).toBeNull();
  });

  it('实例列表为空且没有搜索或过滤时，在空表里引导接入当前对象', async () => {
    const user = userEvent.setup();
    render(<ViewList objects={[hostObject]} objectId={42} />);

    expect(await screen.findByText(EMPTY_INSTANCE_GUIDE)).toBeTruthy();
    const button = screen.getByRole('button', { name: GO_TO_INTEGRATION });
    expect(button.className).toContain('ant-btn-primary');

    await user.click(button);
    expect(nav.push).toHaveBeenCalledWith('/monitor/integration/list?objId=42');
    expect(String(nav.push.mock.calls[0][0])).not.toContain('/monitor/integration/object');
  });

  it('有搜索时不显示空实例引导', async () => {
    const user = userEvent.setup();
    render(<ViewList objects={[hostObject]} objectId={42} />);

    expect(await screen.findByText(EMPTY_INSTANCE_GUIDE)).toBeTruthy();
    await user.type(screen.getByPlaceholderText('搜索名称、IP'), 'db');
    expect(screen.getByText(EMPTY_INSTANCE_GUIDE)).toBeTruthy();
    await user.keyboard('{Enter}');

    expect(screen.queryByText(EMPTY_INSTANCE_GUIDE)).toBeNull();
  });

  it('实例列表加载失败时不显示暂无数据和去接入引导', async () => {
    api.getInstanceList.mockRejectedValue(new Error('network'));
    render(<ViewList objects={[hostObject]} objectId={42} />);

    expect(await screen.findByText('common.loadListFailed')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();
    expect(screen.queryByText(EMPTY_INSTANCE_GUIDE)).toBeNull();
    expect(screen.queryByRole('button', { name: GO_TO_INTEGRATION })).toBeNull();
  });

  it('已有实例时列表展示次要去接入按钮，不显示空态文案', async () => {
    const user = userEvent.setup();
    api.getInstanceList.mockResolvedValue({
      results: [{ instance_id: 'i-1', instance_name: 'web-1' }],
      count: 1,
    });
    render(<ViewList objects={[hostObject]} objectId={42} />);

    expect(await screen.findByText('web-1')).toBeTruthy();
    expect(screen.queryByText(EMPTY_INSTANCE_GUIDE)).toBeNull();
    expect(screen.queryByText(EMPTY_OBJECT_GUIDE)).toBeNull();
    const link = screen.getByRole('link', { name: GO_TO_INTEGRATION });
    expect(link.className).not.toContain('ant-btn');
    const batch = screen.getByRole('button', { name: '批量操作' });
    expect(link.compareDocumentPosition(batch) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText('已选 3 台')).toBeNull();

    await user.click(link);
    expect(nav.push).toHaveBeenCalledWith('/monitor/integration/list?objId=42');
  });

  it('没有 Setting 权限时实例列表不显示去接入', async () => {
    access.setting = false;
    render(<ViewList objects={[hostObject]} objectId={42} />);

    expect(await screen.findByText(EMPTY_INSTANCE_GUIDE)).toBeTruthy();
    expect(screen.queryByRole('button', { name: GO_TO_INTEGRATION })).toBeNull();
    expect(screen.queryByRole('link', { name: GO_TO_INTEGRATION })).toBeNull();
  });

  it('蜂巢已有实例时展示次要去接入按钮，并带上当前对象', async () => {
    const user = userEvent.setup();
    api.getInstanceSearch.mockResolvedValue({
      results: [{ instance_id: 'pod-1', instance_name: 'nginx' }],
      count: 1,
    });
    const { container } = render(<ViewHive objects={[podObject]} objectId={7} />);

    await waitFor(() => {
      expect(container.querySelector('[data-ai-hive-total="1"]')).toBeTruthy();
    });
    expect(screen.queryByText(EMPTY_INSTANCE_GUIDE)).toBeNull();
    const link = screen.getByRole('link', { name: GO_TO_INTEGRATION });
    expect(link.className).not.toContain('ant-btn');

    await user.click(link);
    expect(nav.push).toHaveBeenCalledWith('/monitor/integration/list?objId=7');
    expect(String(nav.push.mock.calls[0][0])).not.toContain('/monitor/integration/object');
  });

  it('没有 Setting 权限时蜂巢不显示去接入', async () => {
    access.setting = false;
    api.getInstanceSearch.mockResolvedValue({
      results: [{ instance_id: 'pod-1', instance_name: 'nginx' }],
      count: 1,
    });
    const { container } = render(<ViewHive objects={[podObject]} objectId={7} />);

    await waitFor(() => {
      expect(container.querySelector('[data-ai-hive-total="1"]')).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: GO_TO_INTEGRATION })).toBeNull();
    expect(screen.queryByRole('link', { name: GO_TO_INTEGRATION })).toBeNull();
  });
});
