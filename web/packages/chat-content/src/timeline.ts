import type { PlannedExecutionStepData } from './plannedExecution';

interface SteeringChunk {
  type: 'steer';
  id: string;
  content: string;
}

export type TimelineChunk =
  | SteeringChunk
  | { type: 'text'; content: string }
  | { type: 'toolCalls'; toolCalls: { id: string }[] };

export function timelineAnswer(content: string, chunks?: TimelineChunk[]) {
  if (!chunks?.length) return content;
  const preamble = chunks.map(chunk => chunk.type === 'text' ? chunk.content : '').join('');
  return preamble && content.startsWith(preamble) ? content.slice(preamble.length) : content;
}

export function appendTimelineText(chunks: TimelineChunk[], precedingText: string) {
  const text = timelineAnswer(precedingText, chunks);
  if (text && !text.includes('<!--')) chunks.push({ type: 'text', content: text });
}

export function appendTimelineTool(chunks: TimelineChunk[], id: string, precedingText: string) {
  appendTimelineText(chunks, precedingText);
  chunks.push({ type: 'toolCalls', toolCalls: [{ id }] });
}

export function isInlineActivity(event: { type: string; rawEvent?: { inline_activity?: boolean }; raw_event?: { inline_activity?: boolean } }) {
  return (event.rawEvent ?? event.raw_event)?.inline_activity === true;
}

export function textMessageId(event: { messageId?: unknown; message_id?: unknown }) {
  const id = event.messageId ?? event.message_id;
  return typeof id === 'string' && id.trim() ? id : undefined;
}

type Activity<T> =
  | { type: 'text'; content: string }
  | { type: 'step'; step: PlannedExecutionStepData }
  | { type: 'tools'; tools: T[] };

// A step owns its tools and receipts. Old histories may only have steps, without ordered chunks.
export function activitySegments<T extends { id: string }>(
  chunks: readonly TimelineChunk[],
  steps: PlannedExecutionStepData[],
  looseTools: T[],
  asTool: (step: PlannedExecutionStepData) => T | undefined,
) {
  let items: Activity<T>[] = [];
  const segments: { steer?: SteeringChunk; items: Activity<T>[] }[] = [{ items }];
  const addTool = (tool: T) => {
    const previous = items[items.length - 1];
    if (previous?.type === 'tools') previous.tools.push(tool);
    else items.push({ type: 'tools', tools: [tool] });
  };
  const loose = new Map(looseTools.map(tool => [tool.id, tool]));
  const owner = new Map<string, number>();
  steps.forEach((step, index) => step.toolCallIds.forEach(id => owner.set(id, index)));
  let next = 0;
  const through = (last: number) => {
    while (next <= last) {
      const step = steps[next++];
      const tool = asTool(step);
      if (tool) addTool(tool);
      else items.push({ type: 'step', step });
    }
  };
  for (const chunk of chunks) {
    if (chunk.type === 'steer') {
      items = [];
      segments.push({ steer: chunk, items });
      continue;
    }
    if (chunk.type === 'text') {
      if (chunk.content.trim()) items.push(chunk);
      continue;
    }
    for (const { id } of chunk.toolCalls) {
      const index = owner.get(id);
      if (index !== undefined) through(index);
      const tool = loose.get(id);
      if (tool) {
        addTool(tool);
        loose.delete(id);
      }
    }
  }
  through(steps.length - 1);
  if (loose.size) items.push({ type: 'tools', tools: Array.from(loose.values()) });
  return segments;
}

export function parseSteer(value: unknown) {
  if (!value || typeof value !== 'object' || !('id' in value) || !('message' in value)) return;
  const { id, message } = value;
  if (typeof id === 'string' && id && typeof message === 'string' && message.trim()) {
    return { type: 'steer' as const, id, content: message };
  }
  return undefined;
}
