// @vitest-environment jsdom
import React from 'react';
import { act, cleanup, fireEvent, render, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ConversationComposer, ConversationCursor, pendingMessages, turnReceipts, useConversationRun, type ConversationPage, type ConversationRun } from '@bk-lite/chat-content/ui';
import { replayChatContent } from '@bk-lite/chat-content/events';
import CustomChatSSE from '..';

vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));
vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'fixture' }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener() {}, removeListener() {} }));
});
afterEach(() => { cleanup(); sessionStorage.clear(); vi.unstubAllGlobals(); });

const turn = (id: string, status: ConversationRun['status']): ConversationRun => ({
  id, status, version: 2, execution_id: 'job-' + id, client_id: 'input-' + id, message: '消息' + id, created_at: Date.now(),
});
const state = (data: Partial<ConversationPage> = {}): ConversationPage => ({
  runs: [], events: [], session_id: 'thread', has_more: false, paused: false, instructions: [], ...data,
});
const ok = (data: ConversationPage) => Response.json({ result: true, data });

it('分段恢复跳过已保存的历史答案和重复帧，最后一页才结束旧轮次并切到新轮次', () => {
  const events: string[] = [];
  const observer = {
    hasAnswer: (run: ConversationRun) => run.assistant_message_id === 17,
    onStart: (run: ConversationRun) => events.push('start ' + run.id),
    onEvent: (event: Record<string, unknown>, restoring: boolean) => events.push((restoring ? 'restore ' : 'live ') + event.delta),
    onEnd: (run: ConversationRun) => events.push('end ' + run.id),
  };
  const cursor = new ConversationCursor();
  const runs = [{ ...turn('a', 'completed'), assistant_message_id: 17 }, turn('b', 'completed'), turn('c', 'running')];
  const first = { seq: 10, run_id: 'b', event: { delta: '1' } };
  cursor.apply(state({ runs, has_more: true, events: [{ seq: 2, run_id: 'a', event: { delta: '0' } }, first] }), observer);
  expect(events).toEqual(['start b', 'restore 1']);
  cursor.apply(state({ runs, events: [first, { seq: 12, run_id: 'b', event: { delta: '2' } }] }), observer);
  cursor.apply(state({ runs: [turn('c', 'stopped')], events: [{ seq: 16, run_id: 'c', event: { delta: '3' } }] }), observer);
  expect(events).toEqual(['start b', 'restore 1', 'restore 2', 'end b', 'start c', 'live 3', 'end c']);
  expect(cursor.after).toBe(16);
});

it('平台在运行中投递指令、编辑队列、停止，恢复后未读指令只由用户决定发送', async () => {
  const running = turn('a', 'running');
  const queued = turn('b', 'queued');
  const unread = { id: 's', client_id: 'input-s', run_id: 'a', message: '限定区域', status: 'unread' as const };
  const commands: Record<string, unknown>[] = [];
  const post = vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    commands.push(body);
    return ok(body.action === 'stop'
      ? state({ runs: [turn('a', 'stopped'), queued], paused: true, instructions: [unread] })
      : state({ runs: [running, queued], events: [{ run_id: 'a', seq: 11, event: { type: 'RUN_STARTED' } }] }));
  });
  vi.stubGlobal('fetch', post);
  const event = vi.fn();
  const view = renderHook(() => useConversationRun({
    endpoint: { url: '/runs', entry: 'platform', sessionId: 'thread', targetId: 9 },
    unavailable: '未连接', onStart: vi.fn(), onEnd: vi.fn(), onEvent: event,
  }));
  await waitFor(() => expect(view.result.current.ready).toBe(true));
  await act(async () => { await view.result.current.steer('限定区域'); });
  await act(async () => { view.result.current.queue.onEdit('b', '仅看本周'); });
  await act(async () => { view.result.current.stop(); });
  expect(commands.map(item => item.action)).toEqual(['state', 'steer', 'edit', 'stop']);
  expect(commands[1]).toMatchObject({ run_id: 'a', message: '限定区域', entry: 'platform', target_id: 9, session_id: 'thread', after: 11 });
  expect(commands[2]).toMatchObject({ run_id: 'b', version: 2, message: '仅看本周' });
  expect(commands[3]).toMatchObject({ run_id: 'a' });
  expect(event).toHaveBeenCalledOnce();
  expect(view.result.current.queue.paused).toBe(true);
  expect(view.result.current.queue.pending.map(item => item.state)).toEqual(['unread', 'queued']);
  await act(async () => { await view.result.current.submit({ message: '限定区域' }, 's'); });
  expect(commands[4]).toMatchObject({ action: 'submit', instruction_id: 's', payload: { message: '限定区域' } });
});

