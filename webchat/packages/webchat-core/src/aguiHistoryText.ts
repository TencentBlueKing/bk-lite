import { parseSteer } from '@bk-lite/chat-content/timeline';
import { applyPlannedExecutionStep, attachToolCallToCurrentStep, createPlannedExecutionState, finalizePlannedExecutionSteps, plannedStepIndexFromToolEvent, type PlannedExecutionStepData } from '@bk-lite/chat-content/plannedExecution';
import { replayChatContent, isChatContentEvent, type ChatContentState } from '@bk-lite/chat-content/core';
const AGUI_TEXT_EVENT_TYPES = new Set([
  'TEXT_MESSAGE_CONTENT',
  'TEXT_MESSAGE_CHUNK',
]);

const SKIP_CUSTOM_EVENTS = new Set([
  'conversation_steer',
  'agent_step_progress',
  'sub_agent_progress',
  'browser_step_progress',
  'browser_task_received',
  'planned_execution_step',
  'planned_execution_activity',
  'planned_execution_status',
  'skill_view',
  'wiki_citations',
  'wiki_material_write',
  'user_choice_request',
  'user_choice_result',
  'assistant_text_retract',
  'stream_keepalive',
  'planned_step_hidden_text',
  'llm_context_usage',
  'job_script_output',
  'job_record',
]);

/**
 * 进度/元数据类 CUSTOM 事件：只描述执行过程，不该作为聊天气泡展示。
 * 实时流与历史回放共用同一份清单，避免规划 JSON 被降级成正文。
 */
export function isSilentCustomEvent(name: string): boolean {
  return SKIP_CUSTOM_EVENTS.has(name) || isChatContentEvent(name);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function looksLikeAguiEventType(type: string): boolean {
  return (
    type.startsWith('TEXT_MESSAGE_') ||
    type.startsWith('TOOL_CALL_') ||
    type.startsWith('RUN_') ||
    type === 'CUSTOM' ||
    type === 'THINKING' ||
    type === 'THINKING_START' ||
    type === 'THINKING_END'
  );
}

function looksLikeAguiPayload(raw: string): boolean {
  return (
    looksLikeAguiEventType(raw) ||
    raw.includes('TEXT_MESSAGE_') ||
    raw.includes('RUN_STARTED') ||
    raw.includes('TOOL_CALL_') ||
    raw.includes("'type':") ||
    raw.includes('"type":')
  );
}

function escapeNewlinesInStrings(raw: string): string {
  let result = '';
  let inSingle = false;
  let inDouble = false;
  let escaped = false;

  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (escaped) {
      result += ch;
      escaped = false;
      continue;
    }
    if (ch === '\\') {
      result += ch;
      escaped = true;
      continue;
    }
    if (ch === "'" && !inDouble) {
      inSingle = !inSingle;
      result += ch;
      continue;
    }
    if (ch === '"' && !inSingle) {
      inDouble = !inDouble;
      result += ch;
      continue;
    }
    if ((ch === '\n' || ch === '\r') && (inSingle || inDouble)) {
      result += ch === '\n' ? '\\n' : '\\r';
      continue;
    }
    result += ch;
  }
  return result;
}

function normalizePythonJson(raw: string): string {
  const escapedRaw = escapeNewlinesInStrings(raw);
  let result = '';
  let inSingle = false;
  let inDouble = false;
  let escaped = false;
  let token = '';

  const flushToken = () => {
    if (!token) return;
    if (!inSingle && !inDouble) {
      if (token === 'None') result += 'null';
      else if (token === 'True') result += 'true';
      else if (token === 'False') result += 'false';
      else result += token;
    } else {
      result += token;
    }
    token = '';
  };

  for (let i = 0; i < escapedRaw.length; i += 1) {
    const ch = escapedRaw[i];
    if (inSingle || inDouble) {
      if (escaped) {
        result += ch;
        escaped = false;
        continue;
      }
      if (ch === '\\') {
        result += ch;
        escaped = true;
        continue;
      }
      if (inSingle && ch === "'") {
        result += '"';
        inSingle = false;
        continue;
      }
      if (inDouble && ch === '"') {
        result += '"';
        inDouble = false;
        continue;
      }
      if (ch === '\n') {
        result += '\\n';
        continue;
      }
      if (inSingle && ch === '"') {
        result += '\\"';
        continue;
      }
      result += ch;
      continue;
    }
    if (ch === "'") {
      flushToken();
      inSingle = true;
      result += '"';
      continue;
    }
    if (ch === '"') {
      flushToken();
      inDouble = true;
      result += '"';
      continue;
    }
    if (/[A-Za-z_]/.test(ch)) {
      token += ch;
      continue;
    }
    flushToken();
    result += ch;
  }
  flushToken();
  return result;
}

