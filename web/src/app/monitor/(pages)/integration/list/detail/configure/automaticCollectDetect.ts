export interface CollectDetectFingerprintInput {
  monitorPluginId: number;
  monitorObjectId: number;
  nodeId: unknown;
  instance: Record<string, unknown>;
}

export interface CollectDetectTaskLike {
  status: 'pending' | 'running' | 'success' | 'failed' | 'warning' | 'stopped';
  warning_type?: 'no_permission' | 'rate_limit';
  error_message?: string;
  result?: {
    warning_code?: string;
    has_metrics?: boolean;
    stdout?: unknown;
    stderr?: unknown;
    exit_code?: number;
    request_url?: unknown;
  } | null;
}

export interface CollectDetectState extends CollectDetectTaskLike {
  fingerprint?: string;
  result?: Record<string, any>;
  started_at?: string | null;
  finished_at?: string | null;
  debug_timeout?: number;
  wait_stopped?: boolean;
}

export const DEFAULT_COLLECT_DETECT_TIMEOUT_SECONDS = 60;
export const HTTP_COLLECT_DETECT_TIMEOUT_SECONDS = 120;
export const COLLECT_DETECT_TIMEOUT_MAX_SECONDS = 600;
export const COLLECT_DETECT_FORM_TIMEOUT_MIN_SECONDS = 15;
export const COLLECT_DETECT_FORM_TIMEOUT_MARGIN_SECONDS = 10;
export const COLLECT_DETECT_POLL_INTERVAL_MS = 2000;
export const COLLECT_DETECT_POLL_MARGIN_SECONDS = 20;
/** 批量创建必须低于后端 2/second，并发 1 再留启动间隔。 */
export const COLLECT_DETECT_BATCH_CONCURRENCY = 1;
export const COLLECT_DETECT_BATCH_START_GAP_MS = 600;

export const defaultCollectDetectTimeoutSeconds = (collectType?: string | null) =>
  String(collectType || '')
    .trim()
    .toLowerCase() === 'http'
    ? HTTP_COLLECT_DETECT_TIMEOUT_SECONDS
    : DEFAULT_COLLECT_DETECT_TIMEOUT_SECONDS;

const COLLECT_DETECT_DURATION_PATTERN =
  /^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:\s*([sm]))?\s*$/i;

/** 与后端 `_parse_positive_duration_seconds` 同口径。无效或非正数返回 null。 */
export const parseCollectDetectDurationSeconds = (
  value: unknown
): number | null => {
  if (typeof value === 'boolean' || value == null || value === '') {
    return null;
  }
  let number: number;
  let multiplier = 1;
  if (typeof value === 'number') {
    number = value;
  } else if (typeof value === 'string') {
    const matched = COLLECT_DETECT_DURATION_PATTERN.exec(value);
    if (!matched) return null;
    number = Number(matched[1]);
    if ((matched[2] || '').toLowerCase() === 'm') {
      multiplier = 60;
    }
  } else {
    return null;
  }
  const seconds = number * multiplier;
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return null;
  }
  return seconds;
};

const clampFormDetectTimeout = (seconds: number) => {
  if (seconds < COLLECT_DETECT_FORM_TIMEOUT_MIN_SECONDS) {
    return COLLECT_DETECT_FORM_TIMEOUT_MIN_SECONDS;
  }
  if (seconds > COLLECT_DETECT_TIMEOUT_MAX_SECONDS) {
    return COLLECT_DETECT_TIMEOUT_MAX_SECONDS;
  }
  return Math.trunc(seconds);
};

/**
 * 非脚本探测超时，优先级与后端 `_resolve_nonscript_runtime_timeout` 一致：
 * 表单 timeout（+10s 启动余量，15–600s）→ http 的 interval（15–600s）→ 120/60 默认。
 * 返回值可直接作为请求体 timeout，后端不会再加一次余量。
 */
