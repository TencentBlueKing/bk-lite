import React, { act } from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TableRowSelection } from 'antd/es/table/interface';

import OperationLogs from '../operationLogs';
import UserLoginLogs from '../loginLogs';
import OpenApiCallLogs from '../openapiCallLogs';
import ErrorLogsPage from '@/app/system-manager/(pages)/settings/error-logs/page';

const { getOperationLogs, exportOperationLogs, getUserLoginLogs, exportUserLoginLogs, getOpenApiCallLogs, exportOpenApiCallLogs, getErrorLogs, exportErrorLogs, userInfo } = vi.hoisted(() => ({
  getOperationLogs: vi.fn().mockResolvedValue({ items: [], count: 0 }),
  exportOperationLogs: vi.fn().mockResolvedValue(new Blob(['operation'])),
  getUserLoginLogs: vi.fn().mockResolvedValue({ items: [], count: 0 }),
  exportUserLoginLogs: vi.fn().mockResolvedValue(new Blob(['login'])),
  getOpenApiCallLogs: vi.fn().mockResolvedValue({ items: [], count: 0 }),
  exportOpenApiCallLogs: vi.fn().mockResolvedValue(new Blob(['openapi'])),
  getErrorLogs: vi.fn().mockResolvedValue({ items: [], count: 0 }),
  exportErrorLogs: vi.fn().mockResolvedValue(new Blob(['error'])),
  userInfo: { selectedGroup: { id: '1', name: 'Default' } as { id: string; name: string } | null },
}));

let operationSelection: TableRowSelection<unknown> | undefined;
let loginSelection: TableRowSelection<unknown> | undefined;
let openApiSelection: TableRowSelection<unknown> | undefined;
let errorSelection: TableRowSelection<unknown> | undefined;

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: userInfo.selectedGroup }),
}));

vi.mock('@/app/system-manager/api/security', () => ({
  useSecurityApi: () => ({
    getOperationLogs,
    exportOperationLogs,
    getUserLoginLogs,
    exportUserLoginLogs,
    getOpenApiCallLogs,
    exportOpenApiCallLogs,
    getErrorLogs,
    exportErrorLogs,
  }),
}));

vi.mock('@/components/time-selector', () => ({
  default: React.forwardRef(function TimeSelectorMock(_props, ref) {
    React.useImperativeHandle(ref, () => ({
      getValue: () => {
        const end = Date.now();
        return [end - 7 * 24 * 60 * 60 * 1000, end];
      },
    }));
    return <div>time-selector</div>;
  }),
}));

vi.mock('@/components/custom-table', () => ({
  default: (props: { rowSelection?: TableRowSelection<unknown>; columns?: Array<{ key?: string }> }) => {
    if (props.columns?.some((column) => column.key === 'outcome')) {
      operationSelection = props.rowSelection;
    } else if (props.columns?.some((column) => column.key === 'error_info')) {
      errorSelection = props.rowSelection;
    } else if (props.columns?.some((column) => column.key === 'result')) {
      openApiSelection = props.rowSelection;
    } else {
      loginSelection = props.rowSelection;
    }
    return <div>audit-table</div>;
  },
}));

vi.mock('react-diff-viewer-continued', () => ({
  default: () => null,
}));