it('测试窗口恢复后台会话和流式正文，排队携带当时配置且提交后清空草稿', async () => {
  const onSession = vi.fn();
  const active = turn('a', 'running');
  const commands: Record<string, unknown>[] = [];
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    commands.push(body);
    return ok(state({
      runs: body.action === 'submit' ? [active, turn('b', 'queued')] : [active],
      events: [
        { seq: 1, run_id: 'a', event: { type: 'RUN_STARTED' } },
        { seq: 2, run_id: 'a', event: { type: 'TEXT_MESSAGE_START', messageId: 'answer' } },
        { seq: 3, run_id: 'a', event: { type: 'TEXT_MESSAGE_CONTENT', delta: '正在检查服务', messageId: 'answer' } },
      ],
    }));
  }));
  const view = render(<CustomChatSSE
    testConversation={{ skillId: 6, sessionId: 'new', onSession }}
    showHeader={false} requirePermission={false} conversationHistoryEnabled={false}
    handleSendMessage={async text => ({ url: '/legacy', payload: { user_message: text, llm_model: 31 } })}
  />);
  expect(await view.findByText('正在检查服务')).toBeTruthy();
  expect(onSession).toHaveBeenCalledWith('thread');
  expect(commands[0]).toMatchObject({ action: 'state', entry: 'test', session_id: '', target_id: 6 });
  const input = view.getByRole('textbox');
  fireEvent.change(input, { target: { value: '下一项' } });
  fireEvent.keyDown(input, { key: 'Enter', metaKey: true });
  expect(await view.findByText('消息b')).toBeTruthy();
  expect(commands.find(item => item.action === 'submit')).toMatchObject({
    session_id: 'thread', after: 3, payload: { user_message: '下一项', llm_model: 31 },
  });
  expect((input as HTMLTextAreaElement).value).toBe('');
  expect(view.getAllByText('正在检查服务')).toHaveLength(1);
});

it.each([['approve', 'user', 'approved'], ['reject', 'user', 'rejected'], ['skip', 'timeout', 'timeout']])(
  '审批回放按工具调用更新 %s 结果，避免重复审批', (decision, source, status) => {
    const result = replayChatContent([
      { type: 'CUSTOM', name: 'approval_request', value: { tool_call_id: 'a' } },
      { type: 'CUSTOM', name: 'approval_request', value: { tool_call_id: 'b' } },
      { type: 'CUSTOM', name: 'approval_result', value: { tool_call_id: 'b', decision, source } },
    ]);
    expect(result.approvalRequests?.map(request => request.status)).toEqual(['pending', status]);
  },
);