function splitTopLevelObjects(value: string): string[] {
  const objects: string[] = [];
  let inSingle = false;
  let inDouble = false;
  let escaped = false;
  let depth = 0;
  let startIndex = -1;

  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (ch === '\\') {
      escaped = true;
      continue;
    }
    if (ch === "'" && !inDouble) {
      inSingle = !inSingle;
      continue;
    }
    if (ch === '"' && !inSingle) {
      inDouble = !inDouble;
      continue;
    }
    if (inSingle || inDouble) continue;
    if (ch === '{') {
      if (depth === 0) startIndex = i;
      depth += 1;
      continue;
    }
    if (ch === '}') {
      depth -= 1;
      if (depth === 0 && startIndex >= 0) {
        objects.push(value.slice(startIndex, i + 1));
        startIndex = -1;
      }
    }
  }
  return objects;
}

function parseJsonValue(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    try {
      return JSON.parse(normalizePythonJson(raw));
    } catch {
      return null;
    }
  }
}

function parseAguiEvents(raw: string): Record<string, unknown>[] | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  const direct = parseJsonValue(trimmed);
  if (Array.isArray(direct)) {
    return direct.filter(isRecord);
  }
  if (isRecord(direct) && typeof direct.type === 'string') {
    return [direct];
  }
  const slices = splitTopLevelObjects(trimmed);
  if (slices.length === 0) {
    return null;
  }
  const parsed = slices.map(parseJsonValue).filter(isRecord);
  return parsed.length > 0 ? parsed : null;
}

function customEventText(value: unknown): string {
  if (typeof value === 'string') {
    return value;
  }
  if (!isRecord(value)) {
    return '';
  }
  if (typeof value.markdown === 'string') return value.markdown;
  if (typeof value.content === 'string') return value.content;
  if (typeof value.description === 'string') return value.description;
  if (typeof value.title === 'string') return value.title;
  return '';
}

function assembleThinkingFromEvents(events: Record<string, unknown>[]): string {
  let thinking = '';
  for (const event of events) {
    const type = event.type;
    if (
      (type === 'THINKING' || type === 'THINKING_TEXT_MESSAGE_CONTENT') &&
      event.delta != null
    ) {
      thinking += String(event.delta);
    }
  }
  return thinking;
}

function assembleTextFromEvents(events: Record<string, unknown>[]): string {
  let text = '';
  for (const event of events) {
    const type = event.type;
    if (typeof type !== 'string') {
      continue;
    }
    if (AGUI_TEXT_EVENT_TYPES.has(type) && event.delta != null) {
      text += String(event.delta);
      continue;
    }
    if (type === 'CUSTOM') {
      if (typeof event.name === 'string' && SKIP_CUSTOM_EVENTS.has(event.name)) {
        continue;
      }
      const custom = customEventText(event.value);
      if (custom) {
        text += (text && !text.endsWith('\n') ? '\n' : '') + custom;
      }
    }
  }
  return text.trim();
}

export type HistoryToolCall = {
  id: string;
  name: string;
  args?: string;
  result?: string;
  status: 'running' | 'completed';
};

export type HistoryContentChunk =
  | { type: 'text'; content: string; activity?: true }
  | { type: 'steer'; id: string; content: string }
  | { type: 'toolCalls'; toolCalls: HistoryToolCall[] };

function eventToolCallId(event: Record<string, unknown>): string {
  if (typeof event.toolCallId === 'string' && event.toolCallId) {
    return event.toolCallId;
  }
  if (typeof event.tool_call_id === 'string' && event.tool_call_id) {
    return event.tool_call_id;
  }
  return '';
}

function eventToolCallName(event: Record<string, unknown>): string {
  if (typeof event.toolCallName === 'string' && event.toolCallName) {
    return event.toolCallName;
  }
  if (typeof event.tool_call_name === 'string' && event.tool_call_name) {
    return event.tool_call_name;
  }
  return 'Unknown Tool';
}

