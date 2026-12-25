// @vitest-environment jsdom
import React from 'react';
import { cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ExecutionPlanPanel } from '@bk-lite/chat-content/ui';
import type { CustomChatMessage } from '@/app/opspilot/types/global';
import { mapPlatformMessages } from '../../../../../../../webchat/packages/webchat-core/src/platform';
import { AGUIMessageHandler } from '../aguiMessageHandler';
import { processHistoryMessageWithExtras } from '../historyMessageProcessor';

afterEach(cleanup);

const endpoint = { method: 'GET', path: 'inventory/items', summary: '获取资产列表' };

it.each(['start', 'end'])('接口摘要来自 %s 步骤，实时、重开和宿主回执无需依赖目录正文', phase => {
  const call = { toolCallId: 'one', timestamp: 1 };
  const step = { step_index: 1, objective: 'openapi_http', tool_call_id: call.toolCallId };
  const args = JSON.stringify({ method: 'get', path: '/openapi/v1/inventory/items?token=hidden' });
  const events = [
    { type: 'CUSTOM', timestamp: 1, name: 'planned_execution_step', value: { ...step, phase: 'start', openapi: phase === 'start' ? endpoint : undefined } },
    { ...call, type: 'TOOL_CALL_START', toolCallName: 'openapi_http' },
    { ...call, type: 'TOOL_CALL_ARGS', delta: args },
    { ...call, type: 'TOOL_CALL_END' },
    { ...call, type: 'TOOL_CALL_RESULT', content: 'Tool result too large, saved to a file' },
    { type: 'CUSTOM', timestamp: 1, name: 'planned_execution_step', value: { ...step, phase: 'end', status: 'done', openapi: phase === 'end' ? endpoint : undefined } },
    { type: 'RUN_FINISHED', timestamp: 1 },
  ] as const;
  const bot: CustomChatMessage = { id: 'bot', role: 'bot', content: '' };
  let messages = [bot];
  const handler = new AGUIMessageHandler(bot, update => { messages = update(messages); }, new Map());
  for (const event of events) handler.handle(event);
  const history = processHistoryMessageWithExtras(JSON.stringify(events), 'bot');
  const platform = mapPlatformMessages([{ id: 'm1', role: 'assistant', content: [...events] }])[0];
  for (const steps of [messages[0].plannedExecutionSteps, history.plannedExecutionSteps, platform.metadata?.plannedSteps]) {
    expect(steps).toMatchObject([{ openapi: endpoint, status: 'done', toolCallIds: ['one'] }]);
  }
  for (const inline of [false, true]) {
    const view = render(<ExecutionPlanPanel inline={inline} isStreaming steps={history.plannedExecutionSteps}
      tools={history.toolCalls} renderTools={() => null} />);
    expect(view.getByRole('button', { name: /获取资产列表/ })).toBeTruthy();
    expect(view.container.textContent).not.toContain('hidden');
    view.unmount();
  }
});

it('其他接口业务响应中的同名字段不能冒充目录摘要', () => {
  const tool = { id: 'a', name: 'openapi_http', args: JSON.stringify(endpoint), result: JSON.stringify({ data: [endpoint] }) };
  const view = render(<ExecutionPlanPanel steps={[{
    step_index: 1, total_steps: 1, status: 'done', objective: tool.name, toolCallIds: ['a'],
  }]} tools={[tool]} renderTools={() => null} />);
  fireEvent.click(view.getByRole('button', { name: /^执行过程/ }));
  expect(view.getByRole('button', { name: /GET inventory\/items/ })).toBeTruthy();
  expect(view.container.textContent).not.toContain(endpoint.summary);
});
