import type { JobSubmitted, JobTaskOutcome } from './events';
import type { JobOutputValue } from './jobOutput';
import type { PlannedExecutionActivity } from './plannedExecution';
import type { PlannedExecutionStatusValue } from './types';

export type ChatTurnStatusState =
  | {
      phase:
        | 'working'
        | 'planning'
        | 'replanning'
        | 'locating_target'
        | 'preparing_job'
        | 'reviewing_job'
        | 'revising_job'
        | 'submitting_job'
        | 'analyzing_report'
        | 'publishing_report'
        | 'checking_result';
      startedAt?: number;
    }
  | { phase: 'waiting_for_job'; taskId: number; startedAt: number }
  | { phase: 'awaiting_confirmation' | 'awaiting_target' }
  | { phase: 'unconfirmed'; taskId?: number };

export function isInlineTurnStatus(state: ChatTurnStatusState | null) {
  return state?.phase === 'working' || state?.phase === 'planning' || state?.phase === 'checking_result';
}

export interface ChatTurnStatusInput {
  active: boolean;
  waitingForConfirmation?: boolean;
  waitingForTarget?: boolean;
  submittedConfirmation?: boolean;
  startedAt?: number;
  plannedExecutionStatus?: PlannedExecutionStatusValue;
  plannedExecutionActivity?: PlannedExecutionActivity;
  currentTool?: string;
  isThinking?: boolean;
  isAnalyzingResult?: boolean;
  jobSubmitted?: JobSubmitted;
  jobOutputs?: readonly JobOutputValue[];
  jobOutcome?: JobTaskOutcome;
  hasUnconfirmedOutcome?: boolean;
}

const targetLookupTools = new Set(['job_mgmt_list_targets', 'job_mgmt_search_targets']);
const jobPreparationTools = new Set(['job_mgmt_run_custom', 'job_mgmt_run_library', 'job_mgmt_distribute']);
const completedJobStatuses = new Set(['成功', '失败', '部分失败', '已取消', '已超时', 'success', 'failed', 'partial_failed', 'cancelled', 'timeout']);
const activityPhases = {
  drafting: 'preparing_job',
  reviewing: 'reviewing_job',
  revising: 'revising_job',
  analyzing_report: 'analyzing_report',
  publishing_report: 'publishing_report',
} satisfies Record<PlannedExecutionActivity['activity'], ChatTurnStatusState['phase']>;

export function hasSubmittedJobResult(
  jobSubmitted: JobSubmitted,
  jobOutputs?: readonly JobOutputValue[],
  jobOutcome?: JobTaskOutcome,
): boolean {
  return jobOutcome?.task_id === jobSubmitted.task_id || Boolean(
    jobOutputs?.some(output =>
      output.task_id === jobSubmitted.task_id && (
        completedJobStatuses.has(output.status) ||
        output.targets.length > 0 && output.targets.every(target => target.exit_code != null || target.timed_out)
      ),
    ),
  );
}

export function deriveChatTurnStatus({
  active,
  waitingForConfirmation,
  waitingForTarget,
  submittedConfirmation,
  startedAt,
  plannedExecutionStatus,
  plannedExecutionActivity,
  currentTool,
  isThinking,
  isAnalyzingResult,
  jobSubmitted,
  jobOutputs,
  jobOutcome,
  hasUnconfirmedOutcome,
}: ChatTurnStatusInput): ChatTurnStatusState | null {
  if (waitingForTarget) return { phase: 'awaiting_target' };
  if (waitingForConfirmation) return { phase: 'awaiting_confirmation' };

  const submittedWithoutResult = jobSubmitted && !hasSubmittedJobResult(jobSubmitted, jobOutputs, jobOutcome);
  if (!active) {
    if (submittedWithoutResult) return { phase: 'unconfirmed', taskId: jobSubmitted.task_id };
    if (jobOutcome?.status === 'unconfirmed' && (!jobSubmitted || jobOutcome.task_id === jobSubmitted.task_id)) {
      return { phase: 'unconfirmed', taskId: jobOutcome.task_id };
    }
    if (hasUnconfirmedOutcome) return { phase: 'unconfirmed' };
    return null;
  }

  if (submittedWithoutResult) {
    return { phase: 'waiting_for_job', taskId: jobSubmitted.task_id, startedAt: jobSubmitted.received_at };
  }
  if (plannedExecutionActivity) {
    const { activity, startedAt: activityStartedAt } = plannedExecutionActivity;
    return { phase: activityPhases[activity], startedAt: activityStartedAt };
  }
  if (submittedConfirmation && !jobSubmitted) return { phase: 'submitting_job', startedAt };
  if (plannedExecutionStatus?.phase === 'replanning') return { phase: 'replanning', startedAt };
  if (plannedExecutionStatus?.phase === 'planning') return { phase: 'planning', startedAt };
  if (currentTool && targetLookupTools.has(currentTool)) return { phase: 'locating_target', startedAt };
  if (currentTool && jobPreparationTools.has(currentTool)) return { phase: 'preparing_job', startedAt };
  if (isAnalyzingResult || jobSubmitted) return { phase: 'checking_result', startedAt };
  if (isThinking) return { phase: 'planning', startedAt };
  return { phase: 'working', startedAt };
}
