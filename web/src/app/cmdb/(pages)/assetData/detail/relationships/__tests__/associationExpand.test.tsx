import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ModelItem } from '@/app/cmdb/types/assetManage';

const associationStore = vi.hoisted(() => ({
  instances: [] as Array<Record<string, unknown>>,
  loadingIds: [] as string[],
  hold: Promise.resolve() as Promise<void>,
  listeners: new Set<() => void>(),
  load: async (_modelAsstId: string) => undefined as void,
  replace(next: Array<Record<string, unknown>>) {
    associationStore.instances = next;
    associationStore.listeners.forEach((listener) => listener());
  },
  notify() {
    associationStore.listeners.forEach((listener) => listener());
  },
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('model_id=host&inst_uuid=host-1'),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (id: string) => id }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useModelApi: () => ({
    getModelAttrListBatch: vi.fn(async () => ({})),
    getModelAttrList: vi.fn(async () => []),
  }),
  useInstanceApi: () => ({
    deleteInstanceAssociation: vi.fn(),
  }),
}));

vi.mock('@/app/cmdb/utils/common', () => ({
  getAssetColumns: () => [
    { title: '名称', dataIndex: 'inst_name', key: 'inst_name' },
  ],
}));

vi.mock('@/components/custom-table', () => ({
  default: ({
    dataSource,
    loading,
  }: {
    dataSource?: Array<{ inst_name?: string; inst_uuid?: string }>;
    loading?: boolean;
  }) => (
    <div>
      {loading ? <div role="status" aria-label="loading" /> : null}
      {(dataSource || []).map((row) => (
        <span key={row.inst_uuid || row.inst_name}>{row.inst_name}</span>
      ))}
    </div>
  ),
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../selectInstance', () => ({
  default: React.forwardRef(() => null),
}));

vi.mock('@/app/cmdb/context/relationships', async () => {
  const ReactModule = await import('react');
  return {
    useRelationships: () => {
      const [, setTick] = ReactModule.useState(0);
      ReactModule.useEffect(() => {
        const listener = () => setTick((value) => value + 1);
        associationStore.listeners.add(listener);
        return () => {
          associationStore.listeners.delete(listener);
        };
      }, []);
      return {
        assoInstances: associationStore.instances,
        loading: false,
        selectedAssoId: '',
        fetchAssoInstances: async () => associationStore.instances,
        setSelectedAssoId: () => undefined,
        loadAssociationPage: (modelAsstId: string) => associationStore.load(modelAsstId),
        dropAssociationPage: () => undefined,
        loadingAssociationIds: associationStore.loadingIds,
      };
    },
  };
});

import AssoList from '../list';

const modelList: ModelItem[] = [
  { model_id: 'host', classification_id: 'infra', model_name: '主机', icn: '' },
  { model_id: 'mysql', classification_id: 'infra', model_name: 'MySQL', icn: '' },
  { model_id: 'application', classification_id: 'biz', model_name: '应用', icn: '' },
];

const summaryGroups = () => [
  {
    model_asst_id: 'host_run_mysql',
    asst_id: 'run',
    src_model_id: 'host',
    dst_model_id: 'mysql',
    inst_count: 1,
    inst_list: [{ inst_uuid: 'mysql-1', inst_name: 'ggase' }],
  },
  {
    model_asst_id: 'app_run_host',
    asst_id: 'run',
    src_model_id: 'application',
    dst_model_id: 'host',
    inst_count: 1,
    inst_list: [],
  },
];

const installMatchMedia = () => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
};

describe('关联关系分组展开', () => {
  afterEach(() => {
    cleanup();
    associationStore.listeners.clear();
    associationStore.instances = [];
    associationStore.loadingIds = [];
    associationStore.hold = Promise.resolve();
  });

  it('懒加载回填实例后，用户展开的分组保持展开', async () => {
    installMatchMedia();
    associationStore.instances = summaryGroups();
    let releaseLoad = () => undefined;
    associationStore.hold = new Promise((resolve) => {
      releaseLoad = resolve;
    });
    associationStore.load = async (modelAsstId: string) => {
      associationStore.loadingIds = [...associationStore.loadingIds, modelAsstId];
      associationStore.notify();
      await associationStore.hold;
      associationStore.loadingIds = associationStore.loadingIds.filter((id) => id !== modelAsstId);
      associationStore.replace(
        associationStore.instances.map((item) => (
          item.model_asst_id === modelAsstId
            ? {
              ...item,
              inst_list: [{ inst_uuid: 'app-1', inst_name: 'adv-app-prod' }],
            }
            : item
        )),
      );
    };

    render(
      <AssoList
        userList={[]}
        modelList={modelList}
        assoTypeList={[{ asst_id: 'run', asst_name: '运行于' }]}
      />,
    );

    const header = await screen.findByRole('button', { name: /主机\s+运行于\s+应用/ });
    expect(header.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(header);

    await waitFor(() => {
      const panel = header.closest('.ant-collapse-item');
      expect(panel?.className).toContain('ant-collapse-item-active');
      expect(panel?.querySelector('[role="status"]')).toBeTruthy();
    });
    expect(screen.queryByText('adv-app-prod')).toBeNull();
    releaseLoad();

    await screen.findByText('adv-app-prod');
    await waitFor(() => {
      expect(header.closest('.ant-collapse-item')?.className).toContain('ant-collapse-item-active');
    });
  });
});
