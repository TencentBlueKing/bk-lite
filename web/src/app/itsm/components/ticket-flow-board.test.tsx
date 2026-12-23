import React, { type ComponentProps } from 'react';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { ProgressNode, traversedEdgeIds, withPassedGateways } from './ticket-flow-board';
import { renderItsm } from '../test-utils';

vi.mock('@xyflow/react', () => ({ Handle: () => null, Position: { Left: 'left', Right: 'right' } }));
vi.mock('./ticket-collaboration', () => ({ formatTicketTime: (value: string) => value }));
afterEach(cleanup);

it('单线分支结束时不把未经过的并行汇合标成已流转', () => {
  const nodes = [
    { id: 'branch', name: '分支', type: 'branch', state: 'waiting' },
    { id: 'task_a', name: '并行任务甲', type: 'handle', state: 'waiting' },
    { id: 'task_b', name: '并行任务乙', type: 'handle', state: 'waiting' },
    { id: 'join', name: '并行汇合', type: 'parallel', state: 'waiting' },
    { id: 'single', name: '单线处理', type: 'handle', state: 'done' },
    { id: 'end', name: '结束', type: 'end', state: 'done' },
  ];
  const edges = [
    { from: 'branch', to: 'task_a' }, { from: 'branch', to: 'single' },
    { from: 'task_a', to: 'task_b' }, { from: 'task_b', to: 'join' },
    { from: 'join', to: 'end' }, { from: 'single', to: 'end' },
  ];
  const result = withPassedGateways(nodes as Parameters<typeof withPassedGateways>[0], edges);
  expect(result.find(node => node.id === 'join')?.state).toBe('waiting');
  expect(result.find(node => node.id === 'branch')?.state).toBe('done');
});

it('包容汇合在单条被选中的分支完成后标成已流转', () => {
  const nodes = [
    { id: 'a', name: '任务甲', type: 'handle', state: 'done' },
    { id: 'b', name: '任务乙', type: 'handle', state: 'waiting' },
    { id: 'join', name: '包容汇合', type: 'converge', state: 'waiting' },
    { id: 'end', name: '结束', type: 'end', state: 'done' },
  ] as Parameters<typeof withPassedGateways>[0];
  const edges = [{ from: 'a', to: 'join' }, { from: 'b', to: 'join' }, { from: 'join', to: 'end' }];
  expect(withPassedGateways(nodes, edges).find(node => node.id === 'join')?.state).toBe('done');
});

it('多个出口汇入同一结束节点时不误标未走的分支线', () => {
  const nodes = [
    { id: 'branch', name: '分支', type: 'branch', state: 'done' },
    { id: 'single', name: '单线', type: 'handle', state: 'done' },
    { id: 'end', name: '结束', type: 'end', state: 'done' },
  ] as Parameters<typeof traversedEdgeIds>[0];
  const edges = [{ from: 'branch', to: 'single' }, { from: 'branch', to: 'end' }, { from: 'single', to: 'end' }];
  const traversed = traversedEdgeIds(nodes, edges);
  expect(traversed.has('branch->single')).toBe(true);
  expect(traversed.has('branch->end')).toBe(false);
  expect(traversed.has('single->end')).toBe(true);
});

it('节点保持简洁，聚焦后显示完整参与人和时间', async () => {
  const props = { data: { label: '主管审批', nodeType: 'approval', state: 'done', outcome: 'accepted', assignees: ['张三', '李四'], started_at: '2026-11-12 10:00', finished_at: '2026-11-12 10:05' } } as ComponentProps<typeof ProgressNode>;
  renderItsm(<ProgressNode {...props} />);
  expect(screen.getByText('张三')).toBeTruthy();
  expect(screen.getByText('+1')).toBeTruthy();
  expect(screen.queryByText('李四')).toBeNull();
  expect(screen.queryByText(/2026-11-12/)).toBeNull();
  fireEvent.focus(screen.getByLabelText('主管审批，接受'));
  await waitFor(() => expect(screen.getByText('李四')).toBeTruthy());
  expect(screen.getByText('到达时间 2026-11-12 10:00')).toBeTruthy();
  expect(screen.getByText('处理时间 2026-11-12 10:05')).toBeTruthy();
});

