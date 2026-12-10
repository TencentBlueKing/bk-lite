import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const associationApi = vi.hoisted(() => ({
  list: vi.fn(),
  types: vi.fn(async () => []),
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('model_id=host&inst_uuid=host-1'),
}));

vi.mock('@/app/cmdb/api', () => ({
  useModelApi: () => ({ getModelAssociationTypes: associationApi.types }),
  useInstanceApi: () => ({ getAssociationInstanceList: associationApi.list }),
}));

import { RelationshipsProvider, useRelationships } from '../relationships';

function Probe() {
  const { loadingAssociationIds, loadAssociationPage, assoInstances } = useRelationships();
  const app = assoInstances.find((item) => item.model_asst_id === 'app_run_host');
  return (
    <>
      <div data-testid="groups">{assoInstances.length}</div>
      <div data-testid="loading">{loadingAssociationIds.join(',')}</div>
      <div data-testid="rows">{Array.isArray(app?.inst_list) ? app.inst_list.length : 0}</div>
      <button type="button" onClick={() => { loadAssociationPage('app_run_host'); }}>
        load
      </button>
    </>
  );
}

describe('关联实例分页请求', () => {
  afterEach(() => {
    cleanup();
    associationApi.list.mockReset();
  });

  it('请求未返回时标记该分组为加载中，返回后卸掉', async () => {
    let releasePage: (value: unknown) => void = () => undefined;
    const pendingPage = new Promise((resolve) => {
      releasePage = resolve;
    });
    associationApi.list.mockImplementation(async (_modelId: string, _instUuid: string, params?: { summary?: number; model_asst_id?: string }) => {
      if (params?.summary) {
        return [
          { model_asst_id: 'host_run_mysql', inst_count: 1, inst_list: [] },
          { model_asst_id: 'app_run_host', inst_count: 1, inst_list: [] },
        ];
      }
      if (params?.model_asst_id === 'host_run_mysql') {
        return [{ model_asst_id: 'host_run_mysql', inst_count: 1, inst_list: [{ inst_uuid: 'mysql-1' }] }];
      }
      return pendingPage;
    });

    render(
      <RelationshipsProvider>
        <Probe />
      </RelationshipsProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId('groups').textContent).toBe('2');
    });
    expect(screen.getByTestId('loading').textContent).toBe('');

    fireEvent.click(screen.getByRole('button', { name: 'load' }));
    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('app_run_host');
    });
    expect(screen.getByTestId('rows').textContent).toBe('0');

    releasePage([{
      model_asst_id: 'app_run_host',
      inst_count: 1,
      inst_list: [{ inst_uuid: 'app-1' }],
    }]);

    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('');
      expect(screen.getByTestId('rows').textContent).toBe('1');
    });
  });
});
