import type { CustomChatMessage } from '@/app/opspilot/types/global';

export * from '@bk-lite/chat-content/userChoiceOptions';

export function buildChoiceReplyPayload(
  message?: Pick<CustomChatMessage, 'choiceId' | 'choiceOption' | 'choiceOptions' | 'replyToChoiceId'>,
) {
  if (!message?.choiceId) return { reply_to_choice_id: message?.replyToChoiceId || '' };
  return {
    choice_id: message.choiceId,
    choice_option: message.choiceOption || '',
    ...(message.choiceOptions?.length ? { choice_options: message.choiceOptions } : {}),
  };
}