export const resolveCollectDetectTimeoutSeconds = (
  collectType?: string | null,
  instance?: Record<string, unknown> | null
) => {
  const formTimeout = parseCollectDetectDurationSeconds(instance?.timeout);
  if (formTimeout != null) {
    return clampFormDetectTimeout(
      formTimeout + COLLECT_DETECT_FORM_TIMEOUT_MARGIN_SECONDS
    );
  }
  if (
    String(collectType || '')
      .trim()
      .toLowerCase() === 'http'
  ) {
    const interval = parseCollectDetectDurationSeconds(instance?.interval);
    if (interval != null) {
      return clampFormDetectTimeout(interval);
    }
  }
  return defaultCollectDetectTimeoutSeconds(collectType);
};

export const collectDetectMaxRetries = (
  debugTimeoutSeconds: number,
  marginSeconds = COLLECT_DETECT_POLL_MARGIN_SECONDS
) => {
  const timeout = Number(debugTimeoutSeconds);
  const safe =
    Number.isFinite(timeout) && timeout > 0
      ? timeout
      : DEFAULT_COLLECT_DETECT_TIMEOUT_SECONDS;
  return Math.max(
    1,
    Math.ceil(
      ((safe + marginSeconds) * 1000) / COLLECT_DETECT_POLL_INTERVAL_MS
    ) + 2
  );
};

export const isEmptyCollectDetectMetrics = (task: {
  result?: { warning_code?: string } | null;
}) => task?.result?.warning_code === 'empty_metrics';

/** 与后端 NODE_DETECT_BUSY_MESSAGE 对齐的稳定片段，用来识别节点并发 429。 */
export const COLLECT_DETECT_NODE_BUSY_SNIPPET =
  '同一采集节点同时进行的探测已达上限';

export type CollectDetectCreateFailureKind = 'rate_limit' | 'no_permission' | 'failed';

export const classifyCollectDetectCreateError = (
  status?: number,
  message?: string
): { kind: CollectDetectCreateFailureKind; preserveMessage: boolean } => {
  const text = String(message || '');
  const nodeBusy = text.includes(COLLECT_DETECT_NODE_BUSY_SNIPPET);
  if (
    status === 429 ||
    nodeBusy ||
    text.includes('频繁') ||
    text.toLowerCase().includes('throttle')
  ) {
    return { kind: 'rate_limit', preserveMessage: nodeBusy };
  }
  if (
    status === 403 ||
    text.includes('无权') ||
    text.includes('权限') ||
    text.toLowerCase().includes('permission') ||
    text.includes('Unauthorized')
  ) {
    return { kind: 'no_permission', preserveMessage: false };
  }
  return { kind: 'failed', preserveMessage: false };
};

