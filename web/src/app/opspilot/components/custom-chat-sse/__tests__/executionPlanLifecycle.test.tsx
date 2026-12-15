// @vitest-environment jsdom
import React from 'react';
import { cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ExecutionPlanPanel } from '@bk-lite/chat-content/ui';
import { applyPlannedExecutionActivity, type PlannedExecutionStepData } from '@bk-lite/chat-content/plannedExecution';

afterEach(cleanup);

it('执行、重新规划和待确认期间保持展开，终止后收拢并保留可回溯的未确认步骤', () => {
  const steps: PlannedExecutionStepData[] = [{
    step_index: 1,
    total_steps: 1,
    objective: '核验结果',
    status: 'running',
    toolCallIds: ['check'],
  }];
  const tools = [{ id: 'check', name: '查看状态' }];
  const props = {
    steps,
    tools,
    analysis: '先读取当前状态。',
    renderTools: (items: typeof tools) => items.map(item => <span key={item.id}>{item.name}</span>),
  };
  const view = render(<ExecutionPlanPanel {...props} isStreaming />);
  const plan = () => view.getByRole('button', { name: /^执行计划/ });
  expect(plan().getAttribute('aria-expanded')).toBe('true');
  expect(view.getByText('先读取当前状态。')).toBeTruthy();
  expect(view.getByText('查看状态')).toBeTruthy();

  view.rerender(<ExecutionPlanPanel {...props} isStreaming planning="replanning" />);
  expect(plan().textContent).toContain('正在重新规划');
  expect(plan().getAttribute('aria-expanded')).toBe('true');

  view.rerender(<ExecutionPlanPanel {...props} waitingForConfirmation />);
  expect(plan().textContent).toContain('待确认');
  expect(plan().getAttribute('aria-expanded')).toBe('true');

  view.rerender(<ExecutionPlanPanel {...props} />);
  expect(plan().getAttribute('aria-expanded')).toBe('false');
  expect(plan().textContent).toContain('部分步骤尚无结果');
  expect(view.queryByText('先读取当前状态。')).toBeNull();
  fireEvent.click(plan());
  expect(view.getByText('先读取当前状态。')).toBeTruthy();
  expect(view.getByText('尚无步骤结果')).toBeTruthy();
});

it('以作业任务状态显示结论，保留预检步骤以及可操作的确认阶段', () => {
  const steps: PlannedExecutionStepData[] = [{
    step_index: 1,
    total_steps: 1,
    objective: '预检目标状态',
    status: 'done',
    toolCallIds: [],
  }];
  const renderPlan = (waitingForConfirmation = false) => (
    <>
      <ExecutionPlanPanel
        steps={steps}
        renderTools={() => null}
        waitingForConfirmation={waitingForConfirmation}
        outcome={{ status: 'not_submitted', reason: '需要更多证据。' }}
      />
      <p>需要更多证据。</p>
    </>
  );
  const view = render(renderPlan());
  const plan = () => view.getByRole('button', { name: /^执行计划/ });
  expect(plan().textContent).toContain('未提交作业');
  expect(plan().textContent).not.toContain('已完成 1 步');
  expect(plan().getAttribute('aria-expanded')).toBe('false');
  expect(view.getAllByText('需要更多证据。')).toHaveLength(1);
  fireEvent.click(plan());
  expect(view.getByRole('button', { name: '步骤 1 预检目标状态' }).textContent).toContain('已完成');
  expect(view.getAllByText('需要更多证据。')).toHaveLength(1);

  fireEvent.click(plan());
  view.rerender(renderPlan(true));
  expect(plan().textContent).toContain('待确认');
  expect(plan().getAttribute('aria-expanded')).toBe('true');
  view.rerender(renderPlan());
  expect(plan().textContent).toContain('未提交作业');
  expect(plan().getAttribute('aria-expanded')).toBe('false');
});

it('只有任务状态时直接显示状态', () => {
  const view = render(<ExecutionPlanPanel renderTools={() => null} outcome={{ status: 'verification_failed' }} />);
  expect(view.getByText('执行计划 · 核验未通过')).toBeTruthy();
  expect(view.queryByRole('button')).toBeNull();
});

it('报告活动显示在对应执行步骤，阶段结束后仍可回看步骤', () => {
  const analysisStep: PlannedExecutionStepData = {
    step_index: 2, total_steps: 3, objective: '分析报告数据', status: 'running', toolCallIds: [],
  };
  const publishStep: PlannedExecutionStepData = {
    step_index: 3, total_steps: 3, objective: '生成可下载报告', status: 'running', toolCallIds: [],
  };
  const analysis = applyPlannedExecutionActivity(2, undefined, { step_index: 2, activity: 'analyzing_report', task_id: 137 }, 100);
  const publishing = applyPlannedExecutionActivity(3, undefined, { step_index: 3, activity: 'publishing_report', task_id: 137 }, 200);
  const view = render(<ExecutionPlanPanel steps={[analysisStep]} renderTools={() => null} isStreaming activity={analysis} />);
  expect(view.getByRole('status').textContent).toContain('正在分析作业 #137 的结果');
  expect(view.queryByText('等待工具调用…')).toBeNull();

  view.rerender(<ExecutionPlanPanel steps={[{ ...analysisStep, status: 'done' }, publishStep]} renderTools={() => null} isStreaming activity={publishing} />);
  expect(view.getByRole('status').textContent).toContain('正在发布作业 #137 的报告');

  view.rerender(<ExecutionPlanPanel steps={[{ ...publishStep, status: 'done' }]} renderTools={() => null} />);
  const plan = view.getByRole('button', { name: /^执行计划/ });
  expect(plan.getAttribute('aria-expanded')).toBe('false');
  fireEvent.click(plan);
  expect(view.getByText('生成可下载报告', { exact: false })).toBeTruthy();
  expect(view.queryByRole('status')).toBeNull();
});
