import React from 'react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TicketActions } from './ticket-actions';
import type { TicketDetail } from '../types';
import { renderItsm as render } from '../test-utils';

vi.mock('./user-selector', () => ({
  UserSelector: ({ onChange, transfer }: {
    onChange: (users: string[]) => void;
    transfer?: { ticketId: number; taskId: number };
  }) => (
    <button onClick={() => onChange(['bob'])}>{`选择接收人 ${transfer?.ticketId}/${transfer?.taskId}`}</button>
  ),
}));
Object.defineProperty(window, 'matchMedia', { writable: true, value: vi.fn().mockImplementation(() => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() })) });
afterEach(cleanup);
const ticket = { id: 1, tasks: [{ id: 2, node_id: 'approval', node_name: '主管审批', assignee: 'tester', status: 'pending', can_operate: true, allowed_actions: ['approve'] }], allowed_actions: [] } as unknown as TicketDetail;

describe('工单操作权限与确认', () => {
  it('只显示服务端许可的节点按钮', () => {
    render(<TicketActions ticket={ticket} busy={false} operate={vi.fn()} />);
    expect(screen.getByRole('button', { name: /同\s*意/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /驳\s*回/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /回\s*退/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /撤\s*回/ })).toBeNull();
  });
  it('只读用户不展示处理操作', () => {
    render(<TicketActions ticket={{ ...ticket, tasks: ticket.tasks.map((task) => ({ ...task, can_operate: false })) }} busy={false} operate={vi.fn()} />);
    expect(screen.queryByRole('button')).toBeNull();
  });
  it('确认时提交真实意见及对应任务', async () => {
    const operate = vi.fn().mockResolvedValue(true);
    render(<TicketActions ticket={ticket} busy={false} operate={operate} />);
    fireEvent.click(screen.getByRole('button', { name: /同\s*意/ }));
    expect(operate).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('处理意见'), { target: { value: '核验通过' } });
    fireEvent.click(screen.getByRole('button', { name: /确\s*认/ }));
    await waitFor(() => expect(operate).toHaveBeenCalledWith('approve', ticket.tasks[0], expect.objectContaining({ opinion: '核验通过' })));
  });
  it('按打开时的任务选择接收人，权限刷新后禁止确认', async () => {
    const operate = vi.fn().mockResolvedValue(true);
    const record = {
      ...ticket,
      tasks: [
        { ...ticket.tasks[0], allowed_actions: ['transfer'] },
        { ...ticket.tasks[0], id: 3, node_id: 'handle', node_name: '服务处理', allowed_actions: ['transfer'] },
      ],
    };
    const { rerender } = render(<TicketActions ticket={record} busy={false} operate={operate} />);
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '处理任务' }));
    fireEvent.click(screen.getByText('服务处理'));
    fireEvent.mouseEnter(screen.getByRole('button', { name: '更多操作' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: '转交' }));
    const confirm = await screen.findByRole('button', { name: '确认转交' });
    expect(confirm).toHaveProperty('disabled', true);
    fireEvent.click(await screen.findByRole('button', { name: '选择接收人 1/3' }));
    expect(confirm).toHaveProperty('disabled', false);
    rerender(<TicketActions ticket={{ ...record, tasks: record.tasks.slice(0, 1) }} busy={false} operate={operate} />);
    expect(confirm).toHaveProperty('disabled', true);
    fireEvent.click(confirm);
    expect(operate).not.toHaveBeenCalled();
  });
});

it('节点必填意见为空或全空白时不得提交，即点保存也需确认', async () => {
  const operate = vi.fn().mockResolvedValue(true);
  const task = { ...ticket.tasks[0], allowed_actions: ['save'], required_opinion_actions: ['save'] };
  render(<TicketActions ticket={{ ...ticket, tasks: [task] }} busy={false} operate={operate} />);
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  const confirm = await screen.findByRole('button', { name: /确认保\s*存/ });
  const input = screen.getByLabelText('处理意见');
  expect(confirm).toHaveProperty('disabled', true);
  fireEvent.change(input, { target: { value: '  \n  ' } });
  fireEvent.click(confirm);
  expect(operate).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: '  保存原因  ' } });
  fireEvent.click(confirm);
  await waitFor(() => expect(operate).toHaveBeenCalledWith('save', task, expect.objectContaining({ opinion: '保存原因' })));
});

it('回退选择已有完成记录的节点，权限刷新后不再允许确认', async () => {
  const operate = vi.fn().mockResolvedValue(true);
  const task = {
    ...ticket.tasks[0],
    allowed_actions: ['return'],
    required_opinion_actions: ['return'],
    return_targets: [{ node_id: 'submit', name: '提单', completed_at: '2026-11-19T01:00:00Z' }],
  };
  const record = { ...ticket, tasks: [task] };
  const { rerender } = render(<TicketActions ticket={record} busy={false} operate={operate} />);
  fireEvent.click(screen.getByRole('button', { name: /^回\s*退$/ }));
  const button = await screen.findByRole('button', { name: /确认回\s*退/ });
  fireEvent.change(screen.getByLabelText('处理意见'), { target: { value: '需补充内容' } });
  expect(button).toHaveProperty('disabled', true);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '回退节点' }));
  fireEvent.click(await screen.findByText('提单', { selector: '.ant-select-item-option-content span' }));
  expect(button).toHaveProperty('disabled', false);
  rerender(<TicketActions ticket={{ ...record, tasks: [{ ...task, can_operate: false }] }} busy={false} operate={operate} />);
  expect(button).toHaveProperty('disabled', true);
  fireEvent.click(button);
  expect(operate).not.toHaveBeenCalled();
  rerender(<TicketActions ticket={record} busy={false} operate={operate} />);
  fireEvent.click(button);
  await waitFor(() => expect(operate).toHaveBeenCalledWith('return', task, {
    opinion: '需补充内容',
    return_node_id: 'submit',
  }));
});