it('读状态遇到临时服务错误后自动恢复，卸载只取消订阅', async () => {
  vi.useFakeTimers();
  try {
    const post = vi.fn()
      .mockResolvedValueOnce(Response.json({ result: false }, { status: 503 }))
      .mockResolvedValueOnce(ok(state({ runs: [turn('r', 'running')] })));
    vi.stubGlobal('fetch', post);
    const start = vi.fn();
    const view = renderHook(() => useConversationRun({
      endpoint: { url: '/runs', entry: 'platform', sessionId: 'thread', targetId: 9 },
      unavailable: '暂时未连接', onStart: start, onEnd: vi.fn(), onEvent: vi.fn(),
    }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(view.result.current.error).toBe('暂时未连接');
    expect(view.result.current.ready).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(view.result.current.error).toBe('');
    expect(view.result.current.ready).toBe(true);
    expect(start).toHaveBeenCalledOnce();
    view.unmount();
    await vi.advanceTimersByTimeAsync(2000);
    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls.map(([, init]) => JSON.parse(init.body).action)).toEqual(['state', 'state']);
  } finally {
    vi.useRealTimers();
  }
});

it('无输出时停止的轮次按队列调整后的顺序恢复，历史和实时消息关联相同的已读追加指令', () => {
  const stopped = { ...turn('a', 'stopped'), user_message_id: 71, created_at: 2 };
  const current = { ...turn('b', 'running'), created_at: 1 };
  const page = state({
    runs: [stopped, current],
    instructions: [{ id: 's', run_id: 'a', client_id: 'x', message: '范围', status: 'read' }],
    events: [{ seq: 8, run_id: 'b', event: { type: 'RUN_STARTED' } }],
  });
  const events: string[] = [];
  const cursor = new ConversationCursor();
  const observer = {
    onStart: (run: ConversationRun) => events.push('start ' + run.id),
    onEnd: (run: ConversationRun) => events.push('end ' + run.id),
    onEvent: () => events.push('frame'),
  };
  cursor.apply(page, observer);
  cursor.apply(page, observer);
  expect(events).toEqual(['start a', 'end a', 'start b', 'frame']);
  const receipts = turnReceipts(page);
  expect(receipts.get('71')).toBe(receipts.get('input-a'));
  expect(receipts.get('71')).toMatchObject({ status: 'stopped', read: [{ message: '范围' }] });
});

it('空闲时首条消息直接进入对话，执行器接手时不会重复显示或提前结束', () => {
  const cursor = new ConversationCursor();
  const observer = { onStart: vi.fn(), onEvent: vi.fn(), onEnd: vi.fn() };
  const first = turn('a', 'queued');
  const next = turn('b', 'queued');
  const page = state({ runs: [first] });
  cursor.apply(page, observer);
  expect(pendingMessages(page)).toEqual([]);
  expect(observer.onStart).toHaveBeenCalledWith(first);
  const follow = state({ runs: [first, next] });
  cursor.apply(follow, observer);
  expect(pendingMessages(follow).map(x => x.id)).toEqual(['b']);
  cursor.apply(state({ runs: [turn('a', 'running'), next], events: [{ seq: 1, run_id: 'a', event: { type: 'RUN_STARTED' } }] }), observer);
  expect(observer.onStart).toHaveBeenCalledOnce();
  expect(observer.onEvent).toHaveBeenCalledOnce();
  expect(observer.onEnd).not.toHaveBeenCalled();
  cursor.apply(state({ runs: [turn('a', 'completed'), next] }), observer);
  expect(observer.onEnd).toHaveBeenCalledOnce();
  expect(observer.onStart).toHaveBeenLastCalledWith(next);
});

it('暂停或等待确认时保留排队项目，优先回复先于原队列出现在正文', () => {
  const queued = turn('q', 'queued');
  const reply = { ...turn('response', 'queued'), priority: true };
  const observer = { onStart: vi.fn(), onEvent: vi.fn(), onEnd: vi.fn() };
  const cursor = new ConversationCursor();
  for (const page of [state({ runs: [queued], paused: true }), state({ runs: [queued, turn('w', 'waiting')] })]) {
    cursor.apply(page, observer);
    expect(pendingMessages(page).map(x => x.id)).toEqual(['q']);
    expect(observer.onStart).not.toHaveBeenCalled();
  }
  const page = state({ runs: [queued, reply] });
  cursor.apply(page, observer);
  expect(observer.onStart).toHaveBeenCalledWith(reply);
  expect(pendingMessages(page).map(x => x.id)).toEqual(['q']);
});

it('分支操作不把新会话的事件写入来源，重试复用目标会话，切换后从头回放', async () => {
  const source = turn('source', 'completed');
  const commands: Record<string, unknown>[] = [];
  const onStart = vi.fn();
  const onSession = vi.fn();
  let failFirst = true;
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    commands.push(body);
    const target = body.fork_session_id || body.session_id || 'thread';
    if (body.action === 'fork' && failFirst) {
      failFirst = false;
      return Response.json({}, { status: 503 });
    }
    const item = target === 'thread' ? source : turn('branch', 'completed');
    return ok(state({
      session_id: target, runs: [item], events: [{ seq: 9, run_id: item.id, event: { type: 'RUN_STARTED' } }],
    }));
  }));
  const view = renderHook(() => useConversationRun({
    endpoint: { url: '/runs', entry: 'test', sessionId: 'initial', targetId: 6 },
    unavailable: '未连接', onStart, onEnd: vi.fn(), onEvent: vi.fn(), onSession,
  }));
  await waitFor(() => expect(view.result.current.ready).toBe(true));
  const branch = () => view.result.current.fork('input-source', 'user', { user_message: 'edited' });
  await act(async () => { expect(await branch()).toBeUndefined(); });
  await act(async () => {
    const result = await branch();
    expect(result?.session_id).toBe(commands[1].fork_session_id);
  });
  expect(commands[1]).toEqual(commands[2]);
  expect(commands[1]).toMatchObject({ action: 'fork', session_id: 'thread', role: 'user', message_id: 'input-source', after: 0 });
  expect(onStart).toHaveBeenCalledOnce();
  expect(view.result.current.turnFor('input-source')?.id).toBe('source');
  act(() => view.result.current.openSession(String(commands[1].fork_session_id)));
  await waitFor(() => expect(onSession).toHaveBeenLastCalledWith(commands[1].fork_session_id));
  expect(onStart.mock.calls.map(([run]) => run.id)).toEqual(['source', 'branch']);
  expect(commands.at(-1)).toMatchObject({ action: 'state', session_id: commands[1].fork_session_id, after: 0 });
});

