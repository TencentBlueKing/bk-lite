import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import OperationLogs from '../operationLogs';
import UserLoginLogs from '../loginLogs';
import OpenApiCallLogs from '../openapiCallLogs';

const {
  getOperationLogs,
  getUserLoginLogs,
  getOpenApiCallLogs,
} = vi.hoisted(() => ({
  getOperationLogs: vi.fn(),
  getUserLoginLogs: vi.fn(),
  getOpenApiCallLogs: vi.fn(),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [{ name: 'cmdb', display_name: 'CMDB' }],
  }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: { id: '1', name: 'Default' } }),
}));

vi.mock('@/app/system-manager/api/security', () => ({
  useSecurityApi: () => ({
    getOperationLogs,
    exportOperationLogs: vi.fn(),
    getUserLoginLogs,
    exportUserLoginLogs: vi.fn(),
    getOpenApiCallLogs,
    exportOpenApiCallLogs: vi.fn(),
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
  default: ({
    columns,
    dataSource,
    pagination,
  }: {
    columns: Array<{
      key?: string;
      dataIndex?: string;
      render?: (value: unknown, record: Record<string, unknown>) => React.ReactNode;
    }>;
    dataSource?: Array<Record<string, unknown>>;
    pagination?: { onChange?: (page: number, pageSize: number) => void; pageSize?: number };
  }) => (
    <div>
      <button type="button" onClick={() => pagination?.onChange?.(2, pagination.pageSize || 20)}>
        next-page
      </button>
      {dataSource?.map((record, index) => (
        <div key={String(record.id ?? index)}>
          {columns.map((column) => {
            const key = column.key || column.dataIndex || '';
            const value = column.dataIndex ? record[column.dataIndex] : undefined;
            return (
              <div key={key}>
                {column.render ? column.render(value, record) : String(value ?? '')}
              </div>
            );
          })}
        </div>
      ))}
    </div>
  ),
}));

vi.mock('react-diff-viewer-continued', () => ({
  default: () => null,
}));

beforeEach(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  });
  getOperationLogs.mockResolvedValue({
    items: [{
      id: 1,
      username: 'alice',
      app: 'cmdb',
      app_name: 'CMDB',
      target_name: 'host-1',
      outcome: 'failure',
      failure_reason: 'permission denied',
      operation_time: '2026-12-30 10:00:00',
    }],
    count: 1,
  });
  getUserLoginLogs.mockResolvedValue({
    items: [{
      id: 2,
      username: 'bob',
      source_ip: '10.0.0.8',
      status: 'failed',
      status_display: '失败',
      failure_reason: 'bad password',
      login_time: '2026-12-30 10:00:00',
    }],
    count: 1,
  });
  getOpenApiCallLogs.mockResolvedValue({
    items: [{
      id: 3,
      username: 'carol',
      source_ip: '10.0.0.9',
      path: '/openapi/v1/hosts',
      call_result: 'auth_denied',
      http_status: 403,
      error_code: 'SCOPE_DENIED',
      created_at: '2026-12-30 10:00:00',
    }],
    count: 1,
  });
});

afterEach(() => {
  cleanup();
  getOperationLogs.mockReset();
  getUserLoginLogs.mockReset();
  getOpenApiCallLogs.mockReset();
});

