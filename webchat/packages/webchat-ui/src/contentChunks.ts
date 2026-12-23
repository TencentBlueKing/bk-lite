import type { Message, ChatSession } from '@webchat/core';

export interface ToolCall {
  id: string;
  name: string;
  args?: string;
  result?: string;
  status: 'running' | 'completed';
}

export type TextChunk = { type: 'text'; content: string; activity?: true };
export type ToolCallsChunk = { type: 'toolCalls'; toolCalls: ToolCall[] };
export type ContentChunk = TextChunk | ToolCallsChunk | { type: 'steer'; id: string; content: string };

export function getContentChunks(message: Message): ContentChunk[] {
  return (message.metadata?.contentChunks as ContentChunk[]) || [];
}

export function splitMessageContent(message: Message, inline = false) {
  const chunks = getContentChunks(message);
  const split = inline ? chunks.reduce((last, chunk, i) => chunk.type !== 'text' || chunk.activity ? i + 1 : last, 0) : 0;
  const timeline = inline ? chunks.slice(0, split) : undefined;
  const answerChunks = chunks.slice(split).flatMap(chunk =>
    chunk.type === 'text' && chunk.content.trim() ? [chunk.content] : []);
  // During a tool call message.content can still hold the last streamed note.
  // Only histories without ordered text need the standalone content fallback.
  if (!answerChunks.length && !timeline?.some(chunk => chunk.type === 'text') &&
      typeof message.content === 'string' && message.content.trim()) {
    answerChunks.push(message.content);
  }
  return { timeline, answerChunks };
}

export function dropTrailingTextChunks(chunks: ContentChunk[]): ContentChunk[] {
  const last = chunks[chunks.length - 1];
  return last?.type === 'text' && !last.activity ? chunks.slice(0, -1) : chunks;
}

export function closeActivityText(chunks: ContentChunk[]): ContentChunk[] {
  const last = chunks[chunks.length - 1];
  return last?.type === 'text' ? [...chunks.slice(0, -1), { ...last, activity: true }] : chunks;
}

export function textFromChunks(chunks: ContentChunk[]): string {
  return chunks
    .filter((chunk): chunk is TextChunk => chunk.type === 'text')
    .map((chunk) => chunk.content)
    .join('');
}

/** Update or append the trailing text chunk. */
export function upsertTextChunk(chunks: ContentChunk[], text: string): ContentChunk[] {
  const lastChunk = chunks[chunks.length - 1];
  if (lastChunk?.type === 'text' && !lastChunk.activity) {
    return [...chunks.slice(0, -1), { type: 'text', content: text }];
  }
  return [...chunks, { type: 'text', content: text }];
}

/** Append a tool-call chunk; returns null when the tool id already exists. */
export function appendToolCallChunk(
  chunks: ContentChunk[],
  toolCall: ToolCall
): ContentChunk[] | null {
  const toolExists = chunks.some(
    (chunk) =>
      chunk.type === 'toolCalls' &&
      chunk.toolCalls.some((tool) => tool.id === toolCall.id)
  );
  if (toolExists) {
    return null;
  }
  return [...chunks, { type: 'toolCalls', toolCalls: [toolCall] }];
}

/** Patch a tool call matched by id across all toolCalls chunks. */
export function patchToolCall(
  chunks: ContentChunk[],
  toolCallId: string,
  patch: Partial<ToolCall>
): ContentChunk[] {
  return chunks.map((chunk) => {
    if (chunk.type !== 'toolCalls') {
      return chunk;
    }
    return {
      ...chunk,
      toolCalls: chunk.toolCalls.map((tool) =>
        tool.id === toolCallId ? { ...tool, ...patch } : tool
      ),
    };
  });
}

/** Append a TOOL_CALL_ARGS delta onto the matching tool call. */
export function appendToolCallArgs(
  chunks: ContentChunk[],
  toolCallId: string,
  delta: string
): ContentChunk[] {
  if (!toolCallId || !delta) {
    return chunks;
  }
  return chunks.map((chunk) => {
    if (chunk.type !== 'toolCalls') {
      return chunk;
    }
    return {
      ...chunk,
      toolCalls: chunk.toolCalls.map((tool) =>
        tool.id === toolCallId ? { ...tool, args: `${tool.args || ''}${delta}` } : tool
      ),
    };
  });
}

export function withUpdatedChunks(
  message: Message,
  chunks: ContentChunk[],
  content?: string
): Message {
  return {
    ...message,
    ...(content !== undefined ? { content } : {}),
    metadata: {
      ...message.metadata,
      contentChunks: chunks,
    },
  };
}

/** Apply a pure chunks transform to React message state for a target id. */
export function mapMessageChunks(
  messages: Message[],
  messageId: string | null,
  transform: (chunks: ContentChunk[], message: Message) => ContentChunk[] | null,
  content?: string
): Message[] {
  if (!messageId) {
    return messages;
  }
  const trailingIndex = messages.length - 1;
  const trailingMessage = messages[trailingIndex];
  if (trailingMessage?.id === messageId) {
    const nextChunks = transform(getContentChunks(trailingMessage), trailingMessage);
    if (nextChunks === null) {
      return messages;
    }
    const nextMessages = [...messages];
    nextMessages[trailingIndex] = withUpdatedChunks(trailingMessage, nextChunks, content);
    return nextMessages;
  }
  return messages.map((msg) => {
    if (msg.id !== messageId) {
      return msg;
    }
    const nextChunks = transform(getContentChunks(msg), msg);
    if (nextChunks === null) {
      return msg;
    }
    return withUpdatedChunks(msg, nextChunks, content);
  });
}

/** Mutate the in-memory session message chunks to match UI state. */
export function syncSessionChunks(
  session: ChatSession | null | undefined,
  messageId: string | null,
  transform: (chunks: ContentChunk[]) => ContentChunk[] | null,
  content?: string
): void {
  if (!session || !messageId) {
    return;
  }
  const trailingIndex = session.messages.length - 1;
  const msgIndex =
    session.messages[trailingIndex]?.id === messageId
      ? trailingIndex
      : session.messages.findIndex((message) => message.id === messageId);
  if (msgIndex === -1) {
    return;
  }
  const current = session.messages[msgIndex];
  const nextChunks = transform(getContentChunks(current));
  if (nextChunks === null) {
    return;
  }
  session.messages[msgIndex] = withUpdatedChunks(current, nextChunks, content);
}