it('测试回答的评价按回执更新，不能给无关消息投票', async () => {
  const saved = { ...turn('answer', 'completed'), assistant_message_id: 71 };
  const post = vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    return ok(state({ runs: [{ ...saved, feedback: body.feedback ?? null }] }));
  });
  vi.stubGlobal('fetch', post);
  const view = renderHook(() => useConversationRun({
    endpoint: { url: '/runs', entry: 'test', sessionId: 'new', targetId: 4 },
    unavailable: '未连接', onStart: vi.fn(), onEnd: vi.fn(), onEvent: vi.fn(),
  }));
  await waitFor(() => expect(view.result.current.ready).toBe(true));
  await act(async () => { await view.result.current.feedback('answer', 'like'); });
  expect(view.result.current.turnFor('71')?.feedback).toBe('like');
  await act(async () => { await view.result.current.feedback('answer', null); });
  expect(view.result.current.turnFor('answer')?.feedback).toBeNull();
  expect(view.result.current.turnFor('missing')).toBeUndefined();
});

it('测试窗口只给最后的问题编辑入口，编辑发送到独立会话，原消息没有删除和重新生成', async () => {
  const commands: Record<string, unknown>[] = [];
  const onSession = vi.fn();
  let branch = '';
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    commands.push(body);
    if (body.action === 'fork') branch = body.fork_session_id;
    const selected = branch && [body.session_id, body.fork_session_id].includes(branch);
    const runs = (selected ? ['a', 'c'] : ['a', 'b']).map(id => ({ ...turn(id, 'completed'), can_replay: true,
      attachments: id === 'b' ? [{ id: 7, name: '附件.txt', size: 7, mime: 'text/plain', status: 'ready' }] : [], }));
    return ok(state({
      session_id: selected ? branch : 'thread', runs,
      events: runs.map(({ id }, index) => ({ seq: index + 1, run_id: id, event: { type: 'TEXT_MESSAGE_CONTENT', delta: '回答' + id, messageId: id } })),
    }));
  }));
  const view = render(<CustomChatSSE
    testConversation={{ skillId: 6, sessionId: 'new', onSession }}
    showHeader={false} requirePermission={false} conversationHistoryEnabled={false}
    handleSendMessage={async text => ({ url: '/legacy', payload: { user_message: text, llm_model: 31 } })}
  />);
  await view.findByText('消息b');
  const rows = view.container.querySelectorAll('[data-conversation-message]');
  const labels = (index: number) => Array.from(rows[index].querySelectorAll('.bk-message-actions button'), b => b.getAttribute('aria-label'));
  expect(labels(0)).toEqual(['复制', '从此处创建分支']);
  expect(labels(2)).toEqual(['复制', '编辑']);
  expect(labels(3)).toEqual(['复制', '赞', '踩', '从此处创建分支']);
  fireEvent.click(view.getByLabelText('编辑'));
  const editor = view.getByRole('textbox', { name: '编辑' });
  expect(view.getByText('附件.txt')).toBeTruthy();
  fireEvent.change(editor, { target: { value: '消息c' } });
  fireEvent.keyDown(editor, { key: 'Enter' });
  await waitFor(() => expect(view.container.querySelectorAll('.bk-conversation-user')[1]?.textContent).toContain('消息c'));
  expect(view.queryByText('消息b')).toBeNull();
  expect(onSession).toHaveBeenLastCalledWith(branch);
  expect(commands.find(c => c.action === 'fork')).toMatchObject({
    session_id: 'thread', role: 'user', message_id: 'input-b', payload: { user_message: '消息c', llm_model: 31 },
  });
});

