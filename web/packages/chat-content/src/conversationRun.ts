export interface ConversationEndpoint {
  url: string;
  entry: 'test' | 'platform';
  targetId: number;
  sessionId: string;
  headers?: Record<string, string>;
  credentials?: RequestCredentials;
}

export interface FileDelivery {
  status: 'ready' | 'failed' | 'expired' | 'retrying';
  file_type: 'docx' | 'xlsx' | 'pptx' | 'pdf';
  can_retry: boolean;
  expires_at: number;
  url_expires_at?: number;
  filename?: string;
  file_url?: string;
  attachment_asset_id?: number;
  partial?: boolean;
  message?: string;
}

export interface ConversationRun {
  file_delivery?: FileDelivery;
  id: string;
  client_id: string;
  execution_id: string;
  status: 'queued' | 'running' | 'stopping' | 'stopped' | 'failed' | 'waiting' | 'completed' | 'cancelled';
  message: string;
  version: number;
  priority?: boolean;
  can_replay?: boolean;
  can_steer?: boolean;
  feedback?: 'like' | 'dislike' | null;
  created_at: number;
  user_message_id?: number | null;
  assistant_message_id?: number | null;
  attachments?: { id: number; name: string; mime: string; size: number; status: string }[];
  choice_id?: string;
  choice_option?: string;
  choice_options?: string[];
}

interface Instruction {
  id: string;
  run_id: string;
  client_id: string;
  message: string;
  inline?: boolean;
  status: 'pending' | 'read' | 'unread' | 'unknown';
}

export interface ConversationPage {
  session_id: string;
  paused: boolean;
  sessions?: { session_id: string; title: string }[];
  fork_attachments?: ConversationRun['attachments'];
  runs: ConversationRun[];
  instructions: Instruction[];
  events: { seq: number; run_id: string; event: Record<string, unknown> }[];
  has_more: boolean;
}

export type RunCommand =
  | { action: 'state' | 'resume' | 'clear' }
  | { action: 'submit'; client_id: string; payload: Record<string, unknown>; instruction_id?: string }
  | { action: 'steer'; run_id: string; client_id: string; message: string }
  | { action: 'retry_file'; run_id: string; version: number }
  | { action: 'feedback'; run_id: string; feedback: 'like' | 'dislike' | null }
  | { action: 'fork'; role: 'user' | 'assistant'; message_id: string; fork_session_id: string; payload?: Record<string, unknown>; client_id?: string }
  | { action: 'stop'; run_id: string }
  | { action: 'edit'; run_id: string; version: number; message: string }
  | { action: 'move'; run_id: string; version: number; direction: 'up' | 'down'; neighbor_id: string }
  | { action: 'promote'; run_id: string; version: number; active_id: string }
  | { action: 'cancel'; run_id: string; version: number }
  | { action: 'discard'; instruction_id: string };

export interface ConversationObserver {
  onStart: (run: ConversationRun) => void;
  onEvent: (event: Record<string, unknown>, restoring: boolean) => void;
  onEnd: (run: ConversationRun) => void;
  hasAnswer?: (run: ConversationRun) => boolean;
}

export const activeRun = (run: ConversationRun) => run.status === 'running' || run.status === 'stopping';

// The dispatched head already owns the turn while the worker is picking it up.
// Keep the same message and event handler through the queued → running transition.
export function currentTurn(page: ConversationPage) {
  const active = page.runs.find(activeRun);
  if (active || page.paused || page.runs.some(run => run.status === 'waiting')) return active;
  return page.runs.find(run => run.status === 'queued' && run.priority)
    ?? page.runs.find(run => run.status === 'queued');
}

export interface TurnReceipt {
  status: ConversationRun['status'];
  read: { id: string; message: string }[];
}

export function turnReceipts(page: ConversationPage) {
  const receipts = new Map<string, TurnReceipt>();
  const byRun = new Map<string, TurnReceipt>();
  for (const run of page.runs) {
    if (activeRun(run) || run.status === 'queued' || run.status === 'cancelled') continue;
    const receipt: TurnReceipt = { status: run.status, read: [] };
    byRun.set(run.id, receipt);
    receipts.set(run.client_id, receipt);
    if (run.user_message_id != null) receipts.set(String(run.user_message_id), receipt);
  }
  for (const item of page.instructions) {
    if (item.status === 'read' && !item.inline) byRun.get(item.run_id)?.read.push(item);
  }
  return receipts;
}

