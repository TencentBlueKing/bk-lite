// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import {
  ChatMarkdown, ChatMarkdownBody, renderChatMarkdown, ConversationComposer, ConversationEmpty, ConversationFollow, ExecutionPlanPanel, timelineAnswer,
} from '@bk-lite/chat-content/ui';

import MessageActions from '../../custom-chat/actions';
import { AGUIMessageHandler } from '../aguiMessageHandler';
import { processHistoryMessageWithExtras } from '../historyMessageProcessor';
import type { CustomChatMessage } from '@/app/opspilot/types/global';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }),
}));

afterEach(cleanup);

describe('双窗口对话输入', () => {
  it('生成时可排队或追加，中文回车和换行不会误发，停止独立生效', () => {
    const queue = vi.fn();
    const steer = vi.fn();
    const stop = vi.fn();
    const view = render(<ConversationComposer value="只看生产" onChange={vi.fn()} loading onSubmit={queue} onSteer={steer} onStop={stop} />);
    const input = view.getByRole('textbox');
    expect(input.tagName).toBe('TEXTAREA');
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
    expect(queue).not.toHaveBeenCalled();
    expect(steer).not.toHaveBeenCalled();
    expect(view.queryByRole('combobox')).toBeNull();
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.click(view.getByRole('button', { name: '发送' }));
    expect(steer).toHaveBeenCalledTimes(2);
    expect(steer).toHaveBeenCalledWith('只看生产');
    expect(queue).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: 'Enter', metaKey: true });
    fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });
    expect(queue).toHaveBeenCalledTimes(2);
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(steer).toHaveBeenCalledTimes(3);
    fireEvent.click(view.getByRole('button', { name: '停止生成' }));
    expect(stop).toHaveBeenCalledOnce();
  });

  it('空闲时直接提交，附件和待确认答复不会被当作纯文本引导', () => {
    const submit = vi.fn();
    const steer = vi.fn();
    const props = { value: '检查', onChange: vi.fn(), onSubmit: submit, onSteer: steer };
    const view = render(<ConversationComposer {...props} />);
    const input = view.getByRole('textbox');
    fireEvent.keyDown(input, { key: 'Enter' });
    view.rerender(<ConversationComposer {...props} loading hasAttachments />);
    fireEvent.keyDown(input, { key: 'Enter' });
    view.rerender(<ConversationComposer {...props} waiting />);
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(submit).toHaveBeenCalledTimes(3);
    expect(steer).not.toHaveBeenCalled();
  });

  it('未读取的指令需手动发送，队列编辑不覆盖草稿或自动发送', () => {
    const edit = vi.fn();
    const resend = vi.fn();
    const change = vi.fn();
    const remove = vi.fn();
    const resume = vi.fn();
    const view = render(<ConversationComposer value="我的草稿" onChange={change} onSubmit={vi.fn()} paused onResume={resume}
      pending={[{ id: 'q', text: '生成报告', state: 'queued' }, { id: 's', text: '限定环境', state: 'unread' }]}
      onEdit={edit} onResend={resend} onRemove={remove} />);
    expect(resend).not.toHaveBeenCalled();
    fireEvent.click(view.getAllByRole('button', { name: '编辑' })[0]);
    fireEvent.change(view.getByDisplayValue('生成报告'), { target: { value: '生成周报' } });
    fireEvent.click(view.getByRole('button', { name: '保存' }));
    expect(edit).toHaveBeenCalledWith('q', '生成周报');
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(view.getByRole('button', { name: '重新发送' }));
    expect(resend).toHaveBeenCalledWith('s', '限定环境');
    fireEvent.click(view.getAllByRole('button', { name: '移除' })[0]);
    expect(remove).toHaveBeenCalledWith('q');
    fireEvent.click(view.getByRole('button', { name: '继续队列' }));
    expect(resume).toHaveBeenCalledOnce();
  });

  it('收起长工具结果后若内容已放得下，则取消回到底部提示并恢复跟随', () => {
    let resize = () => {};
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: () => void) { resize = callback; }
      observe() {}
      disconnect() {}
    });
    try {
      const el = document.createElement('div');
      Object.defineProperties(el, { scrollHeight: { value: 680, configurable: true }, clientHeight: { value: 300 } });
      const view = render(<ConversationFollow scroller={{ current: el }} revision={1} />);
      el.scrollTop = 0;
      fireEvent.scroll(el);
      expect(view.getByRole('button', { name: '回到底部' })).toBeTruthy();
      Object.defineProperty(el, 'scrollHeight', { value: 300 });
      act(resize);
      expect(view.queryByRole('button', { name: '回到底部' })).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('上翻后保留阅读位置，点击回到底部才继续跟随', () => {
    const el = document.createElement('div');
    Object.defineProperties(el, { scrollHeight: { value: 680, configurable: true }, clientHeight: { value: 300 } });
    const ref = { current: el };
    const view = render(<ConversationFollow scroller={ref} revision={1} />);
    el.scrollTop = 35;
    fireEvent.scroll(el);
    view.rerender(<ConversationFollow scroller={ref} revision={2} />);
    expect(el.scrollTop).toBe(35);
    fireEvent.click(view.getByRole('button', { name: '回到底部' }));
    expect(el.scrollTop).toBeGreaterThanOrEqual(380);
  });
});

