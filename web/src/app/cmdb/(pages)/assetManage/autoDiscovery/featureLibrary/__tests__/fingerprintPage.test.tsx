import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import PortPage from '../port/page';
import ProcessPage from '../process/page';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
const route = vi.hoisted(() => new URLSearchParams());
vi.mock('@/utils/request', () => ({ default: () => api }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('next/navigation', () => ({ useSearchParams: () => route }));
vi.mock('@/hooks/usePermissions', () => ({
  default: (path: string) => ({
    hasPermission: () => path === '/cmdb/assetManage/autoDiscovery/featureLibrary/soid',
  }),
}));
vi.mock('@/app/cmdb/api', async () => ({
  ...await import('@/app/cmdb/api/portFingerprint'),
  ...await import('@/app/cmdb/api/processFingerprint'),
}));
vi.mock('@/components/custom-table', () => ({ default: () => null }));

beforeAll(() => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addListener: vi.fn(), removeListener: vi.fn() });
  api.get.mockImplementation(async (path: string) => path.endsWith('/model/')
    ? [{ model_id: 'custom', model_name: 'custom' }] : []);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  route.delete('type');
  route.delete('target_type');
});

it.each([
  ['port', PortPage, 'port', '0081'],
  ['process', ProcessPage, 'search', ' svc '],
] as const)('%s 搜索保留原始输入，重置后不再传筛选项', async (kind, Page, key, text) => {
  route.set('type', ' mysql ');
  route.set('target_type', 'redis');
  render(<Page />);
  const path = '/cmdb/api/' + kind + '_fingerprint/';
  const page = { page: 1, page_size: 20 };
  await waitFor(() => expect(api.get).toHaveBeenLastCalledWith(path, {
    params: { ...page, target_type: 'mysql' },
  }));
  const input = screen.getByPlaceholderText(
    kind === 'port' ? 'common.searchKeywordPlaceholder' : 'OidLibrary.processPlaceholder',
  );
  fireEvent.change(input, { target: { value: text } });
  expect(api.get).toHaveBeenCalledTimes(2);
  fireEvent.keyDown(input, { key: 'Enter', keyCode: 13 });
  await waitFor(() => expect(api.get).toHaveBeenLastCalledWith(path, {
    params: { ...page, target_type: 'mysql', [key]: text },
  }));
  fireEvent.click(screen.getByText('common.reset'));
  await waitFor(() => expect(api.get).toHaveBeenLastCalledWith(path, { params: page }));
});

it('进程匹配规则至少填一项，内置模型无需绑定', async () => {
  route.set('type', 'mysql');
  render(<ProcessPage />);
  fireEvent.click(screen.getByText('common.new'));
  fireEvent.click(screen.getByText('OK'));
  await screen.findAllByText('OidLibrary.processRuleRequired');
  expect(api.post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByPlaceholderText('OidLibrary.windowsImagePlaceholder'), {
    target: { value: '  svc.exe  ' },
  });
  fireEvent.click(screen.getByText('OK'));
  await waitFor(() => expect(api.post).toHaveBeenCalledWith('/cmdb/api/process_fingerprint/', {
    target_type: 'mysql', linux_process: '', windows_image: 'svc.exe',
  }));
  expect(api.post).toHaveBeenCalledTimes(1);
});

it('端口指纹固定 TCP，自定义模型创建成功后才提交绑定', async () => {
  route.set('target_type', 'custom');
  render(<PortPage />);
  fireEvent.click(screen.getByText('common.new'));
  fireEvent.change(await screen.findByPlaceholderText('{host}-{port}'), {
    target: { value: '{host}:{port}' },
  });
  fireEvent.change(screen.getByPlaceholderText('1-65535'), { target: { value: '65535' } });
  fireEvent.click(screen.getByText('OK'));
  await waitFor(() => expect(api.post.mock.calls).toEqual([
    ['/cmdb/api/port_fingerprint/', { target_type: 'custom', port: 65535, protocol: 'tcp' }],
    ['/cmdb/api/fingerprint_binding/', {
      model_id: 'custom', attr_map: {}, inst_name_template: '{host}:{port}',
    }],
  ]));
});
