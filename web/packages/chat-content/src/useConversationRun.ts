import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  activeRun,
  currentTurn,
  ConversationCursor,
  ConversationRequestError,
  conversationRequest,
  inputHistory,
  pendingMessages,
  turnReceipts,
  type ConversationEndpoint,
  type ConversationObserver,
  type ConversationPage,
  type ConversationRun,
  type RunCommand,
} from './conversationRun';

interface RunOptions extends ConversationObserver {
  endpoint?: ConversationEndpoint;
  preferredSession?: () => string | null;
  onSession?: (sessionId: string) => void;
  unavailable: string;
}

const empty: ConversationPage = {
  session_id: '', paused: false, runs: [], instructions: [], events: [], has_more: false,
};

type RequestResult = ConversationPage | false;
type ForkCommand = Extract<RunCommand, { action: 'fork' }>;
type SubmitCommand = Extract<RunCommand, { action: 'submit' | 'steer' }>;

export function useConversationRun(options: RunOptions) {
  const latest = useRef(options);
  latest.current = options;
  const { endpoint } = options;
  const [page, setPage] = useState(empty);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [selectedSession, openSession] = useState('');
  const control = useRef<(command: RunCommand) => Promise<RequestResult>>(async () => false);
  const active = currentTurn(page);
  const waiting = page.runs.find(run => run.status === 'waiting');
  const requestedSession = endpoint?.entry === 'platform' ? endpoint.sessionId : selectedSession;
  const scope = endpoint && [endpoint.entry, endpoint.targetId, requestedSession].join(':');
  const [expiryTick, setExpiryTick] = useState(0);
  const turns = useMemo(() => {
    const result = new Map<string, ConversationPage['runs'][number]>();
    const now = Math.max(expiryTick, Date.now());
    for (const row of page.runs) {
      const file = row.file_delivery;
      const turn: ConversationRun = file && file.expires_at <= now
        ? { ...row, file_delivery: { ...file, status: 'expired', can_retry: false, file_url: undefined } }
        : row;
      result.set(turn.id, turn);
      result.set(turn.client_id, turn);
      if (turn.user_message_id != null) result.set(String(turn.user_message_id), turn);
      if (turn.assistant_message_id != null) result.set(String(turn.assistant_message_id), turn);
    }
    return result;
  }, [page.runs, expiryTick]);
  const turnFor = useCallback((id: string) => turns.get(id), [turns]);
  useEffect(() => {
    const now = Date.now();
    const deadline = page.runs.reduce((earliest, { file_delivery: file }) =>
      file && file.status !== 'expired' && file.expires_at > expiryTick
        ? Math.min(earliest, file.expires_at) : earliest, Infinity);
    if (!Number.isFinite(deadline)) return;
    const timer = setTimeout(() => setExpiryTick(Date.now()), Math.max(0, deadline - now));
    return () => clearTimeout(timer);
  }, [page.runs, expiryTick]);

  useEffect(() => {
    const first = latest.current.endpoint;
    if (!first) return;
    setReady(false);
    setBusy(false);
    setError('');
    setPage(empty);
    let cursor = new ConversationCursor();
    let disposed = false;
    let changing = false;
    let initialized = false;
    let sessionId = requestedSession;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let reader: AbortController | undefined;
    let retryDelay = 1000;
    let readFailed = false;
    let pending: SubmitCommand | undefined;
    let pendingFork: ForkCommand | undefined;

    const schedule = (delay: number, refreshLinks = false) => {
      clearTimeout(timer);
      if (!disposed) timer = setTimeout(() => void request({ action: 'state' }, refreshLinks), delay);
    };
    const request = async (command: RunCommand, refreshLinks = false): Promise<RequestResult> => {
      const writing = command.action !== 'state';
      if (disposed || changing || (writing && !initialized)) return false;
      clearTimeout(timer);
      reader?.abort();
      const controller = new AbortController();
      reader = controller;
      const timeout = setTimeout(() => controller.abort(), 30000);
      if (writing) {
        changing = true;
        setBusy(true);
        setError('');
      }
      try {
        const current = latest.current.endpoint;
        if (!current) return false;
        const next = await conversationRequest({ ...current, sessionId }, command, command.action === 'fork' ? 0 : cursor.after, controller.signal);
        if (disposed || reader !== controller) return false;
        if (command.action === 'fork') {
          // The response belongs to the new conversation. Never replay it into the source.
          pendingFork = undefined;
          schedule(0);
          return next;
        }
        if (command.action === 'clear') {
          cursor = new ConversationCursor();
          pending = undefined;
          sessionId = crypto.randomUUID();
          latest.current.onSession?.(sessionId);
          pendingFork = undefined;
          setPage(previous => ({ ...empty, sessions: previous.sessions?.filter(item => item.session_id !== previous.session_id) }));
          return next;
        }
        if (!initialized && first.entry === 'test') {
          // Resolve a tab's selection against this user's authorized history before replaying any events.
          const preferred = !sessionId && latest.current.preferredSession?.();
          if (preferred && preferred !== next.session_id && next.sessions?.some(item => item.session_id === preferred)) {
            sessionId = preferred;
            schedule(0);
            return next;
          }
          sessionId = next.session_id || current.sessionId;
          latest.current.onSession?.(sessionId);
        }
        cursor.apply(next, latest.current);
        setPage(next);
        if (!next.has_more) {
          initialized = true;
          setReady(true);
        }
        if (pending && (next.runs.some(run => run.client_id === pending?.client_id)
          || next.instructions.some(item => item.client_id === pending?.client_id))) pending = undefined;
        if (readFailed || retryDelay > 1000) setError('');
        readFailed = false;
        retryDelay = 1000;
        if (next.has_more) schedule(0);
        else if (next.runs.some(item => activeRun(item) || (item.file_delivery?.status === 'retrying' && item.file_delivery.expires_at > Date.now()))
          || (!next.paused && next.runs.some(run => run.status === 'queued'))) schedule(500);
        else {
          // Refresh a short-lived signature once, one minute before it expires.
          // A stale response must not turn an idle conversation into a polling loop.
          const now = Date.now();
          let refreshAt = Infinity;
          for (const { file_delivery: file } of next.runs) {
            if (file?.status !== 'ready' || !file.url_expires_at || file.url_expires_at >= file.expires_at) continue;
            const at = file.url_expires_at - 60000;
            if (at > now) refreshAt = Math.min(refreshAt, at);
          }
          if (Number.isFinite(refreshAt)) schedule(refreshAt - now, true);
        }
        return next;
      } catch (reason) {
        if (disposed || reader !== controller) return false;
        readFailed = !writing;
        const rejected = reason instanceof ConversationRequestError;
        if (rejected && command.action === 'fork') pendingFork = undefined;
        if (rejected && (command.action === 'steer' || command.action === 'submit')) pending = undefined;
        setError(rejected ? reason.message : latest.current.unavailable);
        if (!refreshLinks && (!rejected || writing)) {
          schedule(rejected ? 0 : retryDelay);
          if (!rejected) retryDelay = Math.min(15000, retryDelay * 2);
        }
        return false;
      } finally {
        clearTimeout(timeout);
        if (!disposed && writing) {
          changing = false;
          setBusy(false);
        }
      }
    };
    control.current = command => {
      if (changing || !initialized) return Promise.resolve(false);
      if (command.action === 'fork') {
        if (pendingFork && pendingFork.message_id === command.message_id && pendingFork.role === command.role &&
            JSON.stringify(pendingFork.payload) === JSON.stringify(command.payload)) return request(pendingFork);
        pendingFork = command;
      }
      if (command.action === 'submit' || command.action === 'steer') {
        if (pending && JSON.stringify({ ...pending, client_id: '' }) === JSON.stringify({ ...command, client_id: '' })) {
          return request(pending);
        }
        pending = command;
      }
      return request(command);
    };
    const refresh = () => {
      if (!changing && !document.hidden) schedule(0);
    };
    window.addEventListener('online', refresh);
    window.addEventListener('focus', refresh);
    document.addEventListener('visibilitychange', refresh);
    void request({ action: 'state' });
    return () => {
      disposed = true;
      clearTimeout(timer);
      reader?.abort();
      window.removeEventListener('online', refresh);
      window.removeEventListener('focus', refresh);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [scope, requestedSession]);

  const fork = useCallback(async (messageId: string, role: 'user' | 'assistant', payload?: Record<string, unknown>) => {
    const result = await control.current({
      action: 'fork', message_id: messageId, role, fork_session_id: crypto.randomUUID(),
      ...(payload ? { payload, client_id: crypto.randomUUID() } : {}),
    });
    return result || undefined;
  }, []);
  const retryFile = useCallback((turn: ConversationRun) => {
    const file = turn.file_delivery;
    if (file?.status !== 'failed' || !file.can_retry || file.expires_at <= Date.now()) return;
    void control.current({ action: 'retry_file', run_id: turn.id, version: turn.version });
  }, []);
  const feedback = useCallback(async (id: string, value: 'like' | 'dislike' | null) => {
    if (!await control.current({ action: 'feedback', run_id: id, feedback: value })) {
      throw new Error('Feedback was not saved');
    }
  }, []);
  const submit = useCallback((payload: Record<string, unknown>, instructionId?: string) => control.current({
    action: 'submit', client_id: crypto.randomUUID(), payload, instruction_id: instructionId,
  }).then(Boolean), []);
  const steer = useCallback((message: string) => {
    if (!active || active.status === 'stopping') return Promise.resolve(false);
    return control.current({ action: 'steer', run_id: active.id, client_id: crypto.randomUUID(), message }).then(Boolean);
  }, [active]);
  const stop = () => {
    const run = active ?? waiting;
    if (run) void control.current({ action: 'stop', run_id: run.id });
  };
  const queue = {
    pending: pendingMessages(page),
    history: useMemo(() => inputHistory(page), [page]),
    historySession: page.session_id,
    paused: page.paused && !waiting && !active && page.runs.some(run => run.status === 'queued'),
    onResume: () => void control.current({ action: 'resume' }),
    onEdit: async (id: string, message: string) => {
      const run = page.runs.find(item => item.id === id);
      return !!run && Boolean(await control.current({ action: 'edit', run_id: id, message, version: run.version }));
    },
    onMove: (id: string, direction: 'up' | 'down', neighbor: string) => {
      const run = page.runs.find(item => item.id === id);
      if (run) void control.current({ action: 'move', run_id: id, version: run.version, direction, neighbor_id: neighbor });
    },
    onPromote: (id: string) => {
      const run = page.runs.find(item => item.id === id);
      if (active && run?.can_steer) {
        void control.current({ action: 'promote', run_id: id, version: run.version, active_id: active.id });
      }
    },
    onRemove: (id: string) => {
      const run = page.runs.find(item => item.id === id);
      if (run) void control.current({ action: 'cancel', run_id: id, version: run.version });
      else void control.current({ action: 'discard', instruction_id: id });
    },
  };
  return {
    ready, busy, error, active, waiting, submit, steer, stop, queue, receipts: turnReceipts(page),
    fork, feedback, openSession, sessions: page.sessions || [], sessionId: page.session_id,
    turnFor, retryFile,
    clear: () => control.current({ action: 'clear' }).then(Boolean),
  };
}