it('过程说明和工具按顺序展示，结束后自动收起且最终内容不会重复', () => {
  const tools = [{ id: 'a' }, { id: 'b' }];
  const chunks = [
    { type: 'text' as const, content: '先查告警' },
    { type: 'toolCalls' as const, toolCalls: [tools[0]] },
    { type: 'text' as const, content: '再筛选' },
    { type: 'toolCalls' as const, toolCalls: [tools[1]] },
  ];
  const steps = tools.map(({ id }, n) => ({
    step_index: n + 1, total_steps: 2, toolCallIds: [id], status: 'done' as const, objective: '调用' + id,
  }));
  const panel = (running: boolean) => <ExecutionPlanPanel inline chunks={chunks} steps={steps} tools={tools} isStreaming={running}
    renderTools={calls => calls.map(c => c.id).join(' ')} />;
  const view = render(panel(true));
  expect(view.container.textContent?.replace(/\s/g, '')).toMatch(/先查告警.*调用a.*再筛选.*调用b/);
  expect(timelineAnswer('先查告警再筛选共 3 台', chunks)).toBe('共 3 台');
  expect(timelineAnswer('共 3 台', chunks)).toBe('共 3 台');
  view.rerender(panel(false));
  expect(view.queryByText('先查告警')).toBeNull();
  const disclosure = view.container.querySelector('[data-execution-plan-toggle]')!;
  fireEvent.click(disclosure);
  expect(view.container.textContent).toContain('再筛选');
});

