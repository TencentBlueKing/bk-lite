// @vitest-environment jsdom
import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import ChatTurnStatus from '../src/ChatTurnStatus';
import { deriveChatTurnStatus } from '../src/chatTurnStatusState';
import { applyChatContentEvent, JOB_SUBMITTED_EVENT } from '../src/events';
import { applyPlannedExecutionActivity } from '../src/plannedExecution';

afterEach(cleanup);

it('keeps the live phase before a plan arrives and does not turn a draft into a submission', () => {
  expect(deriveChatTurnStatus({ active: true })?.phase).toBe('working');
  expect(deriveChatTurnStatus({ active: true, currentTool: 'job_mgmt_run_custom' })?.phase).toBe('preparing_job');
  expect(deriveChatTurnStatus({ active: true, submittedConfirmation: true })?.phase).toBe('submitting_job');
  expect(deriveChatTurnStatus({ active: false, waitingForTarget: true })?.phase).toBe('awaiting_target');
  expect(deriveChatTurnStatus({ active: false, waitingForConfirmation: true })?.phase).toBe('awaiting_confirmation');
});

it('uses the server submission event and confirms completion only from the matching receipt', () => {
  const empty = {};
  expect(applyChatContentEvent(empty, JOB_SUBMITTED_EVENT, { task_id: '12' }, 100)).toBe(empty);
  expect(applyChatContentEvent(empty, JOB_SUBMITTED_EVENT, { task_id: 0 }, 100)).toBe(empty);
  const { jobSubmitted } = applyChatContentEvent(empty, JOB_SUBMITTED_EVENT, { task_id: 12 }, 100);
  expect(jobSubmitted).toEqual({ task_id: 12, received_at: 100 });
  const active = { active: true, jobSubmitted, jobOutputs: [{ task_id: 11, status: '成功', targets: [] }] };
  expect(deriveChatTurnStatus(active)).toEqual({ phase: 'waiting_for_job', taskId: 12, startedAt: 100 });
  expect(deriveChatTurnStatus({ ...active, active: false })).toEqual({ phase: 'unconfirmed', taskId: 12 });
  const finished = { ...active, jobOutputs: [{ task_id: 12, status: '成功', targets: [] }] };
  expect(deriveChatTurnStatus(finished)?.phase).toBe('checking_result');
  expect(deriveChatTurnStatus({ ...finished, active: false })).toBeNull();
  expect(deriveChatTurnStatus({ ...finished, active: false, jobOutcome: { task_id: 11, status: 'unconfirmed' } })).toBeNull();
  expect(deriveChatTurnStatus({ ...finished, active: false, hasUnconfirmedOutcome: true })).toEqual({ phase: 'unconfirmed' });
});

it('renders the current stage and elapsed wait without announcing each tick', () => {
  const view = render(<ChatTurnStatus
    state={{ phase: 'waiting_for_job', taskId: 12, startedAt: Date.now() - 15_500 }}
    onViewProcess={() => {}}
  />);
  expect(view.getByRole('status').textContent).toContain('作业 #12 已下发');
  expect(view.getByRole('timer').getAttribute('aria-live')).toBe('off');
  expect(view.getByRole('button', { name: '查看过程' })).toBeTruthy();
  view.rerender(<ChatTurnStatus
    state={{ phase: 'awaiting_confirmation' }}
    onViewConfirmation={() => {}}
  />);
  expect(view.getByRole('status').textContent).toBe('等待你确认');
  expect(view.queryByRole('timer')).toBeNull();
  expect(view.getByRole('button', { name: '查看确认' })).toBeTruthy();
  view.rerender(<ChatTurnStatus state={null} />);
  expect(view.queryByRole('status')).toBeNull();
});

it.each([
  ['analyzing_report', '正在分析报告数据'],
  ['publishing_report', '正在生成可下载报告'],
])('shows %s for the active report step', (activity, label) => {
  const reportActivity = { step_index: 2, task_id: 137, activity };
  expect(applyPlannedExecutionActivity(1, undefined, reportActivity, 100)).toBeUndefined();
  const plannedExecutionActivity = applyPlannedExecutionActivity(2, undefined, reportActivity, 100);
  const state = deriveChatTurnStatus({ active: true, plannedExecutionActivity });
  expect(state).toEqual({ phase: activity, startedAt: 100 });
  const view = render(<ChatTurnStatus state={state} />);
  expect(view.getByRole('status').textContent).toBe(label);
  expect(deriveChatTurnStatus({ active: false, plannedExecutionActivity })).toBeNull();
});
