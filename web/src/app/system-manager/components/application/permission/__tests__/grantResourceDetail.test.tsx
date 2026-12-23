import React from 'react';
import { cleanup, render, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import GrantResourceDetail, { GrantResourcePreview } from '../grantResourceDetail';

const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, unknown>) => {
      const template = fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (match, name: string) => (
        values[name] == null ? match : String(values[name])
      ));
    },
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppData: (...args: unknown[]) => getAppData(...args),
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

describe('GrantResourceDetail', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('marks a stored instance missing only after the resource scan finishes', async () => {
    getAppData.mockResolvedValue({
      count: 1,
      items: [{ id: 'alive', name: 'order-web-01' }],
    });

    const { findByText, queryByText } = render(
      <GrantResourceDetail
        open
        title="主机 · 2"
        module="instances"
        subModule="host"
        clientId="cmdb"
        formGroupId="1"
        instances={[
          { id: 'alive', name: 'order-web-01' },
          { id: 'gone', name: 'order-web-02' },
        ]}
        permission="view"
        onClose={() => undefined}
      />,
    );

    expect(await findByText('order-web-02')).toBeTruthy();
    expect(queryByText('已删除或当前无法访问')).toBeNull();
    expect(queryByText('资源加载失败，请重试')).toBeNull();
    await waitFor(() => {
      expect(document.body.querySelector('.text-\\[var\\(--color-text-3\\)\\]')).toBeTruthy();
    });
  }, 15000);

  it('fills missing stored IPs from the live resource scan', async () => {
    getAppData.mockResolvedValue({
      count: 1,
      items: [{ id: 'alive', name: 'order-web-01', ip: '10.0.0.8' }],
    });

    const { findByText } = render(
      <GrantResourceDetail
        open
        title="主机 · 1"
        module="instances"
        subModule="host"
        clientId="cmdb"
        formGroupId="1"
        instances={[{ id: 'alive', name: 'order-web-01' }]}
        permission="view"
        onClose={() => undefined}
      />,
    );

    expect(await findByText('10.0.0.8')).toBeTruthy();
  });

  it('shows a load failure instead of treating every stored instance as missing', async () => {
    getAppData.mockRejectedValue(new Error('catalog down'));

    const { findByText, queryByText } = render(
      <GrantResourceDetail
        open
        title="主机 · 1"
        module="instances"
        subModule="host"
        clientId="cmdb"
        formGroupId="1"
        instances={[{ id: 'gone', name: 'order-web-02' }]}
        permission="view"
        onClose={() => undefined}
      />,
    );

    expect(await findByText('资源加载失败，请重试')).toBeTruthy();
    expect(await findByText('order-web-02')).toBeTruthy();
    await waitFor(() => {
      expect(queryByText('已删除或当前无法访问')).toBeNull();
    });
  });

  it('lists current resources for an all-scope grant', async () => {
    getAppData.mockResolvedValue({
      count: 2,
      items: [
        { id: 'h1', name: 'host-1', ip: '10.0.0.1' },
        { id: 'h2', name: 'host-2', ip: '10.0.0.2' },
      ],
    });

    const { findByText } = render(
      <GrantResourceDetail
        open
        title="全部实例"
        module="instances"
        subModule="host"
        clientId="cmdb"
        formGroupId="1"
        scope="all"
        instances={[]}
        permission="view"
        onClose={() => undefined}
      />,
    );

    expect(await findByText('host-1')).toBeTruthy();
    expect(await findByText('host-2')).toBeTruthy();
    expect(getAppData).toHaveBeenCalledWith(expect.objectContaining({
      params: expect.objectContaining({ page: 1, page_size: 10, module: 'instances' }),
    }));
  });
});

describe('GrantResourcePreview', () => {
  afterEach(() => {
    cleanup();
  });

  it('shows every instance in a scrollable preview without empty placeholders', async () => {
    const user = userEvent.setup();
    const { findByText, getByRole, queryByText } = render(
      <GrantResourcePreview
        module="instances"
        instances={[
          { id: '1', name: 'order-web-01' },
          { id: '2', name: 'order-db-01', ip: '10.0.0.2' },
          { id: '3', name: 'hk-gateway-host-01' },
          { id: '4', name: 'order-cache-01' },
          { id: '5', name: 'order-mq-01' },
          { id: '6', name: 'order-job-01' },
        ]}
        permission="view"
        label="指定实例（6）"
        onOpen={() => undefined}
      />,
    );

    await user.hover(getByRole('button', { name: '指定实例（6）' }));
    expect(await findByText('order-web-01')).toBeTruthy();
    expect(await findByText('10.0.0.2')).toBeTruthy();
    expect(await findByText('order-job-01')).toBeTruthy();
    expect(queryByText('还有 1 个，点击查看全部')).toBeNull();
    expect(queryByText('点击查看全部')).toBeNull();
    expect(queryByText('—')).toBeNull();
    expect(document.body.querySelector('.max-h-60.overflow-y-auto')).toBeTruthy();
  });
});
