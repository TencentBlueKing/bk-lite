import React from 'react';
import { message } from 'antd';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Dashboard from '../Dashboard';
import { resetAppCapabilityCache } from '@/context/appCapabilities/load';
import { APP_CAPABILITY_LOADERS } from '@/context/appCapabilities/catalog';

const api = vi.hoisted(() => ({
  loading: false, getAccess: vi.fn(), replace: vi.fn(), t: (key: string) => key,
}));
vi.mock('../api', () => ({ useHomepageApi: () => api }));
vi.mock('next/navigation', () => ({ useRouter: () => api }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => api }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => api }));
vi.mock('@/app/ops-analysis/context/common', () => ({ OpsAnalysisProvider: React.Fragment }));
vi.mock('@/app/ops-analysis/(pages)/view/dashBoard', () => ({
  default: (props: object) => <output>{JSON.stringify(props)}</output>,
}));

const ok = { status: 'ok', name: '首页', desc: '说明', is_build_in: true };

beforeEach(() => {
  resetAppCapabilityCache();
  vi.clearAllMocks();
  api.loading = false;
  vi.spyOn(message, 'warning').mockImplementation(vi.fn());
  vi.spyOn(APP_CAPABILITY_LOADERS, 'ops-analysis');
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it.each(['missing', 'org', 'permission', 'unknown', 'error'])('拒绝或失败时回工作台，未加载仪表盘 %s', async (status) => {
  if (status === 'error') api.getAccess.mockRejectedValueOnce(new Error('offline'));
  else api.getAccess.mockResolvedValueOnce({ status });
  render(<Dashboard dashboardId="7" />);
  await waitFor(() => expect(api.replace).toHaveBeenCalledWith('/ops-console/home'));
  if (status === 'missing') expect(message.warning).toHaveBeenCalledWith('opsHomepage.fallbackMissing');
  else if (status === 'org') expect(message.warning).toHaveBeenCalledWith('opsHomepage.fallbackOrg');
  else expect(message.warning).not.toHaveBeenCalled();
  expect(APP_CAPABILITY_LOADERS['ops-analysis']).not.toHaveBeenCalled();
  expect(screen.queryByRole('status')).toBeNull();
});

it('等用户就绪，切换时隐藏旧图，不接受过期的组织检查结果', async () => {
  let finish!: (value: unknown) => void;
  api.loading = true;
  api.getAccess.mockResolvedValueOnce(ok)
    .mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }))
    .mockResolvedValueOnce(ok);
  const { rerender } = render(<Dashboard dashboardId="1" />);
  expect(api.getAccess).not.toHaveBeenCalled();
  api.loading = false;
  rerender(<Dashboard dashboardId="1" />);
  await screen.findByRole('status');
  rerender(<Dashboard dashboardId="2" />);
  expect(screen.queryByRole('status')).toBeNull();
  rerender(<Dashboard dashboardId="3" />);
  await act(async () => finish({ status: 'org' }));
  const output = await screen.findByRole('status');
  expect(JSON.parse(output.textContent || '')).toEqual({
    selectedDashboard: {
      type: 'dashboard', id: 'homepage-3', data_id: '3', name: '首页', desc: '说明', is_build_in: true,
    },
    homepageMode: true,
  });
  expect(api.getAccess.mock.calls).toEqual([['1'], ['2'], ['3']]);
  expect(api.replace).not.toHaveBeenCalled();
  expect(message.warning).not.toHaveBeenCalled();
});

it('访问允许但当前版本缺少画布入口时回工作台', async () => {
  api.getAccess.mockResolvedValueOnce(ok);
  vi.mocked(APP_CAPABILITY_LOADERS['ops-analysis']).mockResolvedValueOnce({ widgets: {} });
  render(<Dashboard dashboardId="7" />);
  await waitFor(() => expect(api.replace).toHaveBeenCalledWith('/ops-console/home'));
  expect(screen.queryByRole('status')).toBeNull();
  expect(message.warning).not.toHaveBeenCalled();
});

it('切换期间旧画布模块晚到不会覆盖新页面', async () => {
  let resolveContent!: (value: { default: () => React.ReactElement }) => void;
  const load = vi.fn(() => Promise.resolve({ default: () => <div>第二页</div> }))
    .mockImplementationOnce(() => new Promise((resolve) => { resolveContent = resolve; }));
  vi.mocked(APP_CAPABILITY_LOADERS['ops-analysis']).mockResolvedValueOnce({
    widgets: { 'ops-analysis.homepage': load },
  });
  api.getAccess.mockResolvedValue(ok);
  const { rerender } = render(<Dashboard dashboardId="1" />);
  await waitFor(() => expect(load).toHaveBeenCalledOnce());
  rerender(<Dashboard dashboardId="2" />);
  await screen.findByText('第二页');
  await act(async () => resolveContent({ default: () => <div>第一页</div> }));
  expect(screen.queryByText('第一页')).toBeNull();
  expect(screen.getByText('第二页')).toBeDefined();
});
