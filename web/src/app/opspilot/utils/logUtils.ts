import { HISTORY_EXECUTION_FIELDS, HISTORY_REPORT_FIELDS } from './sessionMessages';
import { copyFields } from '@/utils/copyFields';
import { CustomChatMessage } from '@/app/opspilot/types/global';
import { processHistoryMessageWithExtras } from '@/app/opspilot/components/custom-chat-sse/historyMessageProcessor';

export const fetchLogDetails = async (post: any, conversationId: number[], page = 1, pageSize = 20) => {
  return await post('/opspilot/bot_mgmt/bot/get_workflow_log_detail/', {
    ids: conversationId,
    page: page,
    page_size: pageSize,
  });
};

export const createConversation = async (data: any): Promise<CustomChatMessage[]> => {
  const items: any[] = Array.isArray(data)
    ? data
    : Array.isArray(data?.data)
      ? data.data
      : [];

  return await Promise.all(items.map(async (item) => {
    const rawRole = item.role ?? item.conversation_role ?? item.conversationRole ?? item.role_name;
    const normalizedRole = rawRole === 'assistant' ? 'bot' : rawRole;
    const rawContent = item.content ?? item.conversation_content ?? item.conversationContent ?? '';
    const entryType = item.entry_type ?? item.entryType ?? item.conversation_entry_type;

    const normalizePythonJson = (raw: string) => {
      const result = raw
        .replace(/\bNone\b/g, 'null')
        .replace(/\bTrue\b/g, 'true')
        .replace(/\bFalse\b/g, 'false');

      const chars = result.split('');
      const output: string[] = [];
      let inString = false;
      let stringChar = '';

      for (let i = 0; i < chars.length; i++) {
        const char = chars[i];
        const prevChar = i > 0 ? chars[i - 1] : '';

        if (!inString) {
          if (char === "'" || char === '"') {
            inString = true;
            stringChar = char;
            output.push('"');
          } else {
            output.push(char);
          }
        } else {
          if (char === stringChar && prevChar !== '\\') {
            inString = false;
            stringChar = '';
            output.push('"');
          } else if (char === '"' && stringChar === "'") {
            output.push('\\"');
          } else {
            output.push(char);
          }
        }
      }

      return output.join('');
    };

    const parseJsonValue = (raw: string): any => {
      try {
        return JSON.parse(raw);
      } catch {
        // ignore
      }
      try {
        return JSON.parse(normalizePythonJson(raw));
      } catch {
        return null;
      }
    };

    const extractOpenAIContent = (value: any) => {
      if (!value) return '';
      if (Array.isArray(value)) {
        return value.map(item => extractOpenAIContent(item)).join('');
      }
      if (typeof value === 'object') {
        const choices = value.choices;
        if (Array.isArray(choices)) {
          return choices
            .map(choice => choice?.delta?.content || '')
            .join('');
        }
      }
      return '';
    };

    const shouldProcessOpenAI = normalizedRole === 'bot' && entryType === 'OpenAI';
    const shouldProcessAGUI = normalizedRole === 'bot' && !shouldProcessOpenAI && (entryType === 'AG-UI' || (typeof rawContent === 'string' && rawContent.trim().startsWith('[')));

    let processed: ReturnType<typeof processHistoryMessageWithExtras> = { content: rawContent };
    if (shouldProcessAGUI) {
      processed = processHistoryMessageWithExtras(rawContent, 'bot');
    } else if (shouldProcessOpenAI) {
      const parsed = typeof rawContent === 'string' ? parseJsonValue(rawContent) : rawContent;
      const extracted = extractOpenAIContent(parsed);
      processed = { content: extracted || (typeof rawContent === 'string' ? rawContent : String(rawContent ?? '')) };
    }
    return {
      id: item.id,
      role: normalizedRole,
      content: processed.content,
      createAt: item.conversation_time ? new Date(item.conversation_time).toISOString() : undefined,
      updateAt: item.conversation_time ? new Date(item.conversation_time).toISOString() : undefined,
      thinking: processed.thinking ?? '',
      isThinking: processed.isThinking ?? false,
      browserStepProgress: processed.browserStepProgress ?? null,
      browserStepsHistory: processed.browserStepsHistory ?? null,
      agentStepProgress: processed.agentStepProgress,
      ...copyFields(processed, HISTORY_REPORT_FIELDS),
      ...copyFields(processed, HISTORY_EXECUTION_FIELDS),
      toolCalls: processed.toolCalls,
      isStreamingTools: false,
    } as CustomChatMessage;
  }));
};
