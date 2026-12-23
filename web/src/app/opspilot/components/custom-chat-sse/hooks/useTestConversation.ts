import { useRef } from 'react';
import { useConversationRun } from '@bk-lite/chat-content/ui';
import type { AGUIMessage, CustomChatSSEProps } from '@/app/opspilot/types/chat';
import type { CustomChatMessage } from '@/app/opspilot/types/global';
import type { LlmContextUsage } from '../llmContextUsage';
import { AGUIMessageHandler, type MessageUpdateFn } from '../aguiMessageHandler';

interface TestConversationOptions {
  conversation: CustomChatSSEProps['testConversation'];
  token: string | null;
  unavailable: string;
  currentBot: React.MutableRefObject<CustomChatMessage | null>;
  updateMessages: MessageUpdateFn;
  setLoading: (value: boolean) => void;
  setContextUsage: (usage: LlmContextUsage) => void;
}

export function useTestConversation({
  conversation, token, unavailable, currentBot, updateMessages, setLoading, setContextUsage,
}: TestConversationOptions) {
  const handler = useRef<AGUIMessageHandler | null>(null);
  const storageKey = `opspilot:test-session:${conversation?.skillId}`;
  return useConversationRun({
    endpoint: conversation && token ? {
      url: '/api/proxy/opspilot/conversation_runs',
      entry: 'test',
      targetId: conversation.skillId,
      sessionId: conversation.sessionId,
      headers: { Authorization: `Bearer ${token}` },
    } : undefined,
    unavailable,
    preferredSession() {
      try {
        return sessionStorage.getItem(storageKey);
      } catch {
        return null;
      }
    },
    onSession(id) {
      conversation?.onSession(id);
      try {
        sessionStorage.setItem(storageKey, id);
      } catch {
        // Without browser storage the server still restores the most recent conversation.
      }
    },
    onStart(run) {
      const createAt = new Date(run.created_at).toISOString();
      const user: CustomChatMessage = {
        id: run.client_id, content: run.message, role: 'user', createAt, attachments: run.attachments,
        choiceId: run.choice_id, choiceOption: run.choice_option, choiceOptions: run.choice_options,
      };
      const bot: CustomChatMessage = { id: run.id, role: 'bot', content: '', createAt };
      currentBot.current = bot;
      updateMessages(previous => [...previous, user, bot]);
      handler.current = new AGUIMessageHandler(bot, updateMessages, new Map(), setContextUsage, true);
      setLoading(true);
    },
    onEvent(event, restoring) {
      if (restoring && event.name === 'skill_package_catalog_changed') return;
      handler.current?.handle(event as unknown as AGUIMessage);
    },
    onEnd(run) {
      if (run.status === 'stopped') handler.current?.abortStream();
      else handler.current?.completeStream();
      handler.current = null;
      setLoading(false);
    },
  });
}
