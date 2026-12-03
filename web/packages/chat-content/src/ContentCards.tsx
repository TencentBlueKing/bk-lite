"use client";
import React from "react";
import type { ChatContentState } from "./events";
import ApprovalCard from "./ApprovalCard";
import UserChoiceCard from "./UserChoiceCard";
import DiffReportCard from "./DiffReportCard";
import ConfigAnalysisReportCard from "./ConfigAnalysisReportCard";
import RepairCommandsCard from "./RepairCommandsCard";
import ReportDownloadCard from "./ReportDownloadCard";
import WikiCitations from "./WikiCitations";
import AgentStepProgress from "./AgentStepProgress";
import BrowserStepProgress from "./BrowserStepProgress";
import PlannedExecutionStatus from "./PlannedExecutionStatus";
import SkillView from "./SkillView";
import { ChatMarkdown } from "./Markdown";
import { useTranslation } from "./host";

export interface ContentCardsProps {
  state: ChatContentState;
  content?: string;
  readOnly?: boolean;
  activeChoiceId?: string | null;
  onApproval?: (id: string, status: "approved" | "rejected") => void;
  onChoice?: (
    id: string,
    status: "pending" | "submitted" | "timeout",
    selected: string[],
  ) => void;
  onSendMessage?: (
    text: string,
    choice?: { choiceId: string; optionKey: string },
  ) => void;
}

export function JobFollowupFailures({ failures }: { failures?: ChatContentState["jobFollowupFailures"] }) {
  const { t } = useTranslation();
  if (!failures?.length) return null;
  return (
    <ul role="list" aria-live="polite" className="my-1.5 list-none space-y-1.5 p-0 text-xs text-[var(--color-text-2)]">
      {failures.map(({ task_id, attempt, stage, reason }) => (
        <li key={`${task_id}:${attempt}`} className="whitespace-pre-wrap break-words">
          <p className="m-0 font-medium">{t(`chat.followup.failure.${stage}`, undefined, { id: task_id, attempt })}</p>
          <p className="m-0">{reason}</p>
        </li>
      ))}
    </ul>
  );
}

export function ContentCards({
  state,
  content,
  readOnly = true,
  activeChoiceId,
  onApproval,
  onChoice,
  onSendMessage,
}: ContentCardsProps): React.JSX.Element {
  return (
    <>
      {!!state.agentStepProgress?.length && (
        <AgentStepProgress steps={state.agentStepProgress} />
      )}
      {state.browserStepsHistory && (
        <BrowserStepProgress history={state.browserStepsHistory} />
      )}
      {state.plannedExecutionStatus && (
        <PlannedExecutionStatus status={state.plannedExecutionStatus} />
      )}
      <JobFollowupFailures failures={state.jobFollowupFailures} />
      <SkillView items={state.skillViews} />
      {state.configDiffReports?.map((report) => (
        <DiffReportCard key={report.report_id} report={report} />
      ))}
      {state.configAnalysisReports?.map((report) =>
        report.severity_sections.length ? (
          <ConfigAnalysisReportCard key={report.report_id} report={report} />
        ) : (
          <ChatMarkdown
            key={report.report_id}
            content={report.fallback_markdown || report.markdown}
          />
        ),
      )}
      {state.repairCommands?.map((commands) => (
        <RepairCommandsCard key={commands.commands_id} commands={commands} />
      ))}
      {state.reportFileDownloads?.map((download) => (
        <ReportDownloadCard key={download.download_id} download={download} />
      ))}
      {state.approvalRequests?.map((request) => (
        <ApprovalCard
          key={request.tool_call_id}
          request={request}
          readOnly={readOnly}
          onDecision={onApproval || (() => undefined)}
        />
      ))}
      {state.userChoiceRequests?.map((request) => (
        <UserChoiceCard
          key={request.choice_id}
          request={request}
          token=""
          readOnly={activeChoiceId === undefined ? readOnly : request.choice_id !== activeChoiceId}
          onSubmit={onChoice}
          onSendMessage={onSendMessage}
        />
      ))}
      {!!state.wikiCitations?.length && (
        <WikiCitations citations={state.wikiCitations} content={content} />
      )}
    </>
  );
}
