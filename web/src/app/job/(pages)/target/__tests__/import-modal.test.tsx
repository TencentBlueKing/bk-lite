import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import en from '../../../locales/en.json';
import zh from '../../../locales/zh.json';
import TargetPage from '../page';

const api = vi.hoisted(() => ({
  getTargetList: vi.fn(),
  getTargetSelectionIds: vi.fn(),
  downloadTargetImportTemplate: vi.fn(),
  importTargets: vi.fn(),
}));
const permissions = new Set<string>();
const messageApi = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock('antd', async (importOriginal) => ({
  ...await importOriginal<typeof import('antd')>(),
  message: messageApi,
}));
vi.mock('@/app/job/api', () => ({ default: () => api }));
vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: { id: 1 }, userId: 'admin', flatGroups: [] }),
}));
vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: (keys: string[]) => keys.some(key => permissions.has(key)) }),
}));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false, get: async () => [] }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));
vi.mock('@/components/operate-modal', async (importOriginal) => {
  const { default: OperateModal } = await importOriginal<typeof import('@/components/operate-modal')>();
  return { default: (props: React.ComponentProps<typeof OperateModal>) => props.open ? <OperateModal {...props} /> : null };
});
vi.mock('@/components/credential-picker', () => ({ default: () => null }));
vi.mock('@/components/group-tree-select', () => ({ default: () => null }));

beforeAll(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  window.matchMedia = query => ({
    matches: false, media: query, onchange: null, addListener() {}, removeListener() {},
    addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false,
  });
  window.URL.createObjectURL = () => 'blob:target-template';
  window.URL.revokeObjectURL = () => undefined;
});

beforeEach(() => {
  vi.clearAllMocks();
  permissions.clear();
  permissions.add('Add');
  api.getTargetList.mockResolvedValue({ items: [], count: 0 });
  api.downloadTargetImportTemplate.mockResolvedValue(new Blob(['template']));
});

afterEach(cleanup);

async function openImportDialog() {
  render(<TargetPage />);
  fireEvent.click(await screen.findByRole('button', { name: 'job.importTargets' }));
  return screen.findByRole('dialog');
}

describe('目标导入弹窗', () => {
  it('导入成功显示结果，关闭后重开时文件已清空', async () => {
    api.importTargets.mockResolvedValue({
      created: [{ row: 2, id: 1, name: 'host-1' }],
      updated: [],
      failed: [{ row: 3, reason: 'invalid', values: [] }],
    });
    const dialog = await openImportDialog();
    const input = dialog.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['xlsx'], 'targets.xlsx')] } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => expect(api.importTargets).toHaveBeenCalledOnce());
    const result = await screen.findByRole('dialog');
    expect(within(result).getByText('job.importTargetsRow')).toBeTruthy();
    await waitFor(() => expect(api.getTargetList).toHaveBeenCalledTimes(2));
    fireEvent.click(within(result).getByRole('button', { name: 'job.confirm' }));
    fireEvent.click(screen.getByRole('button', { name: 'job.importTargets' }));
    await waitFor(() => {
      const reopened = screen.getAllByRole('dialog').find(item => within(item).queryByRole('button', { name: 'common.confirm' }));
      expect(reopened).toBeTruthy();
      expect(within(reopened!).getByRole('button', { name: 'common.confirm' })).toHaveProperty('disabled', true);
    });
  });

  it('上传区下方是 5MB/1000 行限制和下载模板，确认在取消左侧', async () => {
    const dialog = await openImportDialog();
    const dragger = dialog.querySelector('.ant-upload-drag');
    if (!dragger) throw new Error('上传区未渲染');

    expect(within(dialog).getByText('job.importTargetsTitle')).toBeTruthy();
    expect(dragger.querySelector('.anticon-cloud-upload')).toBeTruthy();
    expect(dragger.textContent).toContain('job.importTargetsUpload');
    const clickUpload = within(dragger as HTMLElement).getByRole('button', { name: 'job.importTargetsClickUpload' });
    expect(clickUpload.className).toContain('ant-btn-link');
    expect(dragger.textContent).not.toContain('job.importTargetsHint');
    expect(dragger.textContent).not.toContain('job.importTargetsSecretHint');
    expect(dragger.textContent).not.toContain('job.importTargetsLimitHint');

    const limit = within(dialog).getByText('job.importTargetsLimitHint');
    expect(limit.className).toContain('text-[12px]');
    expect(limit.className).toContain('text-[var(--color-text-3)]');
    expect(limit.parentElement?.className).toContain('mt-[16px]');
    const download = within(dialog).getByRole('button', { name: /job\.downloadTargetTemplate/ });
    expect(download.className).toContain('p-0');
    expect(download.className).toContain('ant-btn-link');
    expect(download.querySelector('.anticon-download')).toBeTruthy();
    expect(dragger.compareDocumentPosition(limit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(limit.compareDocumentPosition(download) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect((dragger as HTMLElement).contains(download)).toBe(false);

    const confirm = within(dialog).getByRole('button', { name: 'common.confirm' });
    const cancel = within(dialog).getByRole('button', { name: 'job.cancel' });
    expect(confirm.className).toContain('ant-btn-primary');
    expect(confirm).toHaveProperty('disabled', true);
    expect(within(dialog).queryByRole('button', { name: 'job.confirmImport' })).toBeNull();
    expect(confirm.compareDocumentPosition(cancel) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(download);
    await waitFor(() => expect(api.downloadTargetImportTemplate).toHaveBeenCalledOnce());

    const input = dialog.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['xlsx'], 'targets.xlsx')] } });
    await waitFor(() => expect(confirm).toHaveProperty('disabled', false));
  });

  it('限制文案保留 5MB 和 1000 行，不再把长填写说明放进弹窗文案', () => {
    expect(zh.job.importTargetsUpload).toBe('点击或拖动文件到此处上传');
    expect(zh.job.importTargetsClickUpload).toBe('点击上传');
    expect(zh.job.importTargetsLimitHint).toBe('只能上传xlsx文件，且不超过5MB，最多1000行（不含表头）。');
    expect(zh.job.importTargetsTitle).toBe('导入目标');
    expect(zh.job.downloadTargetTemplate).toBe('下载模板');
    expect(en.job.importTargetsClickUpload).toBe('Click Upload');
    expect(en.job.importTargetsLimitHint).toContain('5MB');
    expect(en.job.importTargetsLimitHint).toContain('1000');
    expect(zh.job).not.toHaveProperty('importTargetsHint');
    expect(zh.job).not.toHaveProperty('importTargetsSecretHint');
    expect(en.job).not.toHaveProperty('importTargetsHint');
    expect(en.job).not.toHaveProperty('importTargetsSecretHint');
  });
});
