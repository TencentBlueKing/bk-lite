'use client';

import React, { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { RightOutlined } from '@ant-design/icons';
import { hasSubmittedJobResult } from './chatTurnStatusState';
import { JobExecutionDetailsContent } from './JobExecutionDetails';
import type { ChatContentState } from './events';
import { useTranslation } from './host';
import JobFollowupProgress from './JobFollowupProgress';
import type { PlannedExecutionActivity, PlannedExecutionStepData, PlannedStepStatus } from './plannedExecution';

const noSteps: PlannedExecutionStepData[] = [];

export const normalizeThinkingText = (text?: string) => (text || '').replace(/<\/?think>/gi, '').trim();

export default function ExecutionPlanPanel<T extends { id: string }>({
  steps = noSteps,
  tools = [],
  renderTools,
  analysis,
  isAnalyzing = false,
  isStreaming = false,
  waitingForConfirmation = false,
  planning,
  activity,
  outputs,
  jobSubmitted,
  failures,
  outcome,
  revealRequest,
  children,
}: {
  steps?: PlannedExecutionStepData[];
  tools?: T[];
  renderTools: (tools: T[], isRunning: boolean) => ReactNode;
  analysis?: string;
  isAnalyzing?: boolean;
  isStreaming?: boolean;
  waitingForConfirmation?: boolean;
  planning?: 'planning' | 'replanning';
  activity?: PlannedExecutionActivity;
  outputs?: ChatContentState['jobOutputs'];
  jobSubmitted?: ChatContentState['jobSubmitted'];
  failures?: ChatContentState['jobFollowupFailures'];
  outcome?: ChatContentState['jobTaskOutcome'];
  revealRequest?: number;
  children?: ReactNode;
}): React.JSX.Element | null {
  const { t } = useTranslation();
  const panelId = useId();
  const analysisRef = useRef<HTMLDivElement | null>(null);
  const openByPhase = isStreaming || waitingForConfirmation;
  const [expanded, setExpanded] = useState(openByPhase);
  const [stepToggles, setStepToggles] = useState<Record<number, boolean>>({});
  useEffect(() => {
    setExpanded(openByPhase);
  }, [openByPhase]);
  useEffect(() => {
    if (revealRequest) setExpanded(true);
  }, [revealRequest]);
  const readableAnalysis = normalizeThinkingText(analysis);
  useEffect(() => {
    if (isAnalyzing && expanded && analysisRef.current) {
      analysisRef.current.scrollTop = analysisRef.current.scrollHeight;
    }
  }, [expanded, isAnalyzing, readableAnalysis]);

  const hasDetails = Boolean(steps.length || tools.length || outputs?.length || failures?.length || readableAnalysis || isAnalyzing || planning || children);
  const submittedWithoutResult = jobSubmitted && !hasSubmittedJobResult(jobSubmitted, outputs, outcome);
  if (!hasDetails && !outcome && !submittedWithoutResult) return null;

  const running = steps.find(step => isStreaming && step.status === 'running');
  const liveStepIndex = running?.step_index ?? (openByPhase ? steps[steps.length - 1]?.step_index : undefined);
  const done = steps.filter(step => step.status === 'done').length;
  const failed = steps.filter(step => step.status === 'failed').length;
  const skipped = steps.filter(step => step.status === 'skipped').length;
  let summary = '';
  if (waitingForConfirmation) {
    summary = t('chat.executionPlan.waiting', '待确认');
  } else if (!isStreaming && jobSubmitted && (
    submittedWithoutResult || (outcome?.task_id === jobSubmitted.task_id && outcome.status === 'unconfirmed')
  )) {
    summary = t('chat.turnStatus.unconfirmed_job', undefined, { id: jobSubmitted.task_id });
  } else if (outcome) {
    summary = t(`chat.executionPlan.outcome.${outcome.status}`);
  } else if (isStreaming && planning === 'replanning') {
    summary = t('chat.executionPlan.replanning', '正在重新规划');
  } else if (isStreaming && planning === 'planning') {
    summary = t('chat.executionPlan.planning', '正在规划');
  } else if (running) {
    if (running.total_steps > 1) {
      summary = t('chat.plannedStep.summaryRunning', '步骤 {current}/{total}', { current: running.step_index, total: running.total_steps });
    }
  } else if (steps.some(step => step.status === 'waiting')) {
    summary = t('chat.executionPlan.waiting', '待确认');
  } else if (steps.some(step => step.status === 'unconfirmed' || step.status === 'running')) {
    summary = t('chat.executionPlan.incomplete', '部分步骤尚无结果');
  } else if (failed || skipped) {
    summary = t('chat.plannedStep.summaryPartial', '完成 {done} 步{failed}{skipped}', {
      done,
      failed: failed ? t('chat.plannedStep.summaryFailed', ' · {count} 步失败', { count: failed }) : '',
      skipped: skipped ? t('chat.plannedStep.summarySkipped', ' · {count} 步跳过', { count: skipped }) : '',
    });
  } else if (steps.length) {
    summary = t('chat.plannedStep.summaryDone', '已完成 {count} 步', { count: done });
  }

  const title = t('chat.plannedStep.planTitle', '执行计划');
  if (!hasDetails) {
    return <div data-chat-execution-plan className="my-1.5 py-1 text-xs text-[var(--color-text-2)]">{title} · {summary}</div>;
  }

  const toolById = new Map(tools.map(tool => [tool.id, tool]));
  const stepByToolId = new Map<string, number>();
  for (const step of steps) {
    for (const id of step.toolCallIds) stepByToolId.set(id, step.step_index);
  }
  const receiptsByStep = new Map<number, NonNullable<ChatContentState['jobOutputs']>>();
  const stepByTaskId = new Map<number, number | undefined>();
  const looseReceipts: NonNullable<ChatContentState['jobOutputs']> = [];
  for (const receipt of outputs || []) {
    const index = receipt.tool_call_id ? stepByToolId.get(receipt.tool_call_id) : undefined;
    if (!stepByTaskId.has(receipt.task_id)) {
      stepByTaskId.set(receipt.task_id, index);
    } else if (stepByTaskId.get(receipt.task_id) !== index) {
      stepByTaskId.set(receipt.task_id, undefined);
    }
    if (index === undefined) {
      looseReceipts.push(receipt);
    } else {
      const receipts = receiptsByStep.get(index) || [];
      receipts.push(receipt);
      receiptsByStep.set(index, receipts);
    }
  }
  const looseTools = tools.filter(tool => !stepByToolId.has(tool.id));
  const looseFailures = failures?.filter(failure => stepByTaskId.get(failure.task_id) === undefined);
  const stepStatusLabel = (status: PlannedStepStatus) => {
    switch (status) {
      case 'failed': return t('chat.plannedStep.failed', '失败');
      case 'skipped': return t('chat.plannedStep.skipped', '已跳过');
      case 'waiting': return t('chat.executionPlan.waiting', '待确认');
      case 'done': return t('chat.plannedStep.done', '已完成');
      case 'running':
        if (waitingForConfirmation) return t('chat.executionPlan.waiting', '待确认');
        return isStreaming ? t('chat.plannedStep.running', '执行中') : t('chat.plannedStep.unconfirmed', '尚无步骤结果');
      case 'unconfirmed': return t('chat.plannedStep.unconfirmed', '尚无步骤结果');
    }
  };

  return (
    <div data-chat-execution-plan className="my-1.5 min-w-0">
      <button
        type="button"
        data-execution-plan-toggle
        aria-controls={panelId}
        aria-expanded={expanded}
        onClick={() => setExpanded(value => !value)}
        className="-ml-1 inline-flex max-w-full cursor-pointer flex-wrap items-center gap-x-1.5 rounded border-0 bg-transparent px-1 py-1 text-left text-xs text-[var(--color-text-2)] hover:bg-[var(--color-fill-1)]"
      >
        <RightOutlined aria-hidden="true" className={`text-[9px] transition-transform motion-reduce:transition-none ${expanded ? 'rotate-90' : ''}`} />
        {title}
        {summary && <span>· {summary}</span>}
        {!!outputs?.length && <span>· {t('chat.jobProcess.jobCount', undefined, { count: outputs.length })}</span>}
        {!!failures?.length && <span>· {t('chat.jobProcess.failureCount', undefined, { count: failures.length })}</span>}
      </button>
      <div id={panelId} hidden={!expanded} className="ml-1 mt-1.5 min-w-0 space-y-2 border-l-2 border-[var(--color-fill-3)] pl-3 text-xs text-[var(--color-text-2)]">
        {expanded && (
          <>
            {(readableAnalysis || isAnalyzing) && (
              <div>
                <div className="mb-1 font-medium">{t('chat.executionPlan.analysis', '分析')}</div>
                <div ref={analysisRef} className="max-h-44 overflow-y-auto whitespace-pre-wrap break-words">
                  {readableAnalysis || t('chat.executionPlan.analyzing', '正在分析…')}
                </div>
              </div>
            )}
            {children}
            {steps.map(step => {
              const index = step.step_index;
              const active = running?.step_index === index;
              const open = stepToggles[index] ?? (liveStepIndex === index);
              const stepTools = step.toolCallIds.map(id => toolById.get(id)).filter((tool): tool is T => Boolean(tool));
              const stepReceipts = receiptsByStep.get(index);
              const stepFailures = failures?.filter(failure => stepByTaskId.get(failure.task_id) === index);
              const stepActivity = active && activity?.stepIndex === index ? activity : undefined;
              const status = stepStatusLabel(step.status);
              const hasStepDetails = Boolean(stepActivity || step.error || step.reusedPriorResult || stepTools.length || stepReceipts?.length || stepFailures?.length);
              return (
                <div key={index}>
                  <button
                    type="button"
                    aria-controls={`${panelId}-${index}`}
                    aria-expanded={open}
                    aria-label={t('chat.plannedStep.stepAria', '步骤 {index} {objective}', { index, objective: step.objective })}
                    onClick={() => setStepToggles(toggles => ({ ...toggles, [index]: !open }))}
                    className="flex w-full cursor-pointer items-start gap-1.5 rounded border-0 bg-transparent py-0.5 text-left text-xs leading-5 hover:bg-[var(--color-fill-1)]"
                  >
                    <RightOutlined aria-hidden="true" className={`mt-1.5 shrink-0 text-[9px] transition-transform motion-reduce:transition-none ${open ? 'rotate-90' : ''}`} />
                    <span className={`min-w-0 flex-1 ${step.status === 'done' && !open ? 'truncate' : 'break-words'}`}>
                      {step.total_steps > 1 && `${t('chat.plannedStep.stepTitle', '步骤 {index}/{total}', { index, total: step.total_steps })} · `}
                      {step.objective}
                    </span>
                    <span className={step.status === 'failed' ? 'shrink-0 text-[var(--color-error)]' : 'shrink-0 text-[var(--color-text-2)]'}>{status}</span>
                  </button>
                  <div id={`${panelId}-${index}`} hidden={!open} className="space-y-2 pb-1 pl-4">
                    {open && (
                      <>
                        {stepActivity && <JobFollowupProgress progress={stepActivity} />}
                        {step.error && <p className="m-0 break-words">{step.error}</p>}
                        {step.reusedPriorResult && <p className="m-0">{t('chat.plannedStep.reusedPrior', '复用上一步结果')}</p>}
                        {!!stepTools.length && renderTools(stepTools, active)}
                        <JobExecutionDetailsContent outputs={stepReceipts} failures={stepFailures} />
                        {!hasStepDetails && active && (
                          <span>{t('chat.plannedStep.waitingTool', '等待工具调用…')}</span>
                        )}
                        {!hasStepDetails && !active && step.status === 'done' && (
                          <span>{t('chat.plannedStep.noToolCall', '本步无工具调用')}</span>
                        )}
                      </>
                    )}
                  </div>
                </div>
              );
            })}
            {!!looseTools.length && renderTools(looseTools, isStreaming)}
            <JobExecutionDetailsContent outputs={looseReceipts} failures={looseFailures} />
          </>
        )}
      </div>
    </div>
  );
}
