// @vitest-environment jsdom
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { ChatContentProvider, ConversationActions, ConversationEdit } from '@bk-lite/chat-content/ui';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('用户消息只展示有权限的操作，复制保留 Markdown，成功提示在原位复原', async () => {
  vi.useFakeTimers();
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('navigator', { clipboard: { writeText } });
  const text = '列表\n\n- **主机 A**\n- 主机 B';
  const edit = vi.fn();
  const fork = vi.fn();
  const view = render(<ConversationActions role="user" text={text} onEdit={edit} />);
  expect(view.getAllByRole('button').map(button => button.getAttribute('aria-label'))).toEqual(['复制', '编辑']);
  const copy = view.getByRole('button', { name: '复制' });
  await act(async () => { fireEvent.click(copy); });
  expect(writeText).toHaveBeenCalledWith(text);
  expect(view.getByRole('button', { name: '已复制' })).toBe(copy);
  act(() => { vi.advanceTimersByTime(1600); });
  expect(view.getByRole('button', { name: '复制' })).toBe(copy);
  fireEvent.click(view.getByRole('button', { name: '编辑' }));
  expect(edit).toHaveBeenCalledOnce();
  view.rerender(<ConversationActions role="user" text={text} onFork={fork} />);
  expect(view.queryByRole('button', { name: '编辑' })).toBeNull();
  fireEvent.click(view.getByRole('button', { name: '从此处创建分支' }));
  expect(fork).toHaveBeenCalledOnce();
});

it('回答的赞、踩可直接切换或撤销，反馈详情只对已评价回答可用', async () => {
  const save = vi.fn().mockResolvedValue(undefined);
  const details = vi.fn();
  const answer = (feedback?: 'like' | 'dislike') => <ConversationActions role="assistant" text="结果" latest
    feedback={feedback} onFeedback={save} onFeedbackDetail={details} onFork={vi.fn()} />;
  const view = render(answer());
  expect(view.getAllByRole('button').map(button => button.getAttribute('aria-label'))).toEqual(['复制', '赞', '踩', '从此处创建分支']);
  const vote = async (name: string) => act(async () => { fireEvent.click(view.getByRole('button', { name })); });
  await vote('赞');
  view.rerender(answer('like'));
  expect(view.getByRole('button', { name: '赞', pressed: true })).toBeTruthy();
  fireEvent.click(view.getByRole('button', { name: '编辑反馈' }));
  expect(details).toHaveBeenCalledOnce();
  await vote('踩');
  view.rerender(answer('dislike'));
  await vote('踩');
  expect(save.mock.calls).toEqual([['like'], ['dislike'], [null]]);
});

it('保存评价期间不可重复提交，失败后保留原选择并允许重试', async () => {
  let reject!: () => void;
  const pending = new Promise<void>((_, fail) => { reject = fail; });
  const save = vi.fn().mockReturnValueOnce(pending).mockResolvedValue(undefined);
  const view = render(<ConversationActions role="assistant" text="结果" feedback="like" onFeedback={save} />);
  const dislike = view.getByRole('button', { name: '踩' });
  fireEvent.click(dislike);
  fireEvent.click(dislike);
  expect(save).toHaveBeenCalledOnce();
  await act(async () => { reject(); });
  expect(view.getByRole('alert')).toBeTruthy();
  expect(view.getByRole('button', { name: '赞', pressed: true })).toBeTruthy();
  await act(async () => { fireEvent.click(dislike); });
  expect(save).toHaveBeenCalledTimes(2);
  expect(view.queryByRole('alert')).toBeNull();
});

it('剪贴板拒绝访问时不显示成功，空回答只提供允许的重试操作', async () => {
  vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockRejectedValue(new Error()) } });
  const retry = vi.fn();
  const view = render(<ChatContentProvider value={{ locale: 'en' }}>
    <ConversationActions role="assistant" text="answer" />
  </ChatContentProvider>);
  fireEvent.click(view.getByRole('button', { name: 'Copy' }));
  expect((await view.findByRole('alert')).textContent).toMatch(/copy/i);
  expect(view.queryByRole('button', { name: 'Copied' })).toBeNull();
  view.rerender(<ConversationActions role="assistant" text="" onRetry={retry} />);
  expect(view.getAllByRole('button')).toHaveLength(1);
  fireEvent.click(view.getByRole('button', { name: '重试' }));
  expect(retry).toHaveBeenCalledOnce();
});

it('编辑问题不提交输入法候选词、换行和超长文字，取消不发送', async () => {
  const onCancel = vi.fn();
  const onSubmit = vi.fn().mockResolvedValue(true);
  const closeDrawer = vi.fn();
  const view = render(<div onKeyDown={event => { if (event.key === 'Escape') closeDrawer(); }}>
    <ConversationEdit text="原文" onSubmit={onSubmit} onCancel={onCancel} userTextLimit={3} />
  </div>);
  const input = view.getByRole('textbox');
  fireEvent.change(input, { target: { value: '超过长度' } });
  fireEvent.click(view.getByRole('button', { name: '保存并发送' }));
  fireEvent.change(input, { target: { value: '主机🔎' } });
  fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
  fireEvent.keyDown(input, { key: 'Escape', isComposing: true });
  fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
  expect(onSubmit).not.toHaveBeenCalled();
  expect(onCancel).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: 'Escape' });
  expect(onCancel).toHaveBeenCalledOnce();
  expect(closeDrawer).not.toHaveBeenCalled();
  expect(onSubmit).not.toHaveBeenCalled();
});

it('编辑提交失败保留修改的内容，重试只发送修改后的问题', async () => {
  const onCancel = vi.fn();
  const onSubmit = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
  const view = render(<ConversationEdit text="原文" onSubmit={onSubmit} onCancel={onCancel} />);
  fireEvent.change(view.getByRole('textbox'), { target: { value: '新问题' } });
  fireEvent.keyDown(view.getByRole('textbox'), { key: 'Enter' });
  expect(await view.findByRole('alert')).toBeTruthy();
  expect(view.getByDisplayValue('新问题')).toBeTruthy();
  await act(async () => { fireEvent.click(view.getByRole('button', { name: '保存并发送' })); });
  expect(onSubmit.mock.calls).toEqual([['新问题'], ['新问题']]);
  expect(onCancel).not.toHaveBeenCalled();
});
