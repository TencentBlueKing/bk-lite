import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider, message } from 'antd';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Page from './page';
import zh from '../../../locales/zh.json';

const api = vi.hoisted(() => ({
  getScriptList: vi.fn().mockResolvedValue({ items: [] }),
  getPlaybookList: vi.fn().mockResolvedValue({ items: [] }),
  getScriptDetail: vi.fn().mockResolvedValue({
    id: 109,
    name: '分页外脚本',
    params: [{ name: 'vm', label: '虚拟机', default: '平台默认', is_required: true }],
  }),
  quickExecute: vi.fn().mockResolvedValue({ id: 13 }),
}));
const route = vi.hoisted(() => ({ query: '', push: vi.fn() }));

vi.mock('@/app/job/api', () => ({ default: () => api }));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false }) }));
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(route.query),
  useRouter: () => ({ push: route.push }),
}));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => {
      const value = zh.job[key.split('.')[1] as keyof typeof zh.job];
      return typeof value === 'string' ? value : key;
    },
  }),
}));
vi.mock('@/components/permission', () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('@/components/script-editor', () => ({ default: () => null }));
vi.mock('@/app/job/components/jobHostSelectionModalRuntime', () => ({
  default: ({ open, singleSelect, onConfirm }: {
    open: boolean;
    singleSelect: boolean;
    onConfirm: (keys: string[], items: unknown[]) => void;
  }) => {
    if (!open || !singleSelect) return null;
    const host = { key: '4', hostName: '隔离目标', ipAddress: '127.0.0.1', osType: 'linux' };
    return <>
      <button onClick={() => onConfirm(['4'], [host])}>选择隔离目标</button>
      <button onClick={() => onConfirm(['4', '5'], [host, { ...host, key: '5' }])}>返回多个目标</button>
    </>;
  },
}));
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }),
});

beforeEach(() => {
  route.query = 'script_id=109&mode=test';
  vi.clearAllMocks();
  vi.spyOn(message, 'success').mockImplementation(vi.fn());
  vi.spyOn(message, 'error').mockImplementation(vi.fn());
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.mocked(message.success).mockRestore();
  vi.mocked(message.error).mockRestore();
});

async function startTest(selection = '选择隔离目标') {
  render(<ConfigProvider theme={{ token: { motion: false } }}><Page /></ConfigProvider>);
  const input = await screen.findByLabelText('虚拟机');
  expect(input).toHaveProperty('value', '');
  fireEvent.change(input, { target: { value: 'vm-01' } });
  fireEvent.click(screen.getByRole('button', { name: /添加目标主机/ }));
  fireEvent.click(screen.getByRole('button', { name: selection }));
  fireEvent.click(screen.getByRole('button', { name: /立即执行/ }));
}

it('按 ID 测试分页外脚本，忽略普通草稿并且只在确认后下发一次', async () => {
  route.query += '&restore=1';
  const draft = JSON.stringify({ jobName: '旧作业', scriptId: 7, selectedHosts: [{ key: 'old' }] });
  sessionStorage.setItem('job.quick-exec.return', draft);
  sessionStorage.setItem('job.quick-exec.replay', draft);
  await startTest();
  expect(api.getScriptDetail).toHaveBeenCalledWith(109);
  expect(api.getScriptList).not.toHaveBeenCalled();
  expect(api.getPlaybookList).not.toHaveBeenCalled();
  const dialog = await screen.findByRole('dialog');
  expect(dialog.textContent).toContain('分页外脚本');
  expect(dialog.textContent).toContain('隔离目标');
  expect(api.quickExecute).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole('button', { name: '确认执行' }));
  await waitFor(() => expect(route.push).toHaveBeenCalledWith('/job/execution/job-record?id=13&from=quick-exec'));
  expect(api.quickExecute).toHaveBeenCalledTimes(1);
  expect(api.quickExecute).toHaveBeenCalledWith(expect.objectContaining({
    script_id: 109,
    target_list: [expect.objectContaining({ target_id: 4 })],
    params: [{ name: 'vm', value: 'vm-01', is_modified: true }],
  }));
  expect(sessionStorage.getItem('job.quick-exec.return')).toBe(draft);
  expect(sessionStorage.getItem('job.quick-exec.replay')).toBe(draft);
});

it('取消测试不下发作业', async () => {
  await startTest();
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(api.quickExecute).not.toHaveBeenCalled();
});

it('目标选择组件返回多个目标时拒绝下发', async () => {
  await startTest('返回多个目标');
  await waitFor(() => expect(message.error).toHaveBeenCalledWith('请选择一个测试目标'));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(api.quickExecute).not.toHaveBeenCalled();
});

it('普通快速执行优先恢复返回草稿，保留重放草稿', async () => {
  route.query = 'restore=1';
  sessionStorage.setItem('job.quick-exec.return', JSON.stringify({ jobName: '返回的作业', scriptId: 109 }));
  const replay = JSON.stringify({ jobName: '重放作业', scriptId: 7 });
  sessionStorage.setItem('job.quick-exec.replay', replay);
  render(<Page />);
  expect(await screen.findByDisplayValue('返回的作业')).toBeTruthy();
  expect(sessionStorage.getItem('job.quick-exec.return')).toBeNull();
  expect(sessionStorage.getItem('job.quick-exec.replay')).toBe(replay);
});