it('重新打开确认说明会从提单再走一轮', async () => {
  render(<TicketActions ticket={{ ...ticket, tasks: [], allowed_actions: ['reopen'] }} busy={false} operate={vi.fn()} />);
  fireEvent.mouseEnter(screen.getByRole('button', { name: '更多操作' }));
  fireEvent.click(await screen.findByRole('menuitem', { name: '重新打开' }));
  expect(await screen.findByText('重新打开会从提单再走一轮，原来的流转记录仍保留。')).toBeTruthy();
});

it('撤回确认说明工单会变为撤销', async () => {
  render(<TicketActions ticket={{ ...ticket, allowed_actions: ['withdraw'] }} busy={false} operate={vi.fn()} />);
  fireEvent.mouseEnter(screen.getByRole('button', { name: '更多操作' }));
  fireEvent.click(await screen.findByRole('menuitem', { name: '撤回' }));
  expect(await screen.findByText('撤回后工单变为撤销，未完成的流程会停止。')).toBeTruthy();
});

it('驳回确认说明不会自动退回', () => {
  const task = { ...ticket.tasks[0], allowed_actions: ['approve', 'reject'] };
  render(<TicketActions ticket={{ ...ticket, tasks: [task] }} busy={false} operate={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: /驳\s*回/ }));
  expect(screen.getByText('驳回只记录这个节点的结果，流程仍按设计继续，不会自动退回。要退回上一节点，请使用「回退」。')).toBeTruthy();
});

it('处理操作在前，驳回紧挨同意', () => {
  const task = {
    ...ticket.tasks[0],
    allowed_actions: ['approve', 'reject', 'return', 'save', 'transfer', 'urge'],
    return_targets: [{ node_id: 'submit', name: '提单', completed_at: '2026-11-19T01:00:00Z' }],
    action_display: [{ action: 'transfer', label: '分派' }],
  };
  render(<TicketActions ticket={{ ...ticket, tasks: [task] }} busy={false} operate={vi.fn()} />);
  const bar = screen.getByRole('group', { name: '工单操作' });
  expect(within(bar).getAllByRole('button').map(button => button.textContent?.replaceAll(' ', ''))).toEqual(['保存', '分派', '回退', '更多操作', '驳回', '同意']);
});

it('按照配置顺序渲染获准操作，重命名同意仍需填写意见并提交原动作', async () => {
  const operate = vi.fn().mockResolvedValue(true);
  const task = { ...ticket.tasks[0], allowed_actions: ['approve', 'reject', 'return'], required_opinion_actions: ['approve'], action_display: [
    { action: 'approve', label: '批准申请' }, { action: 'transfer', label: '未获权限' },
    { action: 'return', label: '没有可退节点' }, { action: 'reject', label: '拒绝申请' },
  ] };
  render(<TicketActions ticket={{ ...ticket, tasks: [task] }} busy={false} operate={operate} />);
  const bar = screen.getByRole('group', { name: '工单操作' });
  expect(within(bar).getAllByRole('button').map(button => button.textContent)).toEqual(['批准申请', '拒绝申请']);
  fireEvent.click(within(bar).getByRole('button', { name: '批准申请' }));
  expect(await screen.findByRole('dialog', { name: '批准申请工单' })).toBeTruthy();
  const confirm = screen.getByRole('button', { name: '确认批准申请' });
  fireEvent.change(screen.getByLabelText('处理意见'), { target: { value: '   ' } });
  expect(confirm).toHaveProperty('disabled', true);
  fireEvent.click(confirm);
  expect(operate).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('处理意见'), { target: { value: '核验通过' } });
  fireEvent.click(confirm);
  await waitFor(() => expect(operate).toHaveBeenCalledWith('approve', task, { opinion: '核验通过' }));
});

it('切换并行任务后仅使用当前任务配置，只读提单人的全局按钮使用工单配置', async () => {
  const first = { ...ticket.tasks[0], action_display: [{ action: 'approve', label: '初审通过' }, { action: 'withdraw', label: '撤回初审工单' }] };
  const second = { ...ticket.tasks[0], id: 3, node_name: '服务复核', action_display: [{ action: 'approve', label: '复核通过' }] };
  const record = { ...ticket, tasks: [first, second], allowed_actions: ['withdraw'], action_display: [{ action: 'withdraw', label: '撤回对外申请' }] };
  const { rerender } = render(<TicketActions ticket={record} busy={false} operate={vi.fn()} />);
  const bar = screen.getByRole('group', { name: '工单操作' });
  expect(within(bar).getByRole('button', { name: '初审通过' })).toBeTruthy();
  expect(within(bar).getByRole('button', { name: '撤回初审工单' })).toBeTruthy();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '处理任务' }));
  fireEvent.click(screen.getByText('服务复核'));
  expect(within(bar).getByRole('button', { name: '复核通过' })).toBeTruthy();
  expect(within(bar).queryByRole('button', { name: /撤回初审工单|撤回对外申请/ })).toBeNull();
  rerender(<TicketActions ticket={{ ...record, tasks: record.tasks.map(task => ({ ...task, can_operate: false })) }} busy={false} operate={vi.fn()} />);
  expect(within(bar).getByRole('button', { name: '撤回对外申请' })).toBeTruthy();
  expect(within(bar).queryByRole('button', { name: /初审通过|复核通过/ })).toBeNull();
});