beforeEach(() => {
  userInfo.selectedGroup = { id: '1', name: 'Default' };
  getOperationLogs.mockResolvedValue({ items: [], count: 0 });
  exportOperationLogs.mockResolvedValue(new Blob(['operation']));
  getUserLoginLogs.mockResolvedValue({ items: [], count: 0 });
  exportUserLoginLogs.mockResolvedValue(new Blob(['login']));
  getOpenApiCallLogs.mockResolvedValue({ items: [], count: 0 });
  exportOpenApiCallLogs.mockResolvedValue(new Blob(['openapi']));
  getErrorLogs.mockResolvedValue({ items: [], count: 0 });
  exportErrorLogs.mockResolvedValue(new Blob(['error']));
  window.URL.createObjectURL = vi.fn(() => 'blob:audit-log');
  window.URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  cleanup();
  operationSelection = undefined;
  loginSelection = undefined;
  openApiSelection = undefined;
  errorSelection = undefined;
  getOperationLogs.mockReset();
  exportOperationLogs.mockReset();
  getUserLoginLogs.mockReset();
  exportUserLoginLogs.mockReset();
  getOpenApiCallLogs.mockReset();
  exportOpenApiCallLogs.mockReset();
  getErrorLogs.mockReset();
  exportErrorLogs.mockReset();
});

