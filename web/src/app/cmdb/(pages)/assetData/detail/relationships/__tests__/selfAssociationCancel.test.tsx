import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ModelItem } from '@/app/cmdb/types/assetManage';

const deleteInstanceAssociation = vi.fn(async () => undefined);

const searchState = vi.hoisted(() => ({
  query: 'model_id=application&inst_uuid=app-A',
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(searchState.query),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (id: string) => id }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useModelApi: () => ({
    getModelAttrListBatch: vi.fn(async () => ({ application: [] })),
    getModelAttrList: vi.fn(async () => []),
  }),
  useInstanceApi: () => ({
    deleteInstanceAssociation,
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
    columns,
  }: {
    dataSource?: Array<{ inst_name?: string; inst_uuid?: string }>;
    columns?: Array<{ dataIndex?: string; render?: (value: unknown, record: unknown) => React.ReactNode }>;
  }) => (
    <div>
      {(dataSource || []).map((row) => (
        <div key={row.inst_uuid || row.inst_name}>
          <span>{row.inst_name}</span>
          {columns?.find((column) => column.dataIndex === 'action')?.render?.(null, row)}
        </div>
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

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    Modal: {
      ...actual.Modal,
      confirm: ({ onOk }: { onOk?: () => unknown }) => {
        void onOk?.();
      },
    },
  };
});

const associationStore = vi.hoisted(() => ({
  instances: [] as Array<Record<string, unknown>>,
}));

vi.mock('@/app/cmdb/context/relationships', () => ({
  useRelationships: () => ({
    assoInstances: associationStore.instances,
    loading: false,
    selectedAssoId: '',
    fetchAssoInstances: async () => associationStore.instances,
    setSelectedAssoId: () => undefined,
    loadAssociationPage: async () => undefined,
    dropAssociationPage: () => undefined,
    loadingAssociationIds: [],
  }),
}));

import AssoList from '../list';

const modelList: ModelItem[] = [
  { model_id: 'application', classification_id: 'biz', model_name: '应用', icn: '' },
];

describe('自关联取消关联', () => {
  afterEach(() => {
    cleanup();
    deleteInstanceAssociation.mockClear();
    associationStore.instances = [];
    searchState.query = 'model_id=application&inst_uuid=app-A';
  });

  it('取消自关联时使用边的真实源/目标 UUID', async () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: () => ({
        matches: false,
        media: '',
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
    associationStore.instances = [
      {
        model_asst_id: 'application_relate_application',
        asst_id: 'relate',
        src_model_id: 'application',
        dst_model_id: 'application',
        inst_count: 1,
        inst_list: [
          {
            inst_uuid: 'app-B',
            inst_name: 'app-B',
            src_inst_uuid: 'app-A',
            dst_inst_uuid: 'app-B',
          },
        ],
      },
    ];

    render(
      <AssoList
        userList={[]}
        modelList={modelList}
        assoTypeList={[{ asst_id: 'relate', asst_name: '关联' }]}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Model.disassociation' }));

    await waitFor(() => {
      expect(deleteInstanceAssociation).toHaveBeenCalledWith(
        'app-A',
        'app-B',
        'application_relate_application',
      );
    });
  });

  it('从对端查看时取消自关联仍删除真实边', async () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: () => ({
        matches: false,
        media: '',
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
    searchState.query = 'model_id=application&inst_uuid=app-B';
    associationStore.instances = [
      {
        model_asst_id: 'application_relate_application',
        asst_id: 'relate',
        src_model_id: 'application',
        dst_model_id: 'application',
        inst_count: 1,
        inst_list: [
          {
            inst_uuid: 'app-A',
            inst_name: 'app-A',
            src_inst_uuid: 'app-A',
            dst_inst_uuid: 'app-B',
          },
        ],
      },
    ];

    render(
      <AssoList
        userList={[]}
        modelList={modelList}
        assoTypeList={[{ asst_id: 'relate', asst_name: '关联' }]}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Model.disassociation' }));

    await waitFor(() => {
      expect(deleteInstanceAssociation).toHaveBeenCalledWith(
        'app-A',
        'app-B',
        'application_relate_application',
      );
    });
  });

  it('普通跨模型关联取消时保持源到目标方向', async () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: () => ({
        matches: false,
        media: '',
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
    searchState.query = 'model_id=application&inst_uuid=app-1';
    associationStore.instances = [
      {
        model_asst_id: 'host_run_application',
        asst_id: 'run',
        src_model_id: 'host',
        dst_model_id: 'application',
        inst_count: 1,
        inst_list: [
          {
            inst_uuid: 'host-1',
            inst_name: 'host-1',
            src_inst_uuid: 'host-1',
            dst_inst_uuid: 'app-1',
          },
        ],
      },
    ];

    render(
      <AssoList
        userList={[]}
        modelList={[
          { model_id: 'application', classification_id: 'biz', model_name: '应用', icn: '' },
          { model_id: 'host', classification_id: 'infra', model_name: '主机', icn: '' },
        ]}
        assoTypeList={[{ asst_id: 'run', asst_name: '运行' }]}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Model.disassociation' }));

    await waitFor(() => {
      expect(deleteInstanceAssociation).toHaveBeenCalledWith(
        'host-1',
        'app-1',
        'host_run_application',
      );
    });
  });
});
