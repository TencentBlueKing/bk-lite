// @vitest-environment jsdom
import React from 'react';
import { act, cleanup, fireEvent, render, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { replayChatContent } from '@bk-lite/chat-content/events';
import CustomChatSSE, { isNearChatBottom } from '..';
import { processHistoryMessageWithExtras } from '../historyMessageProcessor';
import { buildChoiceReplyPayload } from '../userChoiceOptions';
import type { CustomChatMessage } from '@/app/opspilot/types/global';

vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));
vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'fixture' }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));

beforeEach(() => {
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener() {}, removeListener() {} }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const cards = ['old', 'active'].map(choice_id => replayChatContent([{
  type: 'CUSTOM', name: 'user_choice_request', value: { choice_id, title: choice_id, options: ['确认执行', '取消'] },
}]).userChoiceRequests![0]);
const history: CustomChatMessage[] = [{
  role: 'bot', id: 'row', content: '', userChoiceRequests: cards,
  plannedExecutionSteps: [{ step_index: 1, total_steps: 1, objective: '核对范围', status: 'waiting', toolCallIds: [] }],
}];
const props = { initialMessages: history, showHeader: false, requirePermission: false, conversationHistoryEnabled: false };

it('技能对话只续接最后一张真实卡，发送失败后允许再次点选或手输', async () => {
  const post = vi.fn().mockResolvedValue(new Response(null, { status: 503 }));
  vi.stubGlobal('fetch', post);
  const send = vi.fn(async (_text: string, _history?: unknown[], msg?: CustomChatMessage) => ({
    url: '/fixture', payload: { content: msg?.content, choice: msg?.choiceId, option: msg?.choiceOption, reply: msg?.replyToChoiceId },
  }));
  const view = render(<CustomChatSSE {...props} handleSendMessage={send} />);
  const confirm = () => view.getByRole('button', { name: '确认执行' });
  const plan = view.getByRole('button', { name: /^执行计划.*待确认/ });
  expect(plan.getAttribute('aria-expanded')).toBe('true');
  fireEvent.click(plan);
  expect(plan.getAttribute('aria-expanded')).toBe('false');
  expect(document.getElementById(plan.getAttribute('aria-controls')!)?.contains(confirm())).toBe(false);
  fireEvent.click(confirm());
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ content: '确认执行', choice: 'active', option: '确认执行' });
  await waitFor(() => expect(confirm().hasAttribute('disabled')).toBe(false));
  fireEvent.change(view.getByPlaceholderText('回复上面的问题...'), { target: { value: '不管了' } });
  fireEvent.click(view.getByRole('button', { name: '发送消息' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(JSON.parse(post.mock.calls[1][1].body)).toEqual({ content: '不管了', reply: 'active' });
  await waitFor(() => expect(confirm().hasAttribute('disabled')).toBe(false));
  fireEvent.change(view.getByPlaceholderText('输入你的回答...'), { target: { value: '二' } });
  fireEvent.keyDown(view.getByPlaceholderText('输入你的回答...'), { key: 'Enter', code: 'Enter', keyCode: 13 });
  await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
  expect(JSON.parse(post.mock.calls[2][1].body)).toEqual({ content: '二', reply: 'active' });
});

it.each([
  ['确认选择', {
    user_message: '节点 A, 节点 B',
    choice_option: '节点 A (node_mgmt:node-a)',
    choice_options: ['节点 A (node_mgmt:node-a)', '节点 B (node_mgmt:node-b)'],
  }],
  ['取消', { user_message: '取消', choice_option: '取消' }],
  ['指定其他主机', { user_message: '指定其他主机', choice_option: '指定其他主机' }],
])('作业目标卡通过「%s」发送选中的目标或独立操作', async (action, expected) => {
  const requests = replayChatContent([{
    type: 'CUSTOM',
    name: 'user_choice_request',
    value: {
      choice_id: 'targets',
      title: '请选择本次作业的执行目标。',
      purpose: 'job_target',
      multiple: true,
      options: [
        { key: '节点 A (node_mgmt:node-a)', label: '节点 A' },
        { key: '节点 B (node_mgmt:node-b)', label: '节点 B' },
        '指定其他主机',
        '取消',
      ],
    },
  }]).userChoiceRequests;
  const post = vi.fn().mockResolvedValue(new Response('data: [DONE]\n\n'));
  vi.stubGlobal('fetch', post);
  const view = render(<CustomChatSSE
    {...props}
    initialMessages={[{ role: 'bot', id: 'target-message', content: '', userChoiceRequests: requests }]}
    handleSendMessage={async (content, _history, message) => ({
      url: '/fixture',
      payload: { user_message: content, ...buildChoiceReplyPayload(message) },
    })}
  />);
  expect(view.container.textContent).not.toContain('node_mgmt');
  fireEvent.click(view.getByRole('button', { name: '节点 A', pressed: false }));
  fireEvent.click(view.getByRole('button', { name: '节点 B', pressed: false }));
  expect(view.getByRole('button', { name: '节点 A', pressed: true })).toBeTruthy();
  expect(view.getByRole('button', { name: '节点 B', pressed: true })).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(view.getByRole('button', { name: action, exact: true }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(JSON.parse(post.mock.calls[0][1].body)).toEqual({ choice_id: 'targets', ...expected });
  if (action === '确认选择') {
    expect(await view.findByText('节点 A, 节点 B')).toBeTruthy();
    expect(view.container.textContent).not.toContain('node_mgmt');
  }
});

it('确认请求进行中仍是按钮，不会收成纯文字', async () => {
  let release: (response: Response) => void = () => {};
  const post = vi.fn(() => new Promise<Response>((resolve) => {
    release = resolve;
  }));
  vi.stubGlobal('fetch', post);
  const send = vi.fn(async () => ({ url: '/fixture', payload: {} }));
  const view = render(<CustomChatSSE {...props} handleSendMessage={send} />);
  fireEvent.click(view.getByRole('button', { name: '确认执行' }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  await waitFor(() => expect(view.getByRole('button', { name: '确认执行' }).hasAttribute('disabled')).toBe(true));
  release(new Response(null, { status: 503 }));
  await waitFor(() => expect(view.getByRole('button', { name: '确认执行' }).hasAttribute('disabled')).toBe(false));
});

it('离开底部后不再跟着输出滚动', () => {
  expect(isNearChatBottom({ scrollTop: 900, scrollHeight: 1000, clientHeight: 100 })).toBe(true);
  expect(isNearChatBottom({ scrollTop: 400, scrollHeight: 1000, clientHeight: 100 })).toBe(false);
});

it('只读技能历史无法操作待确认问题', () => {
  const view = render(<CustomChatSSE {...props} mode="display" />);
  expect(view.queryAllByRole('button', { name: '确认执行' })).toHaveLength(0);
});

it.each([false, true])('重开历史时同一个目标选择只显示一次（已回答 %s）', (answered) => {
  const title = '请选择本次作业的执行目标。';
  const option = '默认容器节点';
  const processed = processHistoryMessageWithExtras(JSON.stringify([
    { type: 'CUSTOM', name: 'user_choice_request', value: { choice_id: 'target', title, options: [option, '取消'] } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: `已找到一个可用节点。\n\n${title}\n\n1. ${option}\n2. 取消` },
    { type: 'RUN_FINISHED' },
  ]), 'assistant');
  const initialMessages: CustomChatMessage[] = [{ ...processed, id: 'question', role: 'bot' }];
  if (answered) initialMessages.push({ id: 'answer', role: 'user', content: option });
  const view = render(<CustomChatSSE {...props} initialMessages={initialMessages} />);

  expect(view.getAllByText(title)).toHaveLength(1);
  const target = view.getByRole('button', { name: option });
  expect(target.closest('[data-chat-confirmation-id]')?.getAttribute('data-chat-confirmation-id')).toBe('target');
  expect(target.hasAttribute('disabled')).toBe(answered);
  expect(view.getByText('已找到一个可用节点。')).toBeTruthy();
});

it('纯文本历史仍能还原选择卡', () => {
  const title = '请选择检查范围。';
  const processed = processHistoryMessageWithExtras(`${title}\n\n1. 仅本机\n2. 全部节点`, 'assistant');
  const initialMessages: CustomChatMessage[] = [
    { ...processed, id: 'legacy', role: 'bot' },
    { id: 'answer', role: 'user', content: '仅本机' },
  ];
  const view = render(<CustomChatSSE {...props} initialMessages={initialMessages} />);

  expect(view.getAllByText(title)).toHaveLength(1);
  expect(view.getByRole('button', { name: '仅本机' }).hasAttribute('disabled')).toBe(true);
});

it('重开作业确认历史时可展开全部主机，脚本只显示一次', () => {
  const title = '待确认作业：检查运行时间\n已选目标：节点 A 192.0.2.1、节点 B 192.0.2.2\n```shell\nuptime\n```';
  const processed = processHistoryMessageWithExtras([
    { type: 'CUSTOM', name: 'user_choice_request', value: {
      choice_id: 'job-history', title, purpose: 'job_confirmation', options: ['确认执行', '取消'],
      job_targets: ['节点 A 192.0.2.1', '节点 B 192.0.2.2'],
    } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: `${title}\n\n1. 确认执行\n2. 取消` },
    { type: 'RUN_FINISHED' },
  ], 'assistant');
  const view = render(<CustomChatSSE {...props} mode="display" initialMessages={[{ ...processed, id: 'job-history', role: 'bot' }]} />);
  const disclosure = view.getByRole('button', { name: '已选目标（2 台）' });

  expect(view.getAllByText('uptime')).toHaveLength(1);
  expect(view.queryByText(/已选目标：/)).toBeNull();
  expect(disclosure.getAttribute('aria-expanded')).toBe('false');
  expect(view.queryByRole('list')).toBeNull();
  fireEvent.click(disclosure);
  expect(within(view.getByRole('list')).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
    '节点 A 192.0.2.1', '节点 B 192.0.2.2',
  ]);
  expect(view.queryByRole('button', { name: '确认执行' })).toBeNull();
});

it('在确认后等待真实作业号，收到回执并结束后收拢而且可以回看', async () => {
  let stream!: ReadableStreamDefaultController<Uint8Array>;
  const response = new Response(new ReadableStream<Uint8Array>({
    start(controller) {
      stream = controller;
    },
  }));
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
  const send = vi.fn(async () => ({ url: '/fixture', payload: {} }));
  const targets = Array.from({ length: 100 }, (_, index) => `主机 ${index + 1}`);
  const confirmation = replayChatContent([{
    type: 'CUSTOM', name: 'user_choice_request', value: {
      choice_id: 'submit-job', title: `执行前确认\n已选目标：${targets.join('、')}\n请核对脚本`,
      options: ['确认执行', '取消'], purpose: 'job_confirmation',
      job_targets: targets,
    },
  }]).userChoiceRequests;
  const initialMessages = [{ ...history[0], userChoiceRequests: confirmation }];
  const view = render(<CustomChatSSE {...props} initialMessages={initialMessages} handleSendMessage={send} useAGUIProtocol />);
  const turnStatus = () => view.container.querySelector('[data-chat-turn-status]');
  const push = async (...events: object[]) => {
    await act(async () => {
      stream.enqueue(new TextEncoder().encode(events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('')));
    });
  };

  expect(turnStatus()?.getAttribute('data-chat-turn-status')).toBe('awaiting_confirmation');
  fireEvent.click(view.getByRole('button', { name: '查看确认' }));
  expect(document.activeElement?.getAttribute('data-chat-confirmation-id')).toBe('submit-job');
  const disclosure = view.getByRole('button', { name: '已选目标（100 台）' });
  expect(disclosure.getAttribute('aria-expanded')).toBe('false');
  expect(view.queryByText(/已选目标：/)).toBeNull();
  expect(view.queryByRole('list')).toBeNull();
  fireEvent.click(disclosure);
  expect(disclosure.getAttribute('aria-expanded')).toBe('true');
  expect(within(view.getByRole('list')).getAllByRole('listitem').map((item) => item.textContent)).toEqual(targets);
  fireEvent.click(disclosure);
  expect(view.queryByRole('list')).toBeNull();
  expect(send).not.toHaveBeenCalled();
  expect(view.getByRole('button', { name: '取消' }).hasAttribute('disabled')).toBe(false);
  fireEvent.click(view.getByRole('button', { name: '确认执行' }));
  await waitFor(() => expect(turnStatus()?.getAttribute('data-chat-turn-status')).toBe('submitting_job'));
  const step = { step_index: 1, total_steps: 1, objective: '核验测试结果' };
  await push({ type: 'CUSTOM', name: 'planned_execution_step', value: { phase: 'start', ...step } });
  const plan = () => Array.from(view.container.querySelectorAll('[data-execution-plan-toggle]')).at(-1);
  expect(plan()?.getAttribute('aria-expanded')).toBe('true');
  expect(turnStatus()?.textContent).not.toContain('已下发');

  await push({ type: 'CUSTOM', name: 'job_submitted', value: { task_id: 271 } });
  expect(turnStatus()?.textContent).toContain('作业 #271 已下发，等待结果');
  await push({ type: 'CUSTOM', name: 'job_script_output', value: { task_id: 271, status: '成功', targets: [] } });
  expect(turnStatus()?.getAttribute('data-chat-turn-status')).toBe('checking_result');
  await push(
    { type: 'CUSTOM', name: 'planned_execution_step', value: { phase: 'end', ...step } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: '已完成并核验。' },
    { type: 'RUN_FINISHED' },
  );
  stream.close();
  await waitFor(() => expect(turnStatus()).toBeNull());
  expect(plan()?.getAttribute('aria-expanded')).toBe('false');
  expect(view.getByText('已完成并核验。')).toBeTruthy();
  fireEvent.click(plan()!);
  expect(view.getByRole('button', { name: '步骤 1 核验测试结果' })).toBeTruthy();
});

it('历史回复的分析、步骤、回执和修订原因可在执行计划中回溯', () => {
  const summary = '已重启服务并核验状态。';
  const processed = processHistoryMessageWithExtras([
    { type: 'THINKING_TEXT_MESSAGE_CONTENT', delta: '先查找运行状态' },
    { type: 'CUSTOM', name: 'planned_execution_step', value: { phase: 'start', step_index: 1, total_steps: 1, objective: '检查测试节点' } },
    { type: 'TOOL_CALL_START', toolCallId: 'check', toolCallName: 'check_status' },
    { type: 'CUSTOM', name: 'job_script_output', value: { task_id: 118, tool_call_id: 'check', status: '成功', targets: [{ name: '测试节点', stdout: '预检通过' }] } },
    { type: 'CUSTOM', name: 'job_followup_check_failed', value: { task_id: 118, attempt: 1, stage: 'validation', reason: '核验条件不全' } },
    { type: 'CUSTOM', name: 'planned_execution_step', value: { phase: 'end', step_index: 1, total_steps: 1, objective: '检查测试节点' } },
    { type: 'CUSTOM', name: 'job_script_output', value: { task_id: 119, status: '成功', targets: [{ name: '测试节点', stdout: 'RUNNING' }] } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: summary },
  ], 'bot');
  const view = render(<CustomChatSSE {...props} initialMessages={[{ ...processed, id: 'result', role: 'bot' }]} mode="display" />);

  const answer = view.getByText(summary);
  const plan = view.getByRole('button', { name: /^执行计划.*2 个作业/ });
  expect(plan.getAttribute('aria-expanded')).toBe('false');
  expect(plan.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(plan);
  expect(plan.getAttribute('aria-expanded')).toBe('true');
  expect(view.getByText('先查找运行状态')).toBeTruthy();
  expect(view.getByText(/RUNNING/)).toBeTruthy();
  expect(view.queryByText(/预检通过/)).toBeNull();
  const step = view.getByRole('button', { name: '步骤 1 检查测试节点' });
  fireEvent.click(step);
  const stepContent = document.getElementById(step.getAttribute('aria-controls')!);
  expect(stepContent).toBeTruthy();
  expect(within(stepContent!).getByText(/预检通过/)).toBeTruthy();
  expect(within(stepContent!).getByText('核验条件不全')).toBeTruthy();
  expect(view.getByRole('link', { name: /作业 #?119/ }).getAttribute('href')).toBe('/job/execution/job-record?id=119');
});