export function pendingMessages(page: ConversationPage) {
  const current = currentTurn(page);
  const waiting = page.runs.filter(run => run.status === 'queued' && run.id !== current?.id);
  const movable = (run?: ConversationRun) => run && !run.priority && !run.choice_id ? run.id : undefined;
  return [
    ...page.instructions.filter(item => item.status !== 'read' || (!item.inline && item.run_id === current?.id)).map(item => ({
      id: item.id, text: item.message, state: item.status, editable: item.status === 'unread',
    })),
    ...waiting.map((item, index) => ({
      id: item.id, text: item.message || item.attachments?.map(file => file.name).join('、') || '',
      state: 'queued' as const, editable: Boolean(item.message && !item.choice_id),
      version: item.version,
      canSteer: current && current.status !== 'stopping' ? item.can_steer : undefined,
      up: movable(item) && movable(waiting[index - 1]),
      down: movable(item) && movable(waiting[index + 1]),
      files: item.attachments?.map(file => file.name),
    })),
  ];
}

export function inputHistory(page: ConversationPage) {
  const additions = new Map<string, string[]>();
  for (const item of page.instructions) {
    if (item.status !== 'read') continue;
    const texts = additions.get(item.run_id) ?? [];
    texts.push(item.message);
    additions.set(item.run_id, texts);
  }
  const history: string[] = [];
  for (const run of page.runs) {
    if (run.status === 'cancelled' || run.status === 'queued' || run.priority || run.choice_id) continue;
    if (run.message.trim()) history.push(run.message);
    history.push(...(additions.get(run.id) ?? []));
  }
  return history;
}

// One subscription owns the cursor and the active AG-UI handler. Only a complete page
// can settle a run, since the last event may still be in the next response.
export class ConversationCursor {
  after = 0;
  private current?: ConversationRun;
  private seen = new Set<string>();
  private restoring = true;

  apply(page: ConversationPage, observer: ConversationObserver) {
    const runs = new Map(page.runs.map(run => [run.id, run]));
    const finish = () => {
      if (!this.current) return;
      observer.onEnd(runs.get(this.current.id) ?? this.current);
      this.current = undefined;
    };
    const start = (run: ConversationRun) => {
      if (this.seen.has(run.id)) return;
      finish();
      this.seen.add(run.id);
      if (observer.hasAnswer?.(run)) return;
      this.current = run;
      observer.onStart(run);
    };
    // A stop may be acknowledged before the model emitted its first event.
    const stopped = page.runs.filter(run => run.status === 'stopped' && !this.seen.has(run.id));
    const restoreStops = (before?: ConversationRun) => {
      while (stopped.length && (!before || page.runs.indexOf(stopped[0]) < page.runs.indexOf(before))) {
        const run = stopped.shift()!;
        if (!this.seen.has(run.id)) {
          start(run);
          finish();
        }
      }
    };
    for (const { seq, run_id, event } of page.events) {
      if (seq <= this.after) continue;
      const run = runs.get(run_id);
      if (run && run.status !== 'cancelled') {
        if (!this.seen.has(run.id)) restoreStops(run);
        start(run);
        if (this.current?.id === run.id) observer.onEvent(event, this.restoring);
      }
      this.after = seq;
    }
    if (page.has_more) return;
    const current = currentTurn(page);
    if (this.current && this.current.id !== current?.id) finish();
    if (!this.current) restoreStops();
    if (current) start(current);
    this.restoring = false;
  }
}

export class ConversationRequestError extends Error {}

export async function conversationRequest(endpoint: ConversationEndpoint, command: RunCommand, after: number, signal: AbortSignal) {
  const response = await fetch(endpoint.url, {
    method: 'POST',
    credentials: endpoint.credentials ?? 'include',
    headers: { ...endpoint.headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...command, entry: endpoint.entry, target_id: endpoint.targetId,
      session_id: endpoint.sessionId, after,
    }),
    signal,
  });
  if (response.status >= 500 || response.status === 429) throw new Error(`HTTP ${response.status}`);
  const result = await response.json();
  if (!response.ok || result.result !== true) {
    throw new ConversationRequestError(result.message || `HTTP ${response.status}`);
  }
  const data: ConversationPage = result.data;
  const expectedSession = command.action === 'fork' ? command.fork_session_id : endpoint.sessionId;
  if (!data || !Array.isArray(data.events) || !Array.isArray(data.runs) || !Array.isArray(data.instructions) ||
    (expectedSession && data.session_id !== expectedSession && command.action !== 'clear')) {
    throw new Error('Invalid conversation state');
  }
  return data;
}
