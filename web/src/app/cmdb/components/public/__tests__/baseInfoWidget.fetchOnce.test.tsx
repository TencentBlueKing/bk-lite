import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

const INST_UUID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';

const apis = vi.hoisted(() => ({
  getInstanceDetail: vi.fn(async () => ({
    inst_uuid: INST_UUID,
    model_id: 'host',
    inst_name: 'web-1',
  })),
  getModelAttrGroupsFullInfo: vi.fn(async () => ({
    model_name: '主机',
    groups: [{ id: 1, name: 'base', attrs: [] }],
  })),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useInstanceApi: () => ({
    getInstanceDetail: async (...args: unknown[]) =>
      apis.getInstanceDetail(...args),
  }),
  useModelApi: () => ({
    getModelAttrGroupsFullInfo: async (...args: unknown[]) =>
      apis.getModelAttrGroupsFullInfo(...args),
  }),
}));

vi.mock('@/app/cmdb/context/common', () => ({
  useCmdbUserList: () => [],
  useCommon: () => ({
    modelList: [{ model_id: 'host', model_name: '目录主机', icn: 'cc-host' }],
  }),
}));

vi.mock('@/app/cmdb/(pages)/assetData/detail/baseInfo/list', () => ({
  default: () => <div data-testid="base-info-list" />,
}));

import BaseInfoWidget from '../BaseInfoWidget';

beforeAll(() => {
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

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('cmdb base info public widget fetch once', () => {
  it('does not retrigger detail bootstrap when API identities change each render', async () => {
    render(<BaseInfoWidget instUuid={INST_UUID} />);
    await waitFor(() => {
      expect(screen.getByTestId('base-info-list')).toBeTruthy();
    });
    expect(apis.getInstanceDetail).toHaveBeenCalledTimes(1);
    expect(apis.getModelAttrGroupsFullInfo).toHaveBeenCalledTimes(1);
    const settled = apis.getInstanceDetail.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(apis.getInstanceDetail.mock.calls.length).toBe(settled);
  });

  it('delegates open-in-cmdb action to onHeaderAction when provided', async () => {
    const onHeaderAction = vi.fn();
    const { unmount } = render(
      <BaseInfoWidget instUuid={INST_UUID} onHeaderAction={onHeaderAction} />,
    );
    await waitFor(() => {
      expect(onHeaderAction).toHaveBeenCalled();
      const lastCallArg = onHeaderAction.mock.calls.at(-1)?.[0];
      expect(lastCallArg).toBeTruthy();
    });
    expect(screen.queryByRole('link', { name: 'Model.openInCmdb' })).toBeNull();
    unmount();
    expect(onHeaderAction).toHaveBeenLastCalledWith(null);
  });

  it('renders open-in-cmdb link in self when onHeaderAction is absent', async () => {
    render(<BaseInfoWidget instUuid={INST_UUID} />);
    const link = await screen.findByRole('link', { name: 'Model.openInCmdb' });
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    await waitFor(() => {
      const query = new URL(link.getAttribute('href') || '', 'http://localhost').searchParams;
      expect(query.get('inst_uuid')).toBe(INST_UUID);
      expect(query.get('inst_name')).toBe('web-1');
      expect(query.get('model_id')).toBe('host');
      expect(query.get('model_name')).toBe('主机');
      expect(query.get('icn')).toBe('cc-host');
      expect(query.get('screen')).toBeNull();
    });
  });

  it('uses ip_addr on the href when the instance has no name', async () => {
    apis.getInstanceDetail.mockResolvedValueOnce({
      inst_uuid: INST_UUID,
      model_id: 'host',
      ip_addr: '10.24.10.13',
    });
    render(<BaseInfoWidget instUuid={INST_UUID} />);
    const link = await screen.findByRole('link', { name: 'Model.openInCmdb' });
    await waitFor(() => {
      const query = new URL(link.getAttribute('href') || '', 'http://localhost').searchParams;
      expect(query.get('inst_name')).toBeNull();
      expect(query.get('ip_addr')).toBe('10.24.10.13');
      expect(query.get('model_name')).toBe('主机');
    });
  });

  it('keeps the new-tab link when instance detail fails', async () => {
    apis.getInstanceDetail.mockRejectedValueOnce(new Error('missing'));
    render(<BaseInfoWidget instUuid={INST_UUID} />);
    const link = await screen.findByRole('link', { name: 'Model.openInCmdb' });
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('href')).toContain(`inst_uuid=${INST_UUID}`);
    expect(screen.getByText('common.loadFailed')).toBeTruthy();
  });
});
