import { renderItsm as render } from '../../test-utils';
import React from 'react';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import ChangePage from './page';
import DutyPage from '../duty/page';

const api = vi.hoisted(() => ({ ready: true, listResources: vi.fn(), createResource: vi.fn(), updateResource: vi.fn(), deleteResource: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('../../components/user-selector', () => ({
  UserSelector: ({ ariaLabel, value, onChange }: { ariaLabel: string; value: string[]; onChange: (value: string[]) => void }) => (
    <input aria-label={ariaLabel} value={value.join(',')} onChange={event => onChange(event.target.value ? event.target.value.split(',') : [])} />
  ),
}));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
beforeEach(() => {
  vi.resetAllMocks();
  api.createResource.mockResolvedValue({ id: 2 });
  api.updateResource.mockResolvedValue({ id: 1 });
});

const mutable = { can_add: true, can_edit: true, can_delete: true };
const save = () => fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
const pickDateTime = (label: string, value: string) => {
  const input = screen.getByLabelText(label);
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: 'Enter' });
};

it('变更窗口保存带时区的时间范围，逆序输入留在弹窗', async () => {
  api.listResources.mockResolvedValue({ items: [], ...mutable });
  render(<ChangePage />);
  fireEvent.click(await screen.findByRole('button', { name: '新建变更窗口' }));
  fireEvent.change(screen.getByLabelText('名称'), { target: { value: '  例行维护  ' } });
  pickDateTime('开始时间', '2026-12-01 10:00:00');
  pickDateTime('结束时间', '2026-12-01 09:00:00');
  save();
  expect((await screen.findByRole('alert')).textContent).toContain('结束时间须晚于开始时间');
  expect(api.createResource).not.toHaveBeenCalled();

  pickDateTime('结束时间', '2026-12-01 11:00:00');
  save();
  await waitFor(() => expect(api.createResource).toHaveBeenCalledWith('changes', {
    name: '例行维护', start_at: new Date('2026-12-01T10:00').toISOString(), end_at: new Date('2026-12-01T11:00').toISOString(),
  }));
});

it('英文环境翻译变更窗口表格和编辑表单，保留记录名称', async () => {
  api.listResources.mockResolvedValue({ items: [{ id: 4, name: 'Quarterly maintenance', start_at: '2026-12-01T10:00:00Z', end_at: '2026-12-01T11:00:00Z' }], ...mutable });
  render(<ChangePage />, { locale: 'en' });
  await screen.findByText('Quarterly maintenance');
  expect(screen.getByPlaceholderText('Search change windows')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'New change window' }));
  const dialog = screen.getByRole('dialog');
  expect(dialog.textContent).toContain('New change window');
  expect(screen.getByLabelText('Start time')).toBeTruthy();
  expect(screen.getByLabelText('End time')).toBeTruthy();
  expect(screen.getByText('Quarterly maintenance')).toBeTruthy();
});

it('值班管理可以编辑日期和人员，列表按值班日期搜索', async () => {
  api.listResources.mockResolvedValue({ items: [{ id: 1, name: '白班', day: '2026-12-01', members: ['alice'] }], ...mutable });
  render(<DutyPage />);
  await screen.findByText('alice');
  const search = screen.getByRole('searchbox');
  fireEvent.change(search, { target: { value: '2026-12-02' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter', charCode: 13 });
  fireEvent.keyUp(search, { key: 'Enter', code: 'Enter', charCode: 13 });
  expect(screen.queryByText('alice')).toBeNull();
  fireEvent.change(search, { target: { value: '2026-12-01' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter', charCode: 13 });
  fireEvent.keyUp(search, { key: 'Enter', code: 'Enter', charCode: 13 });
  fireEvent.click(screen.getByRole('button', { name: '白班' }));
  fireEvent.click(screen.getByLabelText('值班日期'));
  fireEvent.click(document.querySelector('[title="2026-12-02"]')!);
  fireEvent.change(screen.getByRole('textbox', { name: '值班人员' }), { target: { value: 'alice,bob' } });
  save();
  await waitFor(() => expect(api.updateResource).toHaveBeenCalledWith('duties', 1, { name: '白班', day: '2026-12-02', members: ['alice', 'bob'] }));
});

it('只读值班角色只能查看排班和人员', async () => {
  api.listResources.mockResolvedValue({ items: [{ id: 1, name: '只读排班', day: '2026-12-01', members: ['alice'] }], can_add: false, can_edit: false, can_delete: false });
  render(<DutyPage />);
  await screen.findByText('只读排班');
  expect(screen.getByText('alice')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^新建/ })).toBeNull();
  expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
  expect(screen.queryByRole('button', { name: '更多操作' })).toBeNull();
});

it('变更列表失败时展示错误和重试，重试后展示真实空状态', async () => {
  api.listResources.mockRejectedValueOnce(new Error('窗口暂时不可用')).mockResolvedValueOnce({ items: [], ...mutable });
  render(<ChangePage />);
  expect((await screen.findByRole('alert')).textContent).toContain('加载失败');
  expect(screen.queryByText('暂无变更窗口')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
  await screen.findByText('暂无变更窗口');
  expect(screen.queryByRole('alert')).toBeNull();
});