function assembleContentChunksFromEvents(events: Record<string, unknown>[], inline: boolean): HistoryContentChunk[] {
  const chunks: HistoryContentChunk[] = [];
  const toolsById = new Map<string, HistoryToolCall>();
  let textBuffer = '';
  let textMessageId: string | undefined;

  const flushText = (activity = false) => {
    if (!textBuffer) {
      return;
    }
    chunks.push({ type: 'text', content: textBuffer, ...(activity ? { activity: true } : {}) });
    textBuffer = '';
  };

  const upsertTool = (id: string, patch: Partial<HistoryToolCall>) => {
    if (!id) {
      return;
    }
    let tool = toolsById.get(id);
    if (!tool) {
      flushText();
      tool = {
        id,
        name: patch.name || 'Unknown Tool',
        status: patch.status || 'running',
      };
      toolsById.set(id, tool);
      const last = chunks[chunks.length - 1];
      if (last && last.type === 'toolCalls') {
        last.toolCalls.push(tool);
      } else {
        chunks.push({ type: 'toolCalls', toolCalls: [tool] });
      }
    }
    if (patch.name) tool.name = patch.name;
    if (patch.status) tool.status = patch.status;
    if (patch.args !== undefined) tool.args = patch.args;
    if (patch.result !== undefined) tool.result = patch.result;
  };

  for (const event of events) {
    const type = event.type;
    if (typeof type !== 'string') {
      continue;
    }
    if (inline && type === 'TEXT_MESSAGE_START' && event.role !== 'user') {
      const next = event.messageId ?? event.message_id;
      if (typeof next === 'string' && next) {
        if (textMessageId && textMessageId !== next) flushText(true);
        textMessageId = next;
      }
      continue;
    }
    if (inline && type === 'CUSTOM' && event.name === 'conversation_steer') {
      const steer = parseSteer(event.value);
      if (steer) {
        flushText(true);
        chunks.push(steer);
        textMessageId = undefined;
      }
      continue;
    }
    if (inline && type === 'CUSTOM' && event.name === 'assistant_text_retract') {
      textBuffer = '';
      continue;
    }
    if (type === 'TOOL_CALL_START') {
      textMessageId = undefined;
      upsertTool(eventToolCallId(event), {
        name: eventToolCallName(event),
        status: 'running',
      });
      continue;
    }
    if (type === 'TOOL_CALL_ARGS') {
      const id = eventToolCallId(event);
      const delta = event.delta == null ? '' : String(event.delta);
      const existing = toolsById.get(id);
      if (existing) {
        existing.args = `${existing.args || ''}${delta}`;
      } else if (delta) {
        upsertTool(id, { args: delta, status: 'running' });
      }
      continue;
    }
    if (type === 'TOOL_CALL_END') {
      upsertTool(eventToolCallId(event), { status: 'completed' });
      continue;
    }
    if (type === 'TOOL_CALL_RESULT') {
      const result = event.content == null ? '' : String(event.content);
      upsertTool(eventToolCallId(event), {
        result,
        status: 'completed',
      });
      continue;
    }
    if (AGUI_TEXT_EVENT_TYPES.has(type) && event.delta != null) {
      textBuffer += String(event.delta);
      continue;
    }
    if (type === 'CUSTOM') {
      if (typeof event.name === 'string' && SKIP_CUSTOM_EVENTS.has(event.name)) {
        continue;
      }
      const custom = customEventText(event.value);
      if (custom) {
        textBuffer += (textBuffer && !textBuffer.endsWith('\n') ? '\n' : '') + custom;
      }
    }
  }
  flushText();
  return chunks;
}

export function eventsFromUnknown(content: unknown): Record<string, unknown>[] | null {
  if (typeof content === 'string') {
    if (!looksLikeAguiPayload(content)) {
      return null;
    }
    return parseAguiEvents(content);
  }
  if (Array.isArray(content)) {
    const records = content.filter(isRecord);
    if (records.some((item) => typeof item.type === 'string' && looksLikeAguiEventType(item.type))) {
      return records;
    }
    return null;
  }
  if (isRecord(content) && typeof content.type === 'string' && looksLikeAguiEventType(content.type)) {
    return [content];
  }
  return null;
}

/** Collapse stored AG-UI event dumps into readable assistant text, thinking, and tool chunks. */
export function assembleAguiHistoryParts(
  content: unknown
): { text: string; thinking: string; contentChunks: HistoryContentChunk[]; structured: ChatContentState; plannedSteps: PlannedExecutionStepData[] } | null {
  const events = eventsFromUnknown(content);
  if (!events || events.length === 0) {
    return null;
  }
  let plan = createPlannedExecutionState();
  let inline = false;
  for (const event of events) {
    if (event.type === 'RUN_STARTED') {
      const raw = event.rawEvent ?? event.raw_event;
      inline = isRecord(raw) && raw.inline_activity === true;
    }
    if (event.type === 'CUSTOM' && event.name === 'planned_execution_step') plan = applyPlannedExecutionStep(plan, event.value as Record<string, unknown>);
    if (event.type === 'TOOL_CALL_START') plan = attachToolCallToCurrentStep(plan, String(event.toolCallId || ''), plannedStepIndexFromToolEvent(event));
  }
  const contentChunks = assembleContentChunksFromEvents(events, inline);
  const last = contentChunks[contentChunks.length - 1];
  const answer = last?.type === 'text' && !last.activity ? last.content.trim() : '';
  return {
    plannedSteps: events.some(event => event.type === 'RUN_FINISHED') ? finalizePlannedExecutionSteps(plan).steps : plan.steps,
    structured: replayChatContent(events),
    text: inline ? answer : assembleTextFromEvents(events),
    thinking: assembleThinkingFromEvents(events),
    contentChunks,
  };
}

/** Collapse stored AG-UI event dumps into readable assistant text. */
export function assembleAguiHistoryText(content: unknown): string | null {
  const parts = assembleAguiHistoryParts(content);
  return parts ? parts.text : null;
}
