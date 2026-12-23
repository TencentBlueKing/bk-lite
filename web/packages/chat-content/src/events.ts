import type {
  AgentStepProgressData,
  BrowserStepsHistory,
  PlannedExecutionStatusValue,
  ApprovalRequest,
  UserChoiceRequest,
  ConfigDiffReport,
  ConfigAnalysisReport,
  RepairCommands,
  ReportFileDownload,
  SkillViewItem,
  WikiCitation,
  WikiMaterialWrite,
  JobFollowupCheckFailure,
} from "./types";
import { normalizeUserChoiceOptions } from "./userChoiceOptions";
import { parseJobOutput, type JobOutputValue } from "./jobOutput";

const jobTaskStatuses = [
  "not_submitted", "failed", "verification_failed", "verified", "partial", "unconfirmed", "cancelled",
] as const;

export interface JobTaskOutcome {
  status: typeof jobTaskStatuses[number];
  task_id?: number;
  reason?: string;
}

export interface JobSubmitted {
  task_id: number;
  received_at: number;
  tool_call_id?: string;
}

export interface ChatContentState {
  elapsedMs?: number;
  agentStepProgress?: AgentStepProgressData[];
  browserStepsHistory?: BrowserStepsHistory;
  plannedExecutionStatus?: PlannedExecutionStatusValue;
  approvalRequests?: ApprovalRequest[];
  userChoiceRequests?: UserChoiceRequest[];
  configDiffReports?: ConfigDiffReport[];
  configAnalysisReports?: ConfigAnalysisReport[];
  reportFileDownloads?: ReportFileDownload[];
  repairCommands?: RepairCommands[];
  skillViews?: SkillViewItem[];
  wikiCitations?: WikiCitation[];
  wikiMaterialWrites?: WikiMaterialWrite[];
  jobOutputs?: JobOutputValue[];
  jobSubmitted?: JobSubmitted;
  jobFollowupFailures?: JobFollowupCheckFailure[];
  jobTaskOutcome?: JobTaskOutcome;
}
export const JOB_FOLLOWUP_CHECK_FAILED_EVENT = "job_followup_check_failed";
export const JOB_TASK_OUTCOME_EVENT = "job_task_outcome";
export const JOB_SUBMITTED_EVENT = "job_submitted";

