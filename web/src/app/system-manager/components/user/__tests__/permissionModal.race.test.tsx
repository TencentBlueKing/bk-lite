import React from 'react';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import PermissionModal from '../permissionModal';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [{ name: 'cmdb', display_name: 'CMDB' }],
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getGroupDataRule: vi.fn(),
    getAppModules: vi.fn().mockResolvedValue([]),
  }),
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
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
});

describe('PermissionModal request order', () => {
  afterEach(() => {
    cleanup();
    document.querySelectorAll('.ant-modal-root').forEach((node) => node.remove());
    vi.clearAllMocks();
  });

  it('keeps the later organization rules when an earlier request returns last', async () => {
    let resolveFirst: (value: unknown) => void = () => undefined;
    const fetchGroupDataRule = vi.fn().mockImplementation(({ params }: { params: { group_id: string } }) => {
      if (params.group_id === 'org-a') {
        return new Promise((resolve) => {
          resolveFirst = resolve;
        });
      }
      return Promise.resolve([
        { id: 2, name: '组织B规则', app: 'cmdb', rules: {} },
      ]);
    });

    const { findByRole, findByText, queryByText, rerender } = render(
      <PermissionModal
        visible
        rules={{}}
        node={{ key: 'org-a', title: '组织A' }}
        clientModules={['cmdb']}
        fetchGroupDataRule={fetchGroupDataRule}
        onOk={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    rerender(
      <PermissionModal
        visible
        rules={{}}
        node={{ key: 'org-b', title: '组织B' }}
        clientModules={['cmdb']}
        fetchGroupDataRule={fetchGroupDataRule}
        onOk={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(document.querySelector('.ant-select-disabled')).toBeNull();
    });
    fireEvent.mouseDown(await findByRole('combobox'));
    expect(await findByText('组织B规则')).toBeTruthy();
    resolveFirst([{ id: 1, name: '组织A规则', app: 'cmdb', rules: {} }]);
    await new Promise((resolve) => {
      setTimeout(resolve, 30);
    });
    await waitFor(() => {
      expect(document.querySelector('.ant-select-disabled')).toBeNull();
    });
    fireEvent.mouseDown(await findByRole('combobox'));
    expect(queryByText('组织A规则')).toBeNull();
    expect(await findByText('组织B规则')).toBeTruthy();
  });

  it('loads the next page of rules and keeps the assigned rule visible', async () => {
    const fetchGroupDataRule = vi.fn().mockImplementation(({ params }: { params: { page?: number; ids?: string } }) => {
      if (params.ids === '201') {
        return Promise.resolve({
          count: 1,
          items: [{ id: 201, name: '第201条规则', app: 'cmdb', rules: { host: [{ id: '1', permission: ['View'] }] } }],
        });
      }
      if (params.page === 2) {
        return Promise.resolve({
          count: 21,
          items: [{ id: 21, name: '第二页规则', app: 'cmdb', rules: {} }],
        });
      }
      return Promise.resolve({
        count: 21,
        items: [{ id: 1, name: '第一页规则', app: 'cmdb', rules: {} }],
      });
    });
    const user = userEvent.setup();
    const { findByRole, findByText, findAllByText } = render(
      <PermissionModal
        visible
        rules={{ cmdb: 201 }}
        node={{ key: 'org-a', title: '组织A' }}
        clientModules={['cmdb']}
        fetchGroupDataRule={fetchGroupDataRule}
        onOk={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    await user.click(await findByRole('combobox'));
    expect((await findAllByText('第201条规则')).length).toBeGreaterThan(0);
    expect(await findByText('第一页规则')).toBeTruthy();
    expect(document.querySelector('.ant-select-selection-item')?.textContent).toBe('第201条规则');
    expect(document.querySelector('.ant-select-dropdown .ant-select-item-option-selected .ant-select-item-option-content')?.textContent).toBe('第201条规则');
    await user.click(await findByText('system.permission.nextRulePage'));
    expect(await findByText('第二页规则')).toBeTruthy();
    expect((await findAllByText('第201条规则')).length).toBeGreaterThan(0);
  });
});