it('当前节点有可见定位标识，离开节点后移除', () => {
  const props = { data: { label: '提单', nodeType: 'submit', state: 'current', assignees: ['张三'] } } as ComponentProps<typeof ProgressNode>;
  const { rerender } = renderItsm(<ProgressNode {...props} />);
  const mark = screen.getByText('当前节点');
  expect(mark.parentElement).not.toBe(screen.getByText('提单').parentElement);
  expect(screen.getByText('张三').parentElement).toBe(mark.parentElement);
  const current = screen.getByLabelText('提单，待处理');
  expect(current.getAttribute('aria-current')).toBe('step');
  expect(current.className).toContain('color-mix(in_srgb,var(--color-warning)_6%,var(--color-bg))');
  expect(current.className).not.toContain('border-2');
  rerender(<ProgressNode {...props} data={{ ...props.data, state: 'done', outcome: 'passed' }} />);
  expect(screen.queryByText('当前节点')).toBeNull();
  expect(screen.getByLabelText('提单，已流转').className).toContain('color-mix(in_srgb,var(--color-primary)_6%,var(--color-bg))');
});

it('节点名和类型相同时不再重复，未到达的分支改标状态', () => {
  renderItsm(<ProgressNode {...{ data: { label: '手动节点', nodeType: 'manual', state: 'waiting', assignees: [] } } as ComponentProps<typeof ProgressNode>} />);
  expect(screen.getAllByText('手动节点')).toHaveLength(1);
  expect(screen.getByText('未到达')).toBeTruthy();
  cleanup();
  renderItsm(<ProgressNode {...{ data: { label: '结束', nodeType: 'end', state: 'done', outcome: 'passed', assignees: ['系统'] } } as ComponentProps<typeof ProgressNode>} />);
  expect(screen.getAllByText('结束')).toHaveLength(1);
  expect(screen.getByText('系统')).toBeTruthy();
});

it('系统执行期间标明实际节点，结果返回后移除旋转标识', () => {
  const props = { data: { label: '发布验收知识', nodeType: 'auto', state: 'current', executing: true, assignees: [] } } as ComponentProps<typeof ProgressNode>;
  const { rerender } = renderItsm(<ProgressNode {...props} />);
  expect(screen.getByLabelText('发布验收知识，执行中').getAttribute('aria-current')).toBe('step');
  expect(screen.getByText('执行中')).toBeTruthy();
  rerender(<ProgressNode {...props} data={{ ...props.data, state: 'done', executing: false }} />);
  expect(screen.queryByText('执行中')).toBeNull();
});

it('英文环境本地化节点状态和时间提示，保留用户配置节点名', async () => {
  const props = { data: { label: '主管审批', nodeType: 'approval', state: 'done', outcome: 'accepted', assignees: ['alice'], started_at: '2026-11-12 10:00' } } as ComponentProps<typeof ProgressNode>;
  renderItsm(<ProgressNode {...props} />, { locale: 'en' });
  fireEvent.focus(screen.getByLabelText('主管审批: Accepted'));
  const arrival = await screen.findByText(/Arrived:/);
  expect(arrival.textContent).toMatch(/Arrived:.*2026/);
  expect(screen.getAllByText('主管审批').length).toBeGreaterThan(0);
});

it.each(['call', 'subprocess', 'subprocess_submit'])('调用节点 %s 显示正在等待子流程', nodeType => {
  const props = { data: { label: '调用交付子流程', nodeType, state: 'current', executing: true, assignees: [] } } as ComponentProps<typeof ProgressNode>;
  renderItsm(<ProgressNode {...props} />);
  expect(screen.getByText('等待子流程办理')).toBeTruthy();
});

it('逐项节点展示实际回执进度，点开查看已派发和未派发项', async () => {
  const props = { data: { label: '清点资源', nodeType: 'auto', state: 'current', executing: true, assignees: [],
    job_progress: { mode: 'each', total: 3, batch_size: 1 },
    job_records: [{ row: 1, job_id: 15, status: 'success' }, { row: 2, job_id: 16, status: 'running' }],
  } } as ComponentProps<typeof ProgressNode>;
  renderItsm(<ProgressNode {...props} />);
  expect(screen.getByText('已完成 1/3 项 · 第 2/3 批')).toBeTruthy();
  await userEvent.click(screen.getByLabelText('清点资源，执行中'));
  expect(await screen.findByText('未派发')).toBeTruthy();
  expect(screen.getByRole('link', { name: '作业 #16' }).getAttribute('href')).toBe('/job/execution/job-record?id=16');
});
