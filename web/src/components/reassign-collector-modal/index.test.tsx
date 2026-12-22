import React from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ReassignCollectorModal from './index';

const post = vi.hoisted(() => vi.fn());
vi.mock('@/utils/request', () => ({ default: () => ({ post }) }));

afterEach(() => {
  cleanup();
  post.mockReset();
});

describe('ReassignCollectorModal', () => {
  const labels = {
    title: '更换采集节点',
    placeholder: '选择采集节点',
    confirmText: '确认',
    cancelText: '取消',
  };

  it('loads only when open and confirms the selected id once', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const props = { ...labels, onConfirm, onCancel: vi.fn() };
    post.mockResolvedValue({ items: [{ id: '42', name: 'host' }, { name: 'missing' }] });
    const { rerender } = render(<ReassignCollectorModal {...props} open={false} />);
    expect(post).not.toHaveBeenCalled();
    rerender(<ReassignCollectorModal {...props} open />);
    expect(post).toHaveBeenCalledWith('/node_mgmt/api/node/search/?page=1&page_size=100', {});
    const confirm = screen.getByRole<HTMLButtonElement>('button', { name: /确\s*认/ });
    expect(confirm.disabled).toBe(true);
    await user.click(screen.getByRole('combobox'));
    await user.click(await screen.findByText('host (42)'));
    expect(screen.queryByText('missing')).toBeNull();
    await user.click(confirm);
    expect(onConfirm).toHaveBeenCalledExactlyOnceWith('42');
    expect(post).toHaveBeenCalledTimes(1);
    rerender(<ReassignCollectorModal {...props} open={false} />);
    rerender(<ReassignCollectorModal {...props} open />);
    await waitFor(() => expect(confirm.disabled).toBe(true));
  });

  it('ignores a late response from a previous opening and cancels without writing', async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    const props = { ...labels, onCancel, onConfirm: vi.fn() };
    const pending = Promise.withResolvers<unknown>();
    post.mockReturnValueOnce(pending.promise).mockResolvedValue({ items: [{ id: 'new' }] });
    const { rerender } = render(<ReassignCollectorModal {...props} open />);
    rerender(<ReassignCollectorModal {...props} open={false} />);
    rerender(<ReassignCollectorModal {...props} open />);
    await act(async () => pending.resolve({ items: [{ id: 'old' }] }));
    await user.click(screen.getByRole('combobox'));
    await user.click(await screen.findByTitle('new'));
    await user.click(screen.getByRole('button', { name: /取\s*消/ }));
    expect(onCancel).toHaveBeenCalledOnce();
    expect(props.onConfirm).not.toHaveBeenCalled();
  });
});