const names = new Set([
  "agent_step_progress",
  "sub_agent_progress",
  "browser_step_progress",
  "planned_execution_status",
  "approval_request",
  "approval_result",
  "user_choice_request",
  "user_choice_result",
  "repair_diff_report",
  "config_diff_report",
  "config_analysis_report",
  "report_file_download",
  "repair_commands",
  "skill_view",
  "wiki_citations",
  "wiki_material_write",
  "job_script_output",
  JOB_SUBMITTED_EVENT,
  JOB_FOLLOWUP_CHECK_FAILED_EVENT,
  JOB_TASK_OUTCOME_EVENT,
]);
export const isChatContentEvent = (name: string) => names.has(name);
const record = (value: unknown): Record<string, any> | null => {
  if (typeof value === "string") {
    try {
      return record(JSON.parse(value));
    } catch {
      return null;
    }
  }
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, any>)
    : null;
};
function upsert<T>(items: T[] | undefined, next: T, key: keyof T): T[] {
  const result = [...(items || [])];
  const index = result.findIndex((item) => item[key] === next[key]);
  if (index < 0) result.push(next);
  else result[index] = next;
  return result;
}
/** One transition for both live events and stored history. Hosts own transport and rendering. */
export function applyChatContentEvent(
  state: ChatContentState,
  name: string,
  raw: unknown,
  receivedAt: number,
): ChatContentState {
  const value = record(
    name === "wiki_citations" && Array.isArray(raw) ? { citations: raw } : raw,
  );
  if (!value) return state;
  const timed = {
    ...value,
    received_at:
      typeof value.received_at === "number" ? value.received_at : receivedAt,
  };
  switch (name) {
    case JOB_SUBMITTED_EVENT: {
      const { task_id, tool_call_id }: Record<string, unknown> = value;
      if (typeof task_id !== "number" || !Number.isSafeInteger(task_id) || task_id <= 0) return state;
      if (state.jobSubmitted?.task_id === task_id) return state;
      return {
        ...state,
        jobSubmitted: {
          task_id,
          received_at: receivedAt,
          ...(typeof tool_call_id === "string" && tool_call_id.trim() ? { tool_call_id } : {}),
        },
      };
    }
    case "job_script_output": {
      const output = parseJobOutput(value);
      if (!output) return state;
      return { ...state, jobOutputs: upsert(state.jobOutputs, output, "task_id") };
    }
    case JOB_FOLLOWUP_CHECK_FAILED_EVENT: {
      const { task_id, attempt, stage, reason }: Record<string, unknown> = value;
      if (
        typeof task_id !== "number" || !Number.isSafeInteger(task_id) || task_id <= 0 ||
        typeof attempt !== "number" || !Number.isSafeInteger(attempt) || attempt <= 0 ||
        (stage !== "drafting" && stage !== "validation" && stage !== "reviewing") ||
        typeof reason !== "string" || !reason.trim()
      ) return state;
      const failures = state.jobFollowupFailures || [];
      if (failures.some(item => item.task_id === task_id && item.attempt === attempt)) return state;
      return { ...state, jobFollowupFailures: [...failures, { task_id, attempt, stage, reason }] };
    }
    case JOB_TASK_OUTCOME_EVENT: {
      const fields: Record<string, unknown> = value;
      const status = jobTaskStatuses.find(candidate => candidate === fields.status);
      if (!status) return state;
      const { task_id, reason } = fields;
      return {
        ...state,
        jobTaskOutcome: {
          status,
          ...(typeof task_id === "number" && Number.isSafeInteger(task_id) && task_id > 0 ? { task_id } : {}),
          ...(typeof reason === "string" && reason.trim() ? { reason } : {}),
        },
      };
    }
    case "agent_step_progress":
    case "sub_agent_progress": {
      if (typeof value.status !== "string") return state;
      const step = { step: 0, max_steps: 0, ...value } as AgentStepProgressData;
      const steps = [...(state.agentStepProgress || [])];
      const index = steps.findIndex(
        (item) =>
          item.agent_name === step.agent_name &&
          (name === "sub_agent_progress" || item.step === step.step),
      );
      if (index < 0) steps.push(step);
      else steps[index] = step;
      return { ...state, agentStepProgress: steps };
    }
    case "browser_step_progress": {
      if (typeof value.step_number !== "number") return state;
      const steps = upsert(
        state.browserStepsHistory?.steps,
        value as unknown as BrowserStepsHistory["steps"][number],
        "step_number",
      );
      return { ...state, browserStepsHistory: { steps, isRunning: true } };
    }
    case "planned_execution_status":
      return {
        ...state,
        plannedExecutionStatus: value as PlannedExecutionStatusValue,
      };
    case "approval_request": {
      if (!value.tool_call_id) return state;
      const previous = state.approvalRequests?.find(
        (item) => item.tool_call_id === value.tool_call_id,
      );
      const request = {
        tool_args: {},
        timeout_seconds: 0,
        ...timed,
        status: previous?.status ?? "pending",
        received_at: previous?.received_at ?? timed.received_at,
      } as ApprovalRequest;
      return {
        ...state,
        approvalRequests: upsert(
          state.approvalRequests,
          request,
          "tool_call_id",
        ),
      };
    }
    case "approval_result": {
      if (!value.tool_call_id || !state.approvalRequests) return state;
      const status = value.source === "timeout" ? "timeout" : value.decision === "approve" ? "approved" : "rejected";
      return {
        ...state,
        approvalRequests: state.approvalRequests.map(request => request.tool_call_id === value.tool_call_id
          ? { ...request, status } : request),
      };
    }
    case "user_choice_request": {
      if (!value.choice_id) return state;
      const previous = state.userChoiceRequests?.find(
        (item) => item.choice_id === value.choice_id,
      );
      const purpose = value.purpose === "job_target" || value.purpose === "job_confirmation" ? value.purpose : previous?.purpose;
      const jobTargets = Array.isArray(value.job_targets)
        && value.job_targets.every((label) => typeof label === "string" && label.trim())
        ? value.job_targets
        : previous?.job_targets;
      const request = {
        multiple: false,
        min_select: 1,
        max_select: 0,
        timeout_seconds: 0,
        default_keys: [],
        display_hint: "auto",
        ...timed,
        options: normalizeUserChoiceOptions(value.options),
        purpose,
        job_targets: purpose === "job_confirmation" ? jobTargets : undefined,
        status: previous?.status ?? "pending",
        selected: previous?.selected,
        received_at: previous?.received_at ?? timed.received_at,
      } as unknown as UserChoiceRequest;
      return {
        ...state,
        userChoiceRequests: upsert(
          state.userChoiceRequests,
          request,
          "choice_id",
        ),
      };
    }
    case "user_choice_result":
      return {
        ...state,
        userChoiceRequests: state.userChoiceRequests?.map((item) =>
          item.choice_id === value.choice_id
            ? {
              ...item,
              status: value.source === "user" ? "submitted" : "timeout",
              selected: Array.isArray(value.selected) ? value.selected : [],
            }
            : item,
        ),
      };
    case "repair_diff_report":
    case "config_diff_report":
      if (!value.report_id || !Array.isArray(value.items)) return state;
      return {
        ...state,
        configDiffReports: upsert(
          state.configDiffReports,
          timed as ConfigDiffReport,
          "report_id",
        ),
      };
    case "config_analysis_report": {
      if (!value.report_id) return state;
      const report = {
        ...timed,
        summary: value.summary || {},
        severity_sections: (Array.isArray(value.severity_sections)
          ? value.severity_sections
          : []
        )
          .filter(record)
          .map((section: any) => ({
            ...section,
            issues: Array.isArray(section.issues)
              ? section.issues
              : Array.isArray(section.items)
                ? section.items
                : [],
          })),
        recommendations: (Array.isArray(value.recommendations)
          ? value.recommendations
          : []
        ).filter(
          (item: any) =>
            item &&
            ["P0", "P1", "P2", "P3"].includes(item.priority) &&
            typeof item.action === "string" &&
            item.action.trim() &&
            typeof item.target === "string" &&
            item.target.trim() &&
            typeof item.benefit === "string" &&
            item.benefit.trim(),
        ),
        markdown: value.markdown || "",
        fallback_markdown: value.fallback_markdown || value.markdown || "",
      } as ConfigAnalysisReport;
      return {
        ...state,
        configAnalysisReports: upsert(
          state.configAnalysisReports,
          report,
          "report_id",
        ),
      };
    }
    case "report_file_download":
      if (!value.download_id || !value.filename) return state;
      return {
        ...state,
        reportFileDownloads: upsert(
          state.reportFileDownloads,
          timed as ReportFileDownload,
          "download_id",
        ),
      };
    case "repair_commands":
      if (typeof value.commands_markdown !== "string") return state;
      return {
        ...state,
        repairCommands: upsert(
          state.repairCommands,
          {
            ...timed,
            commands_id: value.commands_id || "repair-commands",
          } as RepairCommands,
          "commands_id",
        ),
      };
    case "skill_view":
      return {
        ...state,
        skillViews: (Array.isArray(value.items) ? value.items : []).filter(
          (item) => item && typeof item.name === "string",
        ),
      };
    case "wiki_material_write": {
      const materialId = Number(value.material_id);
      const phases = ["writing", "published", "needs_decision", "failed"];
      if (!Number.isInteger(materialId) || materialId <= 0) return state;
      const phase = phases.includes(value.phase) ? value.phase : "writing";
      const item = {
        material_id: materialId,
        phase,
        summary: typeof value.summary === "string" ? value.summary : "",
        received_at: timed.received_at,
      } as WikiMaterialWrite;
      return {
        ...state,
        wikiMaterialWrites: upsert(state.wikiMaterialWrites, item, "material_id"),
      };
    }
    case "wiki_citations": {
      let citations = state.wikiCitations || [];
      for (const item of Array.isArray(value.citations)
        ? value.citations
        : []) {
        if (item && item.id && typeof item.title === "string") {
          citations = [
            ...citations.filter(
              (c) => !(c.id === item.id && c.kind === item.kind),
            ),
            item,
          ];
        }
      }
      return { ...state, wikiCitations: citations };
    }
    default:
      return state;
  }
}

