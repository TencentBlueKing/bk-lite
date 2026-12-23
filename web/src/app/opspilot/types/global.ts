import type { BrowserStepProgressData, BrowserStepsHistory, AgentStepProgressData } from '@bk-lite/chat-content/types';
import type { ChatContentState } from '@bk-lite/chat-content/events';
import type { PlannedExecutionActivity, PlannedExecutionStepData } from '@bk-lite/chat-content/plannedExecution';
export type { BrowserStepAction, BrowserStepProgressData, BrowserStepsHistory, AgentStepProgressData } from '@bk-lite/chat-content/types';
import type { ApprovalRequest, UserChoiceRequest, WikiCitation, WikiMaterialWrite, SkillViewItem, ConfigDiffReport, ConfigAnalysisReport, ReportFileDownload, RepairCommands } from '@bk-lite/chat-content/types';
export type { ApprovalRequest, UserChoiceOption, UserChoiceRequest, WikiSearchExplanation, WikiCitation, WikiMaterialWrite, SkillViewItem, ConfigDiffItem, A2UIAction, A2UIReportContract, ConfigDiffReport, ConfigAnalysisReportItem, ConfigAnalysisReportScope, ConfigAnalysisReportScanRange, ConfigAnalysisReportSummary, ConfigAnalysisSeveritySection, ConfigAnalysisRecommendation, ConfigAnalysisReport, ReportFileDownload, RepairCommands } from '@bk-lite/chat-content/types';




export interface BrowserTaskReceivedData {
  tool?: string;
  url?: string;
  task_final?: string;
  truncated?: boolean;
  timestamp_ms?: number;
  [key: string]: unknown;
}











/** 历史planned_execution_step 分组后的对话展示数据 */
export type PlannedExecutionStepView = PlannedExecutionStepData;

export interface PlannedStepToolCallView {
  id: string;
  name: string;
  args: string;
  status: 'calling' | 'completed' | 'error';
  result?: string;
}



export interface CustomChatMessage {
  timeline?: import('@bk-lite/chat-content/timeline').TimelineChunk[];
  id: string;
  role: 'user' | 'bot';
  content: string;
  thinking?: string;
  isThinking?: boolean;
  createAt?: string;
  updateAt?: string;
  images?: Array<{
    id: string;
    url: string;
    name?: string;
    status?: 'uploading' | 'done' | 'error';
  }>;
  attachments?: Array<{
    id: number;
    name: string;
    mime: string;
    size: number;
    status: string;
    previewUrl?: string;
  }>;
  browserStepProgress?: BrowserStepProgressData | null;
  browserStepsHistory?: BrowserStepsHistory | null;
  approvalRequests?: ApprovalRequest[];
  userChoiceRequests?: UserChoiceRequest[];
  /** 点选确认卡时带上，手打的下一条消息通过 replyToChoiceId 关联。 */
  choiceId?: string;
  choiceOption?: string;
  choiceOptions?: string[];
  replyToChoiceId?: string;
  configDiffReports?: ConfigDiffReport[];
  configAnalysisReports?: ConfigAnalysisReport[];
  reportFileDownloads?: ReportFileDownload[];
  repairCommands?: RepairCommands[];
  agentStepProgress?: AgentStepProgressData[];
  elapsedMs?: number;
  plannedExecutionSteps?: PlannedExecutionStepView[];
  plannedExecutionActivity?: PlannedExecutionActivity;
  jobOutputs?: ChatContentState['jobOutputs'];
  jobSubmitted?: ChatContentState['jobSubmitted'];
  jobFollowupFailures?: ChatContentState['jobFollowupFailures'];
  jobTaskOutcome?: ChatContentState['jobTaskOutcome'];
  /** 规划阶段状态：planning/replanning 时展示「正在规划」反馈 */
  plannedExecutionStatus?: {
    phase: 'planning' | 'replanning' | 'planned' | 'idle' | string;
    step_count?: number;
    goal?: string;
    replan_count?: number;
    reason?: string;
  } | null;
  /** 与 plannedExecutionSteps 配套的工具快照；无步骤分组时也可用于历史回放 */
  toolCalls?: PlannedStepToolCallView[];
  /** 流式进行中为 true；结束后收起计划步骤 */
  isStreamingTools?: boolean;
  skillViews?: SkillViewItem[];
  wikiCitations?: WikiCitation[];
  wikiMaterialWrites?: WikiMaterialWrite[];
}



// Wiki 知识库引用:答案中对应的来源(知识页面/资料)。
// n/kb_id 仅智能体对话(按 [n] 标注)有;概览问答助手按标题引用,无 n。




























export interface ResultItem {
  id: number;
  name: string;
  content: string;
  created_at?: string;
  created_by?: string;
  knowledge_source_type: string;
  rerank_score?: number;
  score: number;
}