describe('OperationLogs export', () => {
  it('waits for the current organization before listing', async () => {
    userInfo.selectedGroup = null;
    const { rerender } = render(<OperationLogs />);
    expect(getOperationLogs).not.toHaveBeenCalled();

    userInfo.selectedGroup = { id: '1', name: 'Default' };
    rerender(<OperationLogs />);
    await waitFor(() => {
      expect(getOperationLogs).toHaveBeenCalled();
    });
  });

  it('exports current filters without pagination, and selected ids when rows are chosen', async () => {
    render(<OperationLogs />);
    const exportButton = await screen.findByRole('button', { name: /common\.export/ });
    expect((exportButton as HTMLButtonElement).disabled).toBe(false);

    fireEvent.change(screen.getByPlaceholderText('system.security.operatorPlaceholder'), {
      target: { value: 'alice' },
    });
    fireEvent.click(exportButton);

    await waitFor(() => {
      expect(exportOperationLogs).toHaveBeenCalled();
    });
    expect(exportOperationLogs.mock.calls[0][0].username).toBeUndefined();

    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => {
      expect(getOperationLogs.mock.calls.at(-1)?.[0].username).toBe('alice');
    });
    fireEvent.click(exportButton);

    await waitFor(() => {
      expect(exportOperationLogs).toHaveBeenLastCalledWith(expect.objectContaining({ username: 'alice' }));
    });
    const filterPayload = exportOperationLogs.mock.calls.at(-1)?.[0];
    expect(filterPayload.page).toBeUndefined();
    expect(filterPayload.page_size).toBeUndefined();
    expect(filterPayload.operation_time_start).toEqual(expect.any(String));
    expect(filterPayload.operation_time_end).toEqual(expect.any(String));

    await act(async () => {
      operationSelection?.onChange?.([11, 12], [], { type: 'all' });
    });
    fireEvent.click(exportButton);

    await waitFor(() => {
      expect(exportOperationLogs).toHaveBeenLastCalledWith({ selected_ids: [11, 12] });
    });
    expect(window.URL.createObjectURL).toHaveBeenCalled();
  });

  it('reset reloads the list without the filters that were just cleared', async () => {
    render(<OperationLogs />);
    await waitFor(() => {
      expect(getOperationLogs).toHaveBeenCalled();
    });

    fireEvent.change(screen.getByPlaceholderText('system.security.operatorPlaceholder'), {
      target: { value: 'alice' },
    });
    fireEvent.change(screen.getByPlaceholderText('system.security.targetPlaceholder'), {
      target: { value: 'host-1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));

    await waitFor(() => {
      const params = getOperationLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBe('alice');
      expect(params.target).toBe('host-1');
    });

    fireEvent.click(screen.getByRole('button', { name: /common\.reset/ }));

    await waitFor(() => {
      const params = getOperationLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBeUndefined();
      expect(params.target).toBeUndefined();
      expect(params.outcome).toBeUndefined();
      expect(params.action_type).toBeUndefined();
      expect(params.operation_time_start).toEqual(expect.any(String));
      expect(params.operation_time_end).toEqual(expect.any(String));
    });
  });
});

describe('UserLoginLogs export', () => {
  it('waits for the current organization before listing', async () => {
    userInfo.selectedGroup = null;
    const { rerender } = render(<UserLoginLogs />);
    expect(getUserLoginLogs).not.toHaveBeenCalled();

    userInfo.selectedGroup = { id: '1', name: 'Default' };
    rerender(<UserLoginLogs />);
    await waitFor(() => {
      expect(getUserLoginLogs).toHaveBeenCalled();
    });
  });

  it('queries username and source_ip directly and exports like the OpenAPI page', async () => {
    render(<UserLoginLogs />);
    const exportButton = await screen.findByRole('button', { name: /common\.export/ });
    expect((exportButton as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByText('system.security.exportCsv')).toBeNull();

    fireEvent.change(screen.getByPlaceholderText('system.security.loginAccountPlaceholder'), {
      target: { value: 'bob' },
    });
    fireEvent.change(screen.getByPlaceholderText('system.security.sourceIpPlaceholder'), {
      target: { value: '10.1.1.1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));

    await waitFor(() => {
      const params = getUserLoginLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBe('bob');
      expect(params.source_ip).toBe('10.1.1.1');
      expect(params.username__icontains).toBeUndefined();
      expect(params.source_ip__icontains).toBeUndefined();
    });

    fireEvent.click(exportButton);
    await waitFor(() => {
      expect(exportUserLoginLogs).toHaveBeenCalled();
    });
    const filterPayload = exportUserLoginLogs.mock.calls[0][0];
    expect(filterPayload.username).toBe('bob');
    expect(filterPayload.source_ip).toBe('10.1.1.1');
    expect(filterPayload.page).toBeUndefined();
    expect(filterPayload.page_size).toBeUndefined();
    expect(filterPayload.login_time_start).toEqual(expect.any(String));
    expect(filterPayload.login_time_end).toEqual(expect.any(String));

    await act(async () => {
      loginSelection?.onChange?.([4], [], { type: 'single' });
    });
    fireEvent.click(exportButton);
    await waitFor(() => {
      expect(exportUserLoginLogs).toHaveBeenLastCalledWith({ selected_ids: [4] });
    });
  });

  it('reset reloads the list without the filters that were just cleared', async () => {
    render(<UserLoginLogs />);
    await waitFor(() => {
      expect(getUserLoginLogs).toHaveBeenCalled();
    });

    fireEvent.change(screen.getByPlaceholderText('system.security.loginAccountPlaceholder'), {
      target: { value: 'bob' },
    });
    fireEvent.change(screen.getByPlaceholderText('system.security.sourceIpPlaceholder'), {
      target: { value: '10.1.1.1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));

    await waitFor(() => {
      const params = getUserLoginLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBe('bob');
      expect(params.source_ip).toBe('10.1.1.1');
    });

    fireEvent.click(screen.getByRole('button', { name: /common\.reset/ }));

    await waitFor(() => {
      const params = getUserLoginLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBeUndefined();
      expect(params.source_ip).toBeUndefined();
      expect(params.status).toBeUndefined();
      expect(params.login_time_start).toEqual(expect.any(String));
      expect(params.login_time_end).toEqual(expect.any(String));
    });
  });
});

describe('ErrorLogsPage export', () => {
  it('waits for the current organization before listing', async () => {
    userInfo.selectedGroup = null;
    const { rerender } = render(<ErrorLogsPage />);
    expect(getErrorLogs).not.toHaveBeenCalled();

    userInfo.selectedGroup = { id: '1', name: 'Default' };
    rerender(<ErrorLogsPage />);
    await waitFor(() => expect(getErrorLogs).toHaveBeenCalled());
  });

  it('exports current filters without pagination, or selected ids when rows are chosen', async () => {
    render(<ErrorLogsPage />);
    await waitFor(() => expect(getErrorLogs).toHaveBeenCalled());

    fireEvent.change(screen.getByPlaceholderText('system.security.errorKeywordPlaceholder'), {
      target: { value: 'timeout' },
    });
    fireEvent.change(screen.getByPlaceholderText('system.security.relatedUserPlaceholder'), {
      target: { value: 'alice' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => {
      expect(getErrorLogs.mock.calls.at(-1)?.[0]).toMatchObject({ keyword: 'timeout', username: 'alice' });
    });

    const exportButton = screen.getByRole('button', { name: /common\.export/ });
    fireEvent.click(exportButton);
    await waitFor(() => expect(exportErrorLogs).toHaveBeenCalled());
    expect(exportErrorLogs.mock.calls[0][0]).toMatchObject({
      keyword: 'timeout',
      username: 'alice',
      time_start: expect.any(String),
      time_end: expect.any(String),
    });
    expect(exportErrorLogs.mock.calls[0][0]).not.toHaveProperty('page');
    expect(exportErrorLogs.mock.calls[0][0]).not.toHaveProperty('page_size');

    await act(async () => {
      errorSelection?.onChange?.([7, 8], [], { type: 'all' });
    });
    fireEvent.click(exportButton);
    await waitFor(() => expect(exportErrorLogs).toHaveBeenLastCalledWith({ selected_ids: [7, 8] }));
  });

  it('reset reloads without cleared filters and failed export can be retried', async () => {
    render(<ErrorLogsPage />);
    await waitFor(() => expect(getErrorLogs).toHaveBeenCalled());
    fireEvent.change(screen.getByPlaceholderText('system.security.errorKeywordPlaceholder'), {
      target: { value: 'timeout' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => expect(getErrorLogs.mock.calls.at(-1)?.[0].keyword).toBe('timeout'));

    fireEvent.click(screen.getByRole('button', { name: /common\.reset/ }));
    await waitFor(() => expect(getErrorLogs.mock.calls.at(-1)?.[0].keyword).toBeUndefined());
    expect(screen.getByPlaceholderText('system.security.errorKeywordPlaceholder')).toHaveProperty('value', '');

    const exportButton = screen.getByRole('button', { name: /common\.export/ });
    exportErrorLogs.mockRejectedValueOnce(new Error('export failed'));
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      await act(async () => {
        fireEvent.click(exportButton);
      });
      expect(exportErrorLogs).toHaveBeenCalledTimes(1);
      await waitFor(() => expect((exportButton as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(exportButton);
      await waitFor(() => expect(exportErrorLogs).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(window.URL.createObjectURL).toHaveBeenCalledTimes(1));
    } finally {
      consoleError.mockRestore();
    }
  });
});

describe('OpenApiCallLogs export', () => {
  it('exports current filters or selected ids and reset clears the query', async () => {
    render(<OpenApiCallLogs />);
    await waitFor(() => expect(getOpenApiCallLogs).toHaveBeenCalled());
    fireEvent.change(screen.getByPlaceholderText('system.security.callAccount'), {
      target: { value: 'alice' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => expect(getOpenApiCallLogs.mock.calls.at(-1)?.[0].username).toBe('alice'));

    const exportButton = screen.getByRole('button', { name: /common\.export/ });
    fireEvent.click(exportButton);
    await waitFor(() => expect(exportOpenApiCallLogs).toHaveBeenCalled());
    expect(exportOpenApiCallLogs.mock.calls[0][0]).toMatchObject({ username: 'alice', page: 1, page_size: 10 });

    await act(async () => {
      openApiSelection?.onChange?.([9], [], { type: 'single' });
    });
    fireEvent.click(exportButton);
    await waitFor(() => expect(exportOpenApiCallLogs).toHaveBeenLastCalledWith({ selected_ids: [9] }));

    fireEvent.click(screen.getByRole('button', { name: /common\.reset/ }));
    await waitFor(() => expect(getOpenApiCallLogs.mock.calls.at(-1)?.[0].username).toBeUndefined());
  });
});
