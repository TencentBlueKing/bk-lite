'use client';

import React, { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { RightOutlined } from '@ant-design/icons';
import { hasSubmittedJobResult } from './chatTurnStatusState';
import { JobExecutionDetailsContent } from './JobExecutionDetails';
import type { ChatContentState } from './events';
import { useTranslation } from './host';
import ActivityRow, { recordedTool, type ActivityTool } from './ActivityRow';
import { catalogSummaries, openApiOuterLabel, type OpenApiMetadata } from './openApiCallLabel';
import { foldPptSkillToolCalls, type PptSkillToolCall } from './pptSkillToolFold';
import { ChatMarkdown } from './Markdown';
import { activitySegments, type TimelineChunk } from './timeline';
import { ConversationActions } from './ConversationActions';
import JobFollowupProgress from './JobFollowupProgress';
import type { PlannedExecutionActivity, PlannedExecutionStepData, PlannedStepStatus } from './plannedExecution';

const noSteps: PlannedExecutionStepData[] = [];

export const normalizeThinkingText = (text?: string) => (text || '').replace(/<\/?think>/gi, '').trim();

function ActivitySection({ inline, live, openByPhase, revealRequest, heading, children }: {
  inline: boolean;
  live: boolean;
  openByPhase: boolean;
  revealRequest?: number;
  heading: ReactNode;
  children: () => ReactNode;
}) {
  const panelId = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(openByPhase);
  useEffect(() => setExpanded(openByPhase), [openByPhase]);
  useEffect(() => {
    if (revealRequest) setExpanded(true);
  }, [revealRequest]);
  return (
    <div onKeyDown={event => {
      if (event.key !== 'Escape' || !inline || live || !expanded || event.defaultPrevented) return;
      event.preventDefault();
      event.stopPropagation();
      setExpanded(false);
      toggle.current?.focus({ preventScroll: true });
    }}>
      {!live && <button
        ref={toggle}
        type="button"
        data-execution-plan-toggle
        aria-controls={panelId}
        aria-expanded={expanded}
        onClick={() => setExpanded(value => !value)}
        className="-ml-1 inline-flex max-w-full cursor-pointer flex-wrap items-center gap-x-1.5 rounded border-0 bg-transparent px-1 py-1 text-left text-xs text-[var(--color-text-2)] hover:bg-[var(--color-fill-1)]"
      >
        {!inline && <RightOutlined aria-hidden="true" className={`text-[9px] transition-transform motion-reduce:transition-none ${expanded ? 'rotate-90' : ''}`} />}
        {heading}
        {inline && <RightOutlined aria-hidden className="bk-activity-chevron shrink-0 text-[10px] transition-transform motion-reduce:transition-none" />}
      </button>}
      <div id={panelId} hidden={!live && !expanded} className={inline
        ? 'bk-activity-items min-w-0 text-[13px] text-[var(--color-text-2)]'
        : 'ml-1 mt-1.5 min-w-0 space-y-2 border-l-2 border-[var(--color-fill-3)] pl-3 text-xs text-[var(--color-text-2)]'}>
        {(live || expanded) && children()}
      </div>
    </div>
  );
}

function openApiCallLabel(tool: ActivityTool, summaries: Map<string, string>) {
  return openApiOuterLabel(tool, summaries) ?? (tool.name === 'openapi_http' ? 'openapi_http' : undefined);
}

function openApiToolsLabel(tools: ActivityTool[], summaries: Map<string, string>) {
  if (!tools.length || tools.some(tool => tool.name !== 'openapi_http')) return undefined;
  const labels: string[] = [];
  for (const tool of tools) {
    const label = openApiCallLabel(tool, summaries);
    if (label && !labels.includes(label)) labels.push(label);
  }
  return labels.join('、') || undefined;
}

function adjacentCalls(tools: ActivityTool[], summaries: Map<string, string>) {
  const groups: ActivityTool[][] = [];
  for (const tool of tools) {
    const previous = groups[groups.length - 1];
    const sameOpenApi = tool.name !== 'openapi_http' || !previous
      || openApiCallLabel(tool, summaries) === openApiCallLabel(previous[0], summaries);
    if (previous && sameOpenApi && tool.name && previous[0].name === tool.name &&
      ((tool.name === 'openapi_http') || (tool.status !== 'error' && previous[0].status !== 'error' &&
        tool.status !== 'skipped' && previous[0].status !== 'skipped'))) {
      previous.push(tool);
    } else {
      groups.push([tool]);
    }
  }
  return groups;
}

export default function ExecutionPlanPanel<T extends ActivityTool>({
  inline = false,
  elapsedMs,
  chunks,
  steps: rawSteps = noSteps,
  tools: rawTools = [],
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
  inline?: boolean;
  elapsedMs?: number;
  chunks?: TimelineChunk[];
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
  const [stepToggles, setStepToggles] = useState<Record<number, boolean>>({});
  const readableAnalysis = normalizeThinkingText(analysis);
  useEffect(() => {
    if (isAnalyzing && analysisRef.current) {
      analysisRef.current.scrollTop = analysisRef.current.scrollHeight;
    }
  }, [isAnalyzing, readableAnalysis]);

  const tools = useMemo(() => {
    const metadata = new Map<string, OpenApiMetadata>();
    for (const step of rawSteps) {
      if (step.openapi && step.toolCallIds.length === 1) metadata.set(step.toolCallIds[0], step.openapi);
    }
    return rawTools.map(tool => {
      const openapi = metadata.get(tool.id);
      return recordedTool(openapi ? { ...tool, openapi } : tool);
    });
  }, [rawSteps, rawTools]);
  const toolById = new Map(tools.map(tool => [tool.id, tool]));
  const steps = rawSteps.map(step => {
    if (step.status !== 'done' || step.toolCallIds.length !== 1) return step;
    const status = toolById.get(step.toolCallIds[0])?.status;
    if (status === 'error' || status === 'skipped') {
      return { ...step, status: status === 'error' ? 'failed' as const : 'skipped' as const };
    }
    return step;
  });
  const hasNotes = inline && chunks?.some(chunk => chunk.type !== 'toolCalls' && chunk.content.trim());
  const hasDetails = Boolean(hasNotes || steps.length || tools.length || outputs?.length || failures?.length || readableAnalysis || isAnalyzing || planning || children);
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

  const live = inline && isStreaming && !waitingForConfirmation;
  const showDuration = inline && !openByPhase && elapsedMs != null && Number.isFinite(elapsedMs) && elapsedMs >= 1000;
  const seconds = showDuration ? Math.floor(elapsedMs / 1000) : 0;
  const duration = seconds >= 60
    ? t('activity.minutes', undefined, { minutes: Math.floor(seconds / 60), seconds: seconds % 60 })
    : t('activity.duration', undefined, { seconds });
  const title = t('chat.plannedStep.planTitle', '执行过程');
  if (!hasDetails) {
    return <div data-chat-execution-plan className="my-1.5 py-1 text-xs text-[var(--color-text-2)]">{title} · {summary}</div>;
  }

  const summaries = catalogSummaries(tools);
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
  const segments = activitySegments(inline && chunks ? chunks : [], steps, looseTools, step => {
    // The live harness wraps each tool in a single step. Keep real objectives and receipts separate.
    if (!inline || step.toolCallIds.length !== 1 || step.error || step.reusedPriorResult ||
      step.status !== 'done' && step.status !== 'running' && !(step.status === 'failed' && step.objective === 'openapi_http') || activity?.stepIndex === step.step_index ||
      receiptsByStep.has(step.step_index) || (waitingForConfirmation && step.status === 'running')) return;
    const tool = toolById.get(step.toolCallIds[0]);
    if (!tool || tool.name !== step.objective) return;
    if (step.status === 'failed') return { ...tool, status: 'error' };
    if (tool.status === 'error') return;
    return { ...tool, status: step.status === 'done' ? 'completed' : 'running' };
  });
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

  const inlineTools = (calls: T[]): ActivityTool[] => {
    if (!calls.every((tool): tool is T & PptSkillToolCall => Boolean(tool.name && tool.status))) return calls;
    return foldPptSkillToolCalls(calls, {
      name: t('chat.toolCall.pptSkill'),
      action: t('chat.toolCall.pptSkillAction'),
    });
  };
  const showSummary = !showDuration || failed || skipped || outcome || submittedWithoutResult ||
    steps.some(step => step.status !== 'done');
  const renderItems = (items: typeof segments[number]['items']) => items.map((item, position) => {
    if (item.type === 'text') {
      return <div key={`note-${position}`} className="bk-activity-note"><ChatMarkdown content={item.content} /></div>;
    }
    if (item.type === 'tools') {
      if (inline) return adjacentCalls(inlineTools(item.tools), summaries).map(calls => {
        const status = calls.every(tool => tool.status === 'error') ? 'failed'
          : calls[0].status === 'skipped' ? 'skipped'
          : calls.every(tool => tool.status === 'completed' || tool.status === 'error')
            ? 'done' : isStreaming ? 'running' : 'unconfirmed';
        return <ActivityRow key={calls[0].id} tools={calls} outerLabel={openApiToolsLabel(calls, summaries)}
          status={status} statusLabel={stepStatusLabel(status)} />;
      });
      return <React.Fragment key={`tool-${item.tools[0].id}`}>{renderTools(item.tools, isStreaming)}</React.Fragment>;
    }
    const step = item.step;
    const index = step.step_index;
    const active = running?.step_index === index;
    const open = stepToggles[index] ?? (liveStepIndex === index);
    const stepTools = step.toolCallIds.map(id => toolById.get(id)).filter((tool): tool is T => Boolean(tool));
    const stepReceipts = receiptsByStep.get(index);
    const stepFailures = failures?.filter(failure => stepByTaskId.get(failure.task_id) === index);
    const stepActivity = active && activity?.stepIndex === index ? activity : undefined;
    const status = stepStatusLabel(step.status);
    const hasStepDetails = Boolean(stepActivity || step.error || step.reusedPriorResult || stepTools.length || stepReceipts?.length || stepFailures?.length);
    const openApiLabel = (!step.objective || step.objective === 'openapi_http')
      ? openApiToolsLabel(stepTools, summaries) : undefined;
    const objective = openApiLabel || step.objective;
    const details = (
      <>
        {stepActivity && <JobFollowupProgress progress={stepActivity} />}
        {step.error && <p className="m-0 break-words">{step.error}</p>}
        {step.reusedPriorResult && <p className="m-0">{t('chat.plannedStep.reusedPrior', '复用上一步结果')}</p>}
        <JobExecutionDetailsContent outputs={stepReceipts} failures={stepFailures} />
      </>
    );
    if (inline) return (
      <ActivityRow key={index} objective={step.objective} outerLabel={openApiLabel} tools={inlineTools(stepTools)}
        status={active && waitingForConfirmation ? 'waiting' : step.status} statusLabel={status}
        hasDetails={hasStepDetails} reveal={Boolean(stepActivity || step.error)}>
        {details}
      </ActivityRow>
    );
    return (
      <div key={index} data-activity-step={step.status}>
        <button
          type="button"
          aria-controls={`${panelId}-${index}`}
          aria-expanded={open}
          aria-label={t('chat.plannedStep.stepAria', '步骤 {index} {objective}', { index, objective })}
          onClick={() => setStepToggles(toggles => ({ ...toggles, [index]: !open }))}
          className="flex w-full cursor-pointer items-start gap-1.5 rounded border-0 bg-transparent py-0.5 text-left text-xs leading-5 hover:bg-[var(--color-fill-1)]"
        >
          <RightOutlined aria-hidden="true" className={`mt-1.5 shrink-0 text-[9px] transition-transform motion-reduce:transition-none ${open ? 'rotate-90' : ''}`} />
          <span className={`min-w-0 flex-1 ${step.status === 'done' && !open ? 'truncate' : 'break-words'}`}>
            {step.total_steps > 1 && `${t('chat.plannedStep.stepTitle', '步骤 {index}/{total}', { index, total: step.total_steps })} · `}
            {objective}
          </span>
          <span className={step.status === 'failed' ? 'shrink-0 text-[var(--color-error)]' : 'shrink-0 text-[var(--color-text-2)]'}>{status}</span>
        </button>
        <div id={`${panelId}-${index}`} hidden={!open} className="space-y-2 pb-1 pl-4">
          {open && (
            <>
              {details}
              {!!stepTools.length && renderTools(stepTools, active)}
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
  });

  const heading = (
    <>
      {showDuration ? duration : inline && summary ? summary : title}
      {summary && (!inline || (showDuration && showSummary)) && <span>· {summary}</span>}
      {!!outputs?.length && <span>· {t('chat.jobProcess.jobCount', undefined, { count: outputs.length })}</span>}
      {!!failures?.length && <span>· {t('chat.jobProcess.failureCount', undefined, { count: failures.length })}</span>}
    </>
  );
  const last = segments.length - 1;
  const hasTail = Boolean(readableAnalysis || isAnalyzing || children || planning || looseReceipts.length || looseFailures?.length);
  const finalSection = hasTail ? last : segments.reduce((previous, segment, index) => segment.items.length ? index : previous, -1);
  return (
    <div data-chat-execution-plan className={inline ? "bk-activity min-w-0" : "my-1.5 min-w-0"}>
      {segments.map(({ steer, items }, index) => {
        const final = index === finalSection;
        return (
          <React.Fragment key={steer?.id ?? 'start'}>
            {steer && (
              <div data-conversation-message data-activity-steer className="mt-3 mb-1.5 flex w-full min-w-0 flex-col items-end">
                <div className="bk-conversation-user whitespace-pre-wrap">{steer.content}</div>
                <ConversationActions role="user" text={steer.content} />
              </div>
            )}
            {(items.length > 0 || (final && hasTail)) && (
              <ActivitySection inline={inline} live={live} openByPhase={openByPhase}
                heading={final ? heading : title} revealRequest={revealRequest}>
                {() => <>
                  {final && (readableAnalysis || isAnalyzing) && (
                    <div>
                      <div className="mb-1 font-medium">{t('chat.executionPlan.analysis', '分析')}</div>
                      <div ref={analysisRef} className="max-h-44 overflow-y-auto whitespace-pre-wrap break-words">
                        {readableAnalysis || t('chat.executionPlan.analyzing', '正在分析…')}
                      </div>
                    </div>
                  )}
                  {final && children}
                  {renderItems(items)}
                  {final && <JobExecutionDetailsContent outputs={looseReceipts} failures={looseFailures} />}
                </>}
              </ActivitySection>
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
}