it('测试窗口刷新只恢复仍可访问的选中会话，避免回放其他分支', async () => {
  const sessions = [{ session_id: 'latest', title: '最新' }, { session_id: 'selected', title: '已选' }];
  const received: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    const id = body.session_id || 'latest';
    received.push(id);
    return ok(state({
      session_id: id, sessions, runs: [turn(id, 'completed')],
      events: [{ seq: 1, run_id: id, event: { type: 'TEXT_MESSAGE_CONTENT', delta: '回答' + id, messageId: id } }],
    }));
  }));
  const mount = () => render(<CustomChatSSE
    testConversation={{ skillId: 101, sessionId: 'new', onSession: vi.fn() }}
    showHeader={false} requirePermission={false} conversationHistoryEnabled={false}
    handleSendMessage={async () => null}
  />);
  sessionStorage.setItem('opspilot:test-session:101', 'selected');
  const first = mount();
  expect(await first.findByText('消息selected')).toBeTruthy();
  expect(first.queryByText('消息latest')).toBeNull();
  first.unmount();
  sessions.pop();
  const second = mount();
  expect(await second.findByText('消息latest')).toBeTruthy();
  expect(received.filter(id => id === 'selected')).toHaveLength(1);
  expect(sessionStorage.getItem('opspilot:test-session:101')).toBe('latest');
});

it('内联展示的已读指令不再重复出现在队列或旧回执，未读指令仍可处理', () => {
  const read = { id: 'read', run_id: 'a', client_id: 'x', message: '只看异常项', status: 'read' as const, inline: true };
  const instructions = [read, { ...read, id: 'new', status: 'unread' as const, inline: false }];
  const page = state({ runs: [turn('a', 'running')], instructions });
  expect(pendingMessages(page).map(item => item.id)).toEqual(['new']);
  expect(turnReceipts(state({ runs: [turn('a', 'completed')], instructions })).get('input-a')?.read).toEqual([]);
});

it('排队项按服务端顺序移动，转引导绑定活动轮次，跨上下文禁用并可展开原因', async () => {
  const commands: Record<string, unknown>[] = [];
  const active = turn('a', 'running');
  const first = { ...turn('q', 'queued'), can_steer: false, message: '  原样保留\n  主机 B' };
  const second = { ...turn('p', 'queued'), can_steer: true };
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const command = JSON.parse(String(init.body));
    commands.push(command);
    return ok(state({ runs: command.action === 'move' ? [active, { ...second, version: 3 }, first] : [active, first, second] }));
  }));
  const Screen = () => {
    const run = useConversationRun({
      endpoint: { url: '/runs', entry: 'platform', sessionId: 'thread', targetId: 9 },
      unavailable: '未连接', onStart: vi.fn(), onEnd: vi.fn(), onEvent: vi.fn(),
    });
    return <ConversationComposer {...run.queue} value="草稿" onChange={vi.fn()} onSubmit={vi.fn()} loading />;
  };
  const view = render(<Screen />);
  const preview = await view.findByRole('button', { name: '原样保留 主机 B' });
  const blocked = view.getAllByRole('button', { name: '引导当前运行' })[0] as HTMLButtonElement;
  expect(blocked.disabled).toBe(true);
  fireEvent.click(blocked);
  fireEvent.click(preview);
  expect(view.getByText(/页面或配置不同/).closest('[hidden]')).toBeNull();
  expect(document.getElementById(preview.getAttribute('aria-controls')!)?.textContent).toContain(first.message);
  fireEvent.keyDown(preview, { key: 'Escape' });
  expect(document.activeElement).toBe(preview);
  expect(preview.getAttribute('aria-expanded')).toBe('false');
  await act(async () => { fireEvent.click(view.getByRole('button', { name: '上移' })); });
  expect(commands[1]).toMatchObject({ action: 'move', run_id: 'p', version: 2, direction: 'up', neighbor_id: 'q' });
  expect(view.getAllByTitle('预览消息')[0].textContent).toBe(second.message);
  await act(async () => { fireEvent.click(view.getAllByRole('button', { name: '引导当前运行' })[0]); });
  expect(commands[2]).toMatchObject({ action: 'promote', run_id: 'p', version: 3, active_id: 'a' });
  expect(view.getByDisplayValue('草稿')).toBeTruthy();
});