describe('audit log query UX', () => {
  it('loads operation logs for the last 7 days and applies more filters on confirm', async () => {
    render(<OperationLogs />);
    await waitFor(() => expect(getOperationLogs).toHaveBeenCalled());
    expect(getOperationLogs.mock.calls[0][0].operation_time_start).toEqual(expect.any(String));

    fireEvent.click(screen.getByRole('button', { name: /system\.security\.moreFilters/ }));
    fireEvent.mouseDown(screen.getByText('system.security.operationTypePlaceholder'));
    fireEvent.click(await screen.findByText('common.create'));
    fireEvent.click(screen.getByRole('button', { name: 'system.security.moreFiltersConfirm' }));

    await waitFor(() => {
      expect(getOperationLogs.mock.calls.at(-1)?.[0].action_type).toBe('create');
    });
    expect(screen.getByRole('button', { name: /system\.security\.moreFilters \(1\)/ })).toBeTruthy();
  });

  it('quick-filters an operation log field and keeps the other applied filters', async () => {
    render(<OperationLogs />);
    await waitFor(() => expect(screen.getByText('alice')).toBeTruthy());

    fireEvent.change(screen.getByPlaceholderText('system.security.targetPlaceholder'), {
      target: { value: 'host-1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => expect(getOperationLogs.mock.calls.at(-1)?.[0].target).toBe('host-1'));

    fireEvent.mouseEnter(screen.getByText('alice').parentElement as HTMLElement);
    fireEvent.click(screen.getByRole('button', { name: 'system.security.quickFilter' }));

    await waitFor(() => {
      const params = getOperationLogs.mock.calls.at(-1)?.[0];
      expect(params.username).toBe('alice');
      expect(params.target).toBe('host-1');
    });
    expect(screen.getByPlaceholderText('system.security.operatorPlaceholder')).toHaveProperty('value', 'alice');
  });

  it('shows the operation failure reason on hover and keeps the detail button', async () => {
    render(<OperationLogs />);
    await waitFor(() => expect(screen.getByText('system.security.outcomeFailure')).toBeTruthy());
    fireEvent.mouseEnter(screen.getByText('system.security.outcomeFailure'));
    expect(await screen.findByText('permission denied')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'common.detail' })).toBeTruthy();
  });

  it('quick-filters a login account and shows the login failure reason', async () => {
    render(<UserLoginLogs />);
    await waitFor(() => expect(screen.getByText('bob')).toBeTruthy());
    fireEvent.mouseEnter(screen.getByText('bob').parentElement as HTMLElement);
    fireEvent.click(screen.getByRole('button', { name: 'system.security.quickFilter' }));
    await waitFor(() => expect(getUserLoginLogs.mock.calls.at(-1)?.[0].username).toBe('bob'));

    fireEvent.mouseEnter(screen.getByText('失败'));
    expect(await screen.findByText('bad password')).toBeTruthy();
  });

  it('quick-filters an API source IP into more filters and shows auth denied details', async () => {
    render(<OpenApiCallLogs />);
    await waitFor(() => expect(screen.getByText('10.0.0.9')).toBeTruthy());
    fireEvent.mouseEnter(screen.getByText('10.0.0.9').parentElement as HTMLElement);
    fireEvent.click(screen.getByRole('button', { name: 'system.security.quickFilter' }));
    await waitFor(() => expect(getOpenApiCallLogs.mock.calls.at(-1)?.[0].source_ip).toBe('10.0.0.9'));
    expect(screen.getByRole('button', { name: /system\.security\.moreFilters \(1\)/ })).toBeTruthy();

    fireEvent.mouseEnter(screen.getByText('system.security.apiCallResultAuthDenied'));
    expect(await screen.findByText(/SCOPE_DENIED/)).toBeTruthy();
  });

  it('pages with applied filters and ignores an unsubmitted draft', async () => {
    render(<OperationLogs />);
    await waitFor(() => expect(screen.getByText('alice')).toBeTruthy());

    fireEvent.change(screen.getByPlaceholderText('system.security.operatorPlaceholder'), {
      target: { value: 'alice' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common\.search/ }));
    await waitFor(() => expect(getOperationLogs.mock.calls.at(-1)?.[0].username).toBe('alice'));

    fireEvent.change(screen.getByPlaceholderText('system.security.operatorPlaceholder'), {
      target: { value: 'draft-only' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'next-page' }));

    await waitFor(() => {
      const params = getOperationLogs.mock.calls.at(-1)?.[0];
      expect(params.page).toBe(2);
      expect(params.username).toBe('alice');
    });
  });
});
