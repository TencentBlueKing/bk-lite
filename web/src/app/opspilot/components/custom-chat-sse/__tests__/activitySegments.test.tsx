// @vitest-environment jsdom
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, within } from '@testing-library/react';
import { ExecutionPlanPanel, timelineAnswer, type TimelineChunk } from '@bk-lite/chat-content/ui';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const note = (content: string): TimelineChunk => ({ type: 'text', content });
const steer = (id: string, content: string): TimelineChunk => ({ type: 'steer', id, content });
const call = (id: string): TimelineChunk => ({ type: 'toolCalls', toolCalls: [{ id }] });
const tools = ['磁盘', '网卡', '内存', '进程'].map(query => ({
  id: query, name: 'tool_search', args: JSON.stringify({ query }), result: query + '结果', status: 'completed',
}));
const steps = tools.map(({ id, name }, i) => ({
  step_index: i + 1, total_steps: 0, toolCallIds: [id], status: 'done' as const, objective: name,
}));

it('运行时说明、工具和追加按发生顺序显示，结束后逐段独立展开，复制只取对应原文', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('navigator', { clipboard: { writeText } });
  const chunks = [
    note('检查主机。'), call('磁盘'), call('网卡'), note('继续检查。'), call('内存'),
    steer('s1', '只看异常主机'), call('进程'), note('已筛选。'),
  ];
  const panel = (isStreaming: boolean) => (
    <ExecutionPlanPanel inline isStreaming={isStreaming} elapsedMs={85200}
      chunks={chunks} steps={steps} tools={tools} renderTools={() => null} />
  );
  const view = render(panel(true));
  expect(view.container.textContent?.replace(/\s/g, '')).toMatch(
    /检查主机。已搜索工具2次继续检查。已搜索工具“内存”只看异常主机已搜索工具“进程”已筛选。/,
  );
  expect(view.container.querySelector('[data-execution-plan-toggle]')).toBeNull();
  expect(timelineAnswer('检查主机。继续检查。已筛选。最终答复', chunks)).toBe('最终答复');
  view.rerender(panel(false));
  expect(view.queryByText('检查主机。')).toBeNull();
  expect(view.queryByText('已筛选。')).toBeNull();
  const before = view.getByRole('button', { name: /执行过程/ });
  const after = view.getByRole('button', { name: /已用时 1 分 25 秒/ });
  expect(view.getByText('只看异常主机')).toBeTruthy();
  fireEvent.click(view.getByRole('button', { name: '复制' }));
  await view.findByRole('button', { name: '已复制' });
  expect(writeText).toHaveBeenCalledExactlyOnceWith('只看异常主机');
  fireEvent.click(after);
  expect(view.getByText('已筛选。')).toBeTruthy();
  expect(view.queryByText('检查主机。')).toBeNull();
  fireEvent.click(before);
  expect(view.getByText('检查主机。')).toBeTruthy();
  expect(after.getAttribute('aria-expanded')).toBe('true');
  const group = view.getByRole('button', { name: /已搜索工具.*2 次/ });
  fireEvent.click(group);
  const details = within(document.getElementById(group.getAttribute('aria-controls')!)!);
  expect(details.queryByText('磁盘结果')).toBeNull();
  expect(details.queryByText('网卡结果')).toBeNull();
  const second = details.getByRole('button', { name: /网卡/ });
  fireEvent.click(second);
  expect(details.queryByText('磁盘结果')).toBeNull();
  expect(details.queryByText('内存结果')).toBeNull();
  const result = details.getByText('网卡结果');
  result.focus();
  fireEvent.keyDown(result, { key: 'Escape' });
  expect(document.activeElement).toBe(second);
  expect(second.getAttribute('aria-expanded')).toBe('false');
  fireEvent.keyDown(second, { key: 'Escape' });
  expect(document.activeElement).toBe(group);
  expect(group.getAttribute('aria-expanded')).toBe('false');
  expect(before.getAttribute('aria-expanded')).toBe('true');
  fireEvent.keyDown(group, { key: 'Escape' });
  expect(document.activeElement).toBe(before);
  expect(before.getAttribute('aria-expanded')).toBe('false');
  expect(after.getAttribute('aria-expanded')).toBe('true');
});