it('两入口复制代码保留缩进和特殊字符，剪贴板不可用时提示，链接仍可交互', async () => {
  const code = '  const x = "<a>&";\n';
  const content = '```js\n' + code + '```\n\n[附件](/files/1)';
  const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('denied'));
  const link = vi.fn((event: React.MouseEvent) => event.preventDefault());
  vi.stubGlobal('navigator', { clipboard: { writeText } });
  try {
    const view = render(
      <div className="bk-conversation">
        <ChatMarkdown content={content} />
        <ChatMarkdownBody sanitizedHtml={renderChatMarkdown(content, true)} onClick={link} />
      </div>,
    );
    const [first, second] = view.getAllByRole('button', { name: '复制代码' });
    fireEvent.click(first);
    await view.findByRole('button', { name: '已复制' });
    fireEvent.click(second);
    await view.findByRole('button', { name: '复制失败，请手动复制' });
    expect(writeText.mock.calls).toEqual([[code], [code]]);
    expect(link).not.toHaveBeenCalled();
    fireEvent.click(view.getAllByRole('link')[1]);
    expect(link).toHaveBeenCalledOnce();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('无文本结束事件时保留工具前的说明，显式撤回只清除当前片段，历史回放一致', () => {
  const bot: CustomChatMessage = { id: 'bot', role: 'bot', content: '' };
  let live = [bot];
  const handler = new AGUIMessageHandler(bot, update => { live = update(live); }, new Map(), undefined, true);
  const events = [
    { type: 'TEXT_MESSAGE_CONTENT' as const, delta: '先查告警', timestamp: 0 },
    { type: 'TOOL_CALL_START' as const, toolCallId: 'a', toolCallName: 'scan', timestamp: 1 },
    { type: 'TEXT_MESSAGE_CONTENT' as const, delta: '草稿', timestamp: 2 },
    { type: 'CUSTOM' as const, name: 'assistant_text_retract', value: {}, timestamp: 3 },
    { type: 'TEXT_MESSAGE_CONTENT' as const, delta: '再筛选', timestamp: 4 },
    { type: 'TOOL_CALL_START' as const, toolCallId: 'b', toolCallName: 'filter', timestamp: 5 },
    { type: 'TEXT_MESSAGE_CONTENT' as const, delta: '共 3 台', timestamp: 6 },
    { type: 'RUN_FINISHED' as const, timestamp: 7 },
  ];
  for (const event of events) handler.handle(event);
  const history = processHistoryMessageWithExtras(events, 'bot');
  for (const message of [live[0], history]) {
    expect(message.content).not.toContain('草稿');
    expect(timelineAnswer(message.content, message.timeline).trim()).toBe('共 3 台');
    expect(message.timeline?.map(chunk => chunk.type === 'toolCalls' ? chunk.toolCalls[0].id : chunk.content.trim()))
      .toEqual(['先查告警', 'a', '再筛选', 'b']);
  }
});

it('附件生成工具隐藏时旁白仍然可展开，等待审批不自动收起', () => {
  const view = render(
    <ExecutionPlanPanel inline waitingForConfirmation
      chunks={[{ type: 'text', content: '正在生成报告' }, { type: 'toolCalls', toolCalls: [{ id: 'file' }] }]}
      renderTools={() => null} />,
  );
  const toggle = view.getByRole('button', { name: /待确认/ });
  expect(toggle.getAttribute('aria-expanded')).toBe('true');
  expect(document.getElementById(toggle.getAttribute('aria-controls')!)?.textContent).toContain('正在生成报告');
  fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-expanded')).toBe('false');
});

it('消息复制失败不显示成功，重试写入完成后才反馈成功', async () => {
  const onCopy = vi.fn().mockRejectedValueOnce(new Error('denied')).mockResolvedValueOnce(undefined);
  const view = render(
    <MessageActions message={{ id: 'bot', role: 'bot', content: '共 3 台' }} onCopy={onCopy}
      onDelete={vi.fn()} onRegenerate={vi.fn()} />,
  );
  fireEvent.click(view.getByRole('button', { name: 'common.copy' }));
  expect((await view.findByRole('alert')).textContent).toBe('chat.copyFailed');
  expect(view.queryByRole('button', { name: 'chat.copied' })).toBeNull();
  fireEvent.click(view.getByRole('button', { name: 'common.copy' }));
  await view.findByRole('button', { name: 'chat.copied' });
  expect(view.queryByRole('alert')).toBeNull();
});

it('执行中直接穿插说明和动作，一次展开可读回执，结束后才展示耗时', () => {
  const tools = [{ id: 'find', name: 'search_tools', args: '{"query":"告警"}', result: '匹配到报警查询', status: 'completed' }];
  const chunks = [
    { type: 'text' as const, content: '我先查找告警工具。' },
    { type: 'toolCalls' as const, toolCalls: tools },
    { type: 'text' as const, content: '接下来按主机汇总。' },
  ];
  const steps = [{ step_index: 1, total_steps: 0, toolCallIds: ['find'], status: 'done' as const, objective: 'search_tools' }];
  const panel = (isStreaming: boolean) => <ExecutionPlanPanel inline chunks={chunks} steps={steps} tools={tools} elapsedMs={18210}
    isStreaming={isStreaming} renderTools={() => <button>多余的分组</button>} />;
  const view = render(panel(true));
  expect(view.container.querySelector('[data-execution-plan-toggle]')).toBeNull();
  expect(view.container.textContent?.replace(/\s/g, '')).toMatch(/我先查找告警工具。.*已搜索工具.*接下来按主机汇总。/);
  expect(view.queryByText('search_tools')).toBeNull();
  fireEvent.click(view.getByRole('button', { name: /已搜索工具“告警”/ }));
  expect(view.getByText('匹配到报警查询')).toBeTruthy();
  expect(view.getByText('search_tools')).toBeTruthy();
  expect(view.queryByText('多余的分组')).toBeNull();
  const tool = view.getByRole('button', { name: /已搜索工具/ });
  expect(tool.getAttribute('aria-expanded')).toBe('true');
  fireEvent.keyDown(view.getByText('匹配到报警查询'), { key: 'Escape' });
  expect(tool.getAttribute('aria-expanded')).toBe('false');
  expect(document.activeElement).toBe(tool);
  expect(view.queryByText('匹配到报警查询')).toBeNull();
  view.rerender(panel(false));
  const summary = view.getByRole('button', { name: /已用时 18 秒/ });
  expect(summary.getAttribute('aria-expanded')).toBe('false');
  expect(view.queryByText('我先查找告警工具。')).toBeNull();
  fireEvent.click(summary);
  expect(view.getByText('我先查找告警工具。')).toBeTruthy();
});

it('空会话只显示当前智能体的引导文字与问题，切换后不会保留旧入口', () => {
  const pick = vi.fn();
  const view = render(<ConversationEmpty guide={'你好 <b>助手</b>\n[查看日志] [查询资产]'} onSelect={pick} />);
  expect(view.getByText('你好 <b>助手</b>')).toBeTruthy();
  fireEvent.click(view.getByRole('button', { name: '查看日志' }));
  expect(pick).toHaveBeenCalledExactlyOnceWith('查看日志');
  view.rerender(<ConversationEmpty guide="   " onSelect={pick} />);
  expect(view.queryByRole('button')).toBeNull();
  expect(view.getByText('有什么可以帮你？')).toBeTruthy();
});

describe('行内执行答复按独立消息划分，实时与历史一致', () => {
  const replay = (frames: Array<Omit<Parameters<AGUIMessageHandler['handle']>[0], 'timestamp'> & {
    rawEvent?: { inline_activity: boolean };
    raw_event?: { inline_activity: boolean };
    message_id?: string;
    tool_call_id?: string;
    tool_call_name?: string;
  }>) => {
    const bot: CustomChatMessage = { id: 'bot', role: 'bot', content: '' };
    let live = [bot];
    const handler = new AGUIMessageHandler(bot, update => { live = update(live); }, new Map(), undefined, true);
    const events = frames.map((frame, timestamp) => ({ ...frame, timestamp }));
    for (const event of events) handler.handle(event);
    return [live[0], processHistoryMessageWithExtras(events, 'bot')];
  };

  it('工具前说明、工具后阶段回复只在执行过程，最终正文和复制只取末条', () => {
    for (const message of replay([
      { type: 'RUN_STARTED', rawEvent: { inline_activity: true } },
      { type: 'TEXT_MESSAGE_START', messageId: 'before' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '开始查询。' },
      { type: 'TEXT_MESSAGE_END' },
      { type: 'TOOL_CALL_START', toolCallId: 'a', toolCallName: 'scan' },
      { type: 'TOOL_CALL_END', toolCallId: 'a' },
      { type: 'TEXT_MESSAGE_START', messageId: 'stage' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '查到两条。' },
      { type: 'TEXT_MESSAGE_END' },
      { type: 'TEXT_MESSAGE_START', messageId: 'final' },
      { type: 'TEXT_MESSAGE_CHUNK', delta: '最终' },
      { type: 'TEXT_MESSAGE_START', messageId: 'final' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '总结。' },
      { type: 'TEXT_MESSAGE_END' },
      { type: 'RUN_FINISHED' },
    ])) {
      expect(message.timeline?.map(chunk => chunk.type === 'toolCalls' ? chunk.toolCalls[0].id : chunk.content.trim()))
        .toEqual(['开始查询。', 'a', '查到两条。']);
      expect(timelineAnswer(message.content, message.timeline).trim()).toBe('最终总结。');
    }
  });

  it('无工具也按不同消息标识归档，撤回草稿不清除此前说明', () => {
    for (const message of replay([
      { type: 'RUN_STARTED', raw_event: { inline_activity: true } },
      { type: 'TEXT_MESSAGE_START', message_id: 'first' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '正在整理。' },
      { type: 'TEXT_MESSAGE_START', message_id: 'draft' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '作废。' },
      { type: 'TEXT_MESSAGE_END' },
      { type: 'CUSTOM', name: 'assistant_text_retract', value: { message_id: 'draft' } },
      { type: 'TEXT_MESSAGE_START', message_id: 'answer' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '最终答复。' },
      { type: 'RUN_FINISHED' },
    ])) {
      expect(message.content).not.toContain('作废');
      expect(message.timeline).toEqual([{ type: 'text', content: '正在整理。' }]);
      expect(timelineAnswer(message.content, message.timeline).trim()).toBe('最终答复。');
    }
  });

  it('追加指令中断阶段答复，连续追加保留顺序且不进入最终复制', () => {
    for (const message of replay([
      { type: 'RUN_STARTED', rawEvent: { inline_activity: true } },
      { type: 'TEXT_MESSAGE_START', messageId: 'a' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '查全部。' },
      { type: 'CUSTOM', name: 'conversation_steer', value: { id: '1', message: '只看异常' } },
      { type: 'CUSTOM', name: 'conversation_steer', value: { id: '2', message: '只看异常' } },
      { type: 'TEXT_MESSAGE_START', messageId: 'b' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '异常 2 台。' },
      { type: 'RUN_FINISHED' },
    ])) {
      expect(message.timeline).toEqual([
        { type: 'text', content: '查全部。' },
        { type: 'steer', id: '1', content: '只看异常' },
        { type: 'steer', id: '2', content: '只看异常' },
      ]);
      expect(timelineAnswer(message.content, message.timeline).trim()).toBe('异常 2 台。');
    }
  });

  it('下划线字段回放仍保留工具边界和回执', () => {
    for (const message of replay([
      { type: 'RUN_STARTED', raw_event: { inline_activity: true } },
      { type: 'TEXT_MESSAGE_START', message_id: 'before' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '先检查。' },
      { type: 'TOOL_CALL_START', tool_call_id: 't', tool_call_name: 'scan' },
      { type: 'TOOL_CALL_RESULT', tool_call_id: 't', content: 'ok' },
      { type: 'TEXT_MESSAGE_START', message_id: 'answer' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '已完成。' },
      { type: 'RUN_FINISHED' },
    ])) {
      expect(message.toolCalls?.[0]).toMatchObject({ id: 't', name: 'scan', result: 'ok' });
      expect(timelineAnswer(message.content, message.timeline).trim()).toBe('已完成。');
    }
  });

  it('普通旧流的多条消息保留在正文', () => {
    for (const message of replay([
      { type: 'RUN_STARTED' },
      { type: 'TEXT_MESSAGE_START', messageId: 'a' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '第一段。' },
      { type: 'TEXT_MESSAGE_START', messageId: 'b' },
      { type: 'TEXT_MESSAGE_CONTENT', delta: '第二段。' },
      { type: 'RUN_FINISHED' },
    ])) {
      expect(message.timeline).toBeUndefined();
      expect(message.content).toMatch(/第一段。\s*第二段。/);
    }
  });
});