it('编辑队列时防止重复保存，失败保留草稿，成功才关闭并返回焦点', async () => {
  let resolve!: (result: boolean) => void;
  const save = vi.fn().mockReturnValueOnce(new Promise<boolean>(done => { resolve = done; })).mockResolvedValue(true);
  const escape = vi.fn();
  const view = render(<div onKeyDown={event => { if (event.key === 'Escape') escape(); }}>
    <ConversationComposer value="草稿" onChange={vi.fn()} onSubmit={vi.fn()} onEdit={save}
      pending={[{ id: 'q', text: '排队问题', state: 'queued', version: 1 }]} />
  </div>);
  fireEvent.click(view.getByRole('button', { name: '编辑' }));
  const input = view.getByRole('textbox', { name: '编辑' });
  fireEvent.change(input, { target: { value: '修改后' } });
  fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
  fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
  expect(save).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: 'Enter' });
  fireEvent.keyDown(input, { key: 'Enter' });
  fireEvent.keyDown(input, { key: 'Escape' });
  expect(escape).not.toHaveBeenCalled();
  expect(save).toHaveBeenCalledOnce();
  await act(async () => { resolve(false); });
  expect(view.getByRole('alert')).toBeTruthy();
  expect(view.getByDisplayValue('修改后')).toBe(input);
  await act(async () => { fireEvent.keyDown(input, { key: 'Enter' }); });
  expect(view.queryByRole('textbox', { name: '编辑' })).toBeNull();
  expect(document.activeElement).toBe(view.getByRole('button', { name: '编辑' }));
  expect(view.getByDisplayValue('草稿')).toBeTruthy();
});

it('上下键浏览已发送问题和引导，保留原草稿，不覆盖跨会话草稿或输入法选词', async () => {
  const runs = [turn('a', 'completed'), turn('b', 'running'), turn('c', 'queued'), turn('d', 'cancelled')];
  const instructions = [{ id: 's', client_id: 'i', run_id: 'b', message: '仅查测试机', status: 'read' as const, inline: true }];
  vi.stubGlobal('fetch', vi.fn(async () => ok(state({ runs, instructions }))));
  const view = renderHook(() => useConversationRun({
    endpoint: { url: '/runs', entry: 'test', sessionId: 'new', targetId: 9 },
    unavailable: '未连接', onStart: vi.fn(), onEnd: vi.fn(), onEvent: vi.fn(),
  }));
  await waitFor(() => expect(view.result.current.ready).toBe(true));
  const escape = vi.fn();
  const submit = vi.fn();
  const Screen = ({ session }: { session: string }) => {
    const [value, change] = React.useState('草稿');
    return <div onKeyDown={event => { if (event.key === 'Escape') escape(); }}>
      <ConversationComposer {...view.result.current.queue} historySession={session} value={value} onChange={change} onSubmit={submit} />
    </div>;
  };
  const composer = render(<Screen session="first" />);
  const input = composer.getByRole('textbox') as HTMLTextAreaElement;
  fireEvent.keyDown(input, { key: 'ArrowUp', isComposing: true });
  expect(input.value).toBe('草稿');
  const key = (key: string) => fireEvent.keyDown(input, { key });
  key('ArrowUp');
  expect(input.value).toBe('仅查测试机');
  key('ArrowUp');
  expect(input.value).toBe('消息b');
  key('ArrowDown');
  key('ArrowDown');
  expect(input.value).toBe('草稿');
  key('ArrowUp');
  key('Escape');
  expect(escape).not.toHaveBeenCalled();
  expect(input.value).toBe('草稿');
  key('ArrowUp');
  composer.rerender(<Screen session="second" />);
  key('ArrowDown');
  expect(input.value).toBe('仅查测试机');
  fireEvent.change(input, { target: { value: '第一行\n第二行' } });
  key('ArrowUp');
  expect(input.value).toBe('第一行\n第二行');
  expect(submit).not.toHaveBeenCalled();
});

