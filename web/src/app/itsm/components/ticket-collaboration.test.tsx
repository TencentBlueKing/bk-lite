import React from 'react';
import { App } from 'antd';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TicketCollaboration } from './ticket-collaboration';
import { renderItsm as render } from '../test-utils';

const api = vi.hoisted(() => ({
  ready: true,
  listComments: vi.fn().mockResolvedValue({ items: [{ id: 1, operator: '提交人', content: '原始问题', created_at: '2026-11-12T08:00:00Z', attachment_ids: [] }] }),
  listAttachments: vi.fn().mockResolvedValue({ items: [{ id: 2, name: '说明.txt', size: 42, operator: '其他用户', created_at: '2026-11-12T08:00:00Z', can_delete: false }] }),
  addComment: vi.fn().mockResolvedValue({ id: 3 }),
  uploadAttachment: vi.fn(),
  addAttachment: vi.fn(),
  downloadAttachment: vi.fn(),
}));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: vi.fn().mockImplementation(() => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() })) });
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

describe('工单评论与附件', () => {
  it('评论上传文件后用回执绑定工单，发表评论只传附件编号', async () => {
    api.uploadAttachment.mockResolvedValueOnce({ object_name: 'file', receipt: 'receipt' });
    api.addAttachment.mockResolvedValueOnce({ id: 8 });
    const { container } = render(<TicketCollaboration ticketId={1} />);
    await screen.findByText('原始问题');
    const file = new File(['图片'], '截图.png', { type: 'image/png' });
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [file] } });
    await waitFor(() => expect(api.addAttachment).toHaveBeenCalledWith(1, { receipt: 'receipt' }));
    expect(api.uploadAttachment).toHaveBeenCalledWith(file, { ticket_id: 1 });
    fireEvent.click(screen.getByRole('button', { name: '发表评论' }));
    await waitFor(() => expect(api.addComment).toHaveBeenCalledWith(1, '', undefined, [8]));
  });

  it('预览工单图片时只展示本地对象地址，关闭和卸载时释放', async () => {
    const data = new Blob(['图片']);
    const createObjectURL = vi.fn().mockReturnValueOnce('blob:first').mockReturnValueOnce('blob:second');
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL, revokeObjectURL }));
    api.listAttachments.mockResolvedValueOnce({ items: [{ id: 4, name: '截图.png', size: data.size }] });
    api.downloadAttachment.mockResolvedValue(data);
    const view = render(<TicketCollaboration ticketId={1} />);
    fireEvent.click(await screen.findByRole('tab', { name: '附件 (1)' }));
    fireEvent.click(await screen.findByText('预览图片'));
    expect((await screen.findByAltText('截图.png')).getAttribute('src')).toBe('blob:first');
    expect(api.downloadAttachment).toHaveBeenCalledWith(1, 4);
    expect(createObjectURL).toHaveBeenCalledWith(data);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith('blob:first'));
    fireEvent.click(await screen.findByText('预览图片'));
    await screen.findByAltText('截图.png');
    view.unmount();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:second');
  });

  it('回复保留父评论并提交用户输入', async () => {
    render(<App><TicketCollaboration ticketId={1} /></App>);
    await screen.findByText('原始问题');
    fireEvent.click(screen.getByRole('button', { name: /回\s*复/ }));
    fireEvent.change(screen.getByLabelText('评论内容'), { target: { value: '补充说明' } });
    fireEvent.click(screen.getByRole('button', { name: '发表评论' }));
    await waitFor(() => expect(api.addComment).toHaveBeenCalledWith(1, '补充说明', 1, []));
  });
  it('附件显示上传人和下载入口，其他用户没有删除按钮', async () => {
    render(<App><TicketCollaboration ticketId={1} /></App>);
    await screen.findByText('原始问题');
    fireEvent.click(screen.getByRole('tab', { name: '附件 (1)' }));
    expect(await screen.findByText('说明.txt')).toBeTruthy();
    expect(screen.getByRole('button', { name: /下载: 说明\.txt/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /删\s*除/ })).toBeNull();
  });

  it('英文环境翻译评论和附件界面，保留评论原文', async () => {
    render(<TicketCollaboration ticketId={1} />, { locale: 'en' });
    await screen.findByText('原始问题');
    expect(screen.getByRole('tab', { name: 'Comments (1)' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Comment' })).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Attachments (1)' }));
    expect(await screen.findByRole('button', { name: /^Download:/ })).toBeTruthy();
    expect(screen.getByText(/Ticket attachment/)).toBeTruthy();
  });
});
