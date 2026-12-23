import { copyFields } from '@/utils/copyFields';
import { processHistoryMessageWithExtras } from '@/app/opspilot/components/custom-chat-sse/historyMessageProcessor';
import type { CustomChatMessage } from '@/app/opspilot/types/global';
import type { SessionMessage } from '@/app/opspilot/types/studio';

export const HISTORY_REPORT_FIELDS = [
  'configDiffReports', 'configAnalysisReports', 'userChoiceRequests',
  'approvalRequests', 'repairCommands', 'reportFileDownloads',
] as const;

export const HISTORY_EXECUTION_FIELDS = [
  'plannedExecutionSteps', 'jobOutputs', 'jobFollowupFailures', 'jobTaskOutcome',
] as const;

type HistoryRow = SessionMessage & { attachments?: CustomChatMessage['attachments'] };

export function toSessionMessages(
  rows: HistoryRow[],
  source: 'skill-chat' | 'skill-history' | 'studio',
): CustomChatMessage[] {
  return (rows || []).map(row => {
    const role = row.conversation_role === 'user' ? 'user' : 'bot';
    // Studio 按原始角色解析事件，技能会话把所有非用户记录当作机器人回复。
    const processed = processHistoryMessageWithExtras(
      row.conversation_content,
      source === 'studio' ? row.conversation_role : role,
    );
    return {
      id: String(row.id),
      role,
      content: processed.content,
      createAt: row.conversation_time,
      thinking: processed.thinking,
      isThinking: false,
      browserStepsHistory: processed.browserStepsHistory ?? null,
      agentStepProgress: processed.agentStepProgress,
      ...copyFields(processed, HISTORY_EXECUTION_FIELDS),
      wikiCitations: processed.wikiCitations,
      toolCalls: processed.toolCalls,
      isStreamingTools: false,
      ...copyFields(processed, HISTORY_REPORT_FIELDS),
      ...(source === 'skill-chat' ? { attachments: Array.isArray(row.attachments) ? row.attachments : [] } : {}),
    };
  });
}