it('历史报告只重试原任务的文件，更新下载卡和文件栏，不重复发起分析', async () => {
  const requests: Record<string, unknown>[] = [];
  const item = turn('a', 'completed');
  const base = { file_type: 'docx' as const, expires_at: Date.now() + 86400000, partial: true };
  const file = { filename: '磁盘报告.docx', file_url: '/api/proxy/report/download/', attachment_asset_id: 42 };
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    requests.push(body);
    return ok(state({
      runs: [{ ...item, file_delivery: body.action === 'retry_file'
        ? { ...base, ...file, status: 'ready', can_retry: false }
        : { ...base, status: 'failed', can_retry: true } }],
      events: body.after ? [] : [
        { seq: 1, run_id: 'a', event: { type: 'RUN_STARTED' } },
        { seq: 2, run_id: 'a', event: { type: 'TEXT_MESSAGE_START', messageId: 'answer' } },
        { seq: 3, run_id: 'a', event: { type: 'TEXT_MESSAGE_CONTENT', delta: '范围已核对', messageId: 'answer' } },
        { seq: 4, run_id: 'a', event: { type: 'RUN_FINISHED' } },
      ],
    }));
  }));
  const view = render(<CustomChatSSE
    testConversation={{ skillId: 6, sessionId: 'thread', onSession: vi.fn() }}
    showHeader={false} requirePermission={false} conversationHistoryEnabled={false}
    handleSendMessage={vi.fn()}
  />);
  fireEvent.click(await view.findByRole('button', { name: /重新生成 Word/ }));
  await waitFor(() => expect(view.getAllByText(file.filename)).toHaveLength(2));
  expect(requests.map(item => item.action)).toEqual(['state', 'retry_file']);
  expect(requests[1]).toMatchObject({ run_id: 'a', version: 2, after: 4 });
  expect(view.queryByRole('button', { name: /重新生成 Word/ })).toBeNull();
  expect(view.getByText(/部分完成/)).toBeTruthy();
});

it('常驻页面只更新临期的文件链接，旧签名不会触发连续轮询，保留期结束后隐藏下载', async () => {
  vi.useFakeTimers();
  try {
    const day = 86400000;
    const now = Date.now();
    const requests: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
      requests.push(JSON.parse(String(init.body)).action);
      return ok(state({ runs: [{ ...turn('a', 'completed'), assistant_message_id: 17, file_delivery: {
        status: 'ready', file_type: 'docx', filename: '报告.docx', attachment_asset_id: 11, can_retry: false,
        expires_at: now + 3 * day, url_expires_at: now + day,
        file_url: requests.length === 1 ? '/api/proxy/initial/' : '/api/proxy/refreshed/',
      } }] }));
    }));
    const view = renderHook(() => useConversationRun({
      endpoint: { url: '/runs', entry: 'platform', sessionId: 'thread', targetId: 9 },
      unavailable: '未连接', onStart: vi.fn(), onEnd: vi.fn(), onEvent: vi.fn(),
    }));
    const delivery = () => view.result.current.turnFor('17')?.file_delivery;
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(delivery()?.file_url).toBe('/api/proxy/initial/');
    await act(async () => { await vi.advanceTimersByTimeAsync(day); });
    expect(delivery()?.file_url).toBe('/api/proxy/refreshed/');
    await act(async () => { await vi.advanceTimersByTimeAsync(2 * day); });
    expect(delivery()?.file_url).toBeUndefined();
    expect(delivery()?.status).toBe('expired');
    expect(requests).toEqual(['state', 'state']);
  } finally {
    vi.useRealTimers();
  }
});