interface RunBoundary {
  timestamp?: unknown;
  runId?: unknown;
  run_id?: unknown;
}

export function runElapsedMs(start?: RunBoundary, end?: RunBoundary): number | undefined {
  if (!start || !end || (start.runId ?? start.run_id) !== (end.runId ?? end.run_id)) return;
  const first = start.timestamp;
  const last = end.timestamp;
  if (typeof first !== "number" || !Number.isSafeInteger(first) || first < 0) return;
  if (typeof last !== "number" || !Number.isSafeInteger(last) || last < first) return;
  return last - first;
}

export function replayChatContent(
  events: Array<Record<string, unknown>>,
  receivedAt = 0,
): ChatContentState {
  const elapsedMs = runElapsedMs(
    events.find(event => event.type === "RUN_STARTED"),
    events.find(event => event.type === "RUN_FINISHED"),
  );
  const state = events.reduce(
    (state, event) =>
      event.type === "CUSTOM"
        ? applyChatContentEvent(
          state,
          String(event.name || ""),
          event.value,
          receivedAt,
        )
        : state,
    {} as ChatContentState,
  );
  return {
    ...state,
    ...(elapsedMs == null ? {} : { elapsedMs }),
    ...(state.browserStepsHistory
      ? {
        browserStepsHistory: {
          ...state.browserStepsHistory,
          isRunning: false,
        },
      }
      : {}),
    ...(state.plannedExecutionStatus
      ? {
        plannedExecutionStatus: {
          ...state.plannedExecutionStatus,
          phase: "idle",
        },
      }
      : {}),
  };
}