export const summarizeCollectDetectError = (message?: string, limit = 80) => {
  const text = String(message || '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!text) return '';
  if (text.length <= limit) return text;
  return `${text.slice(0, limit)}…`;
};

export interface CollectDetectOutputBlock {
  label: 'stdout' | 'stderr';
  value: string;
}

export const getCollectDetectOutputBlocks = (task: {
  result?: { stdout?: unknown; stderr?: unknown } | null;
}): CollectDetectOutputBlock[] => {
  const result = task.result || {};
  const blocks: CollectDetectOutputBlock[] = [];
  if (
    result.stdout !== undefined &&
    result.stdout !== null &&
    String(result.stdout) !== ''
  ) {
    blocks.push({ label: 'stdout', value: String(result.stdout) });
  }
  if (
    result.stderr !== undefined &&
    result.stderr !== null &&
    String(result.stderr) !== ''
  ) {
    blocks.push({ label: 'stderr', value: String(result.stderr) });
  }
  return blocks;
};

export const collectDetectAlertType = (
  tone: CollectDetectPresentationTone
): 'error' | 'warning' | null => {
  if (tone === 'error') return 'error';
  if (tone === 'warning') return 'warning';
  return null;
};

const defaultSleep = (ms: number) =>
  new Promise<void>((resolve) => {
    setTimeout(resolve, ms);
  });

export async function runWithLimitedConcurrency<T>(
  items: readonly T[],
  worker: (item: T) => Promise<unknown>,
  options?: {
    concurrency?: number;
    gapMs?: number;
    sleep?: (ms: number) => Promise<void>;
  }
): Promise<void> {
  const concurrency = Math.max(
    1,
    Math.min(2, options?.concurrency ?? COLLECT_DETECT_BATCH_CONCURRENCY)
  );
  const gapMs = options?.gapMs ?? COLLECT_DETECT_BATCH_START_GAP_MS;
  const sleep = options?.sleep ?? defaultSleep;
  if (!items.length) return;
  const queue = [...items];
  let startedCount = 0;
  let gate: Promise<void> = Promise.resolve();
  const waitForTurn = () => {
    const run = gate.then(async () => {
      if (startedCount > 0 && gapMs > 0) {
        await sleep(gapMs);
      }
      startedCount += 1;
    });
    gate = run.then(
      () => undefined,
      () => undefined
    );
    return run;
  };
  const runners = Array.from(
    { length: Math.min(concurrency, queue.length) },
    async () => {
      while (queue.length) {
        const item = queue.shift();
        if (item === undefined) return;
        await waitForTurn();
        await worker(item);
      }
    }
  );
  await Promise.all(runners);
}

export type CollectDetectPresentationTone = 'processing' | 'success' | 'error' | 'warning';

export const stableStringify = (value: unknown): string => {
  if (Array.isArray(value)) {
    return `[${value.map(stableStringify).join(',')}]`;
  }
  if (value && typeof value === 'object') {
    return `{${Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${stableStringify((value as Record<string, unknown>)[key])}`)
      .join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
};

export const buildCollectDetectFingerprint = ({
  monitorPluginId,
  monitorObjectId,
  nodeId,
  instance,
}: CollectDetectFingerprintInput) =>
  stableStringify({
    monitor_plugin_id: monitorPluginId,
    monitor_object_id: monitorObjectId,
    node_id: nodeId,
    instance,
  });

export const shouldAcceptCollectDetectResult = (
  task: { rowKey: string; fingerprint: string },
  activeFingerprints: Record<string, string>
) => activeFingerprints[task.rowKey] === task.fingerprint;

export const getRowsForBatchCollectDetect = <T extends { key?: unknown }>(
  rows: T[],
  selectedRowKeys: unknown[]
) => {
  const selected = new Set(selectedRowKeys.map(String));
  return rows.filter((row) => row.key !== undefined && selected.has(String(row.key)));
};

export const getCollectDetectResultPresentation = (
  task: CollectDetectTaskLike
): { tone: CollectDetectPresentationTone; titleKey: string } => {
  if (task.status === 'warning') {
    return {
      tone: 'warning',
      titleKey: 'monitor.integrations.trialRunWarning',
    };
  }
  if (isEmptyCollectDetectMetrics(task)) {
    return {
      tone: 'warning',
      titleKey: 'monitor.integrations.collectDetectEmptyMetrics',
    };
  }
  if (task.status === 'success') {
    return {
      tone: 'success',
      titleKey: 'monitor.integrations.collectDetectSuccess',
    };
  }
  if (task.status === 'failed') {
    return {
      tone: 'error',
      titleKey: 'monitor.integrations.collectDetectFailed',
    };
  }
  return {
    tone: 'processing',
    titleKey: 'monitor.integrations.collectDetectRunning',
  };
};

export type CollectDetectMode = 'single' | 'batch';

/**
 * 测试完成时是否自动弹出结果窗口的策略。
 *
 * 产品决策（2026-07-XX）：测试完成后不主动弹窗，由用户点击列表里的状态标签自行查看。
 * 启动时的 toast 提示（"批量测试已启动 N 条"）保留，因为它属于开始反馈，不算完成态。
 *
 * 拆为独立函数而非内联常量，便于后续产品调整策略时只改一处。
 */
export const shouldAutoShowCollectDetectResultOnComplete = (
  mode: CollectDetectMode
): boolean => {
  switch (mode) {
    case 'single':
    case 'batch':
      return false;
  }
};