it('连续追加和末尾追加保留原话且不生成空折叠行，耗时只出现一次', () => {
  const chunks = [steer('s1', '先检查'), steer('s2', '再检查'), note('已检查。'), steer('s3', '先检查')];
  const panel = (items: TimelineChunk[]) => (
    <ExecutionPlanPanel inline chunks={items} elapsedMs={8300} renderTools={() => null} />
  );
  const view = render(panel(chunks));
  expect(view.getAllByText('先检查')).toHaveLength(2);
  expect(view.getByText('再检查')).toBeTruthy();
  expect(view.container.querySelectorAll('[data-execution-plan-toggle]')).toHaveLength(1);
  fireEvent.click(view.getByRole('button', { name: /已用时 8 秒/ }));
  expect(view.getByText('已检查。')).toBeTruthy();
  view.rerender(panel(chunks.slice(0, 2)));
  expect(view.container.querySelector('[data-execution-plan-toggle]')).toBeNull();
  expect(view.getByText('先检查')).toBeTruthy();
});

it('仅归并连续同名工具，保留独立失败与其他工具', () => {
  const items = [...tools, { ...tools[0], id: 'other', name: 'load_tools' }];
  const view = render(
    <ExecutionPlanPanel inline isStreaming chunks={items.map(tool => call(tool.id))} tools={items}
      steps={steps.map((step, i) => i === 2 ? { ...step, status: 'failed', error: '查询被拒绝' } : step)}
      renderTools={() => null} />,
  );
  expect(view.getByRole('button', { name: /已搜索工具.*2 次/ })).toBeTruthy();
  expect(view.getByRole('button', { name: /失败/ })).toBeTruthy();
  expect(view.getByText('查询被拒绝')).toBeTruthy();
  expect(view.getByRole('button', { name: /已搜索工具“进程”/ })).toBeTruthy();
  expect(view.getByRole('button', { name: /已加载工具/ })).toBeTruthy();
});

it('54 次接口调用只按需挂载单条详情，追加结果不重置已展开的条目', () => {
  const items = Array.from({ length: 55 }, (_, index) => ({
    id: String(index), name: 'openapi_http', status: 'completed',
    args: JSON.stringify({ method: 'GET', path: 'monitor/metrics/trend?token=secret', body: { index } }),
    result: JSON.stringify({ success: true, data: { status: index < 10 ? 400 : 200, body: { index } } }),
  }));
  const panel = (count: number) => (
    <ExecutionPlanPanel inline isStreaming tools={items.slice(0, count)} chunks={items.slice(0, count).map(item => call(item.id))}
      steps={items.slice(0, count).map(({ id, name }, i) => ({
        step_index: i + 1, objective: name, status: 'done', total_steps: 0, toolCallIds: [id],
      }))} renderTools={() => null} />
  );
  const view = render(panel(54));
  const group = view.getByRole('button', { name: /GET monitor\/metrics\/trend.*54 次/ });
  expect(group.textContent).toMatch(/10.*失败/);
  fireEvent.click(group);
  expect(view.container.querySelectorAll('pre')).toHaveLength(0);
  expect(view.container.textContent).not.toContain('secret');
  const errors = view.getAllByRole('button', { name: /GET monitor\/metrics\/trend.*400/ });
  expect(errors).toHaveLength(10);
  fireEvent.click(errors[1]);
  view.rerender(panel(55));
  expect(view.container.querySelectorAll('pre')).toHaveLength(2);
  expect(view.getByLabelText('结果').textContent).toContain('"index": 1');
  fireEvent.keyDown(view.getByLabelText('结果'), { key: 'Escape' });
  expect(document.activeElement).toBe(errors[1]);
  expect(group.getAttribute('aria-expanded')).toBe('true');
});

it('历史步骤的附件跳过和接口业务失败不再显示成功', () => {
  const items = [
    { id: 'a', name: 'generate_attachment_file', status: 'completed', result: '{"skipped":true}' },
    { id: 'b', name: 'openapi_http', status: 'completed', args: '{"method":"GET","path":"https://secret"}',
      result: '{"success":true,"data":{"status":200,"body":{"result":false}}}' },
  ];
  const view = render(<ExecutionPlanPanel inline tools={items} steps={items.map(({ id, name }, i) => ({
    step_index: i + 1, objective: name, status: 'done', total_steps: 0, toolCallIds: [id],
  }))} renderTools={() => null} />);
  fireEvent.click(view.getByRole('button', { name: /1 步失败.*1 步跳过/ }));
  expect(view.getByRole('button', { name: /已跳过/ })).toBeTruthy();
  expect(view.queryByText('已生成附件')).toBeNull();
  expect(view.container.textContent).not.toContain('secret');
});
