import { expect, it, vi } from 'vitest';
import { toSessionMessages } from '../sessionMessages';

vi.mock('@/app/opspilot/components/custom-chat-sse/historyMessageProcessor', () => ({
  processHistoryMessageWithExtras: (_content: string, role: string) => ({
    content: role,
    jobOutputs: [{ stdout: 'ok' }],
    approvalRequests: [{ id: 'pending' }],
  }),
}));

const row = {
  id: 42,
  conversation_content: 'message',
  conversation_role: 'assistant',
  conversation_time: '2026-12-22T00:00:00Z',
};

it('技能和 Studio 保留各自的解析角色，输出同一展示角色和历史事件', () => {
  for (const source of ['skill-chat', 'skill-history', 'studio'] as const) {
    const [message] = toSessionMessages([row], source);
    expect(message).toMatchObject({
      id: '42',
      role: 'bot',
      content: source === 'studio' ? 'assistant' : 'bot',
      browserStepsHistory: null,
      jobOutputs: [{ stdout: 'ok' }],
      approvalRequests: [{ id: 'pending' }],
      isStreamingTools: false,
    });
    if (source === 'skill-chat') expect(message.attachments).toEqual([]);
    else expect(message).not.toHaveProperty('attachments');
  }
});

it('仅技能聊天传递用户附件', () => {
  const attachments = [{ id: 1, name: 'file', mime: 'text/plain', size: 10, status: 'ready' }];
  const rows = [{ ...row, conversation_role: 'user', attachments }];
  expect(toSessionMessages(rows, 'skill-chat')[0]).toMatchObject({ role: 'user', attachments });
  expect(toSessionMessages(rows, 'skill-history')[0]).not.toHaveProperty('attachments');
});
