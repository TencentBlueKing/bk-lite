export interface JobOutputTarget {
  name?: string;
  ip?: string;
  stdout?: string;
  stderr?: string;
  exit_code?: number | null;
  timed_out?: boolean;
}

export interface JobOutputValue {
  task_id: number;
  status: string;
  targets: JobOutputTarget[];
  result_url?: string;
  waited_seconds?: number;
  kind?: string;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const asText = (value: unknown) => typeof value === 'string' ? value : '';

export function parseJobOutput(value: unknown): JobOutputValue | undefined {
  if (!isRecord(value)) return undefined;
  const rawId = value.task_id;
  const taskId = typeof rawId === 'string' && /^\d+$/.test(rawId) ? Number(rawId) : rawId;
  if (typeof taskId !== 'number' || !Number.isSafeInteger(taskId) || taskId <= 0) return undefined;

  const targets = Array.isArray(value.targets) ? value.targets.filter(isRecord).map(target => ({
    name: asText(target.name),
    ip: asText(target.ip),
    stdout: asText(target.stdout),
    stderr: asText(target.stderr),
    exit_code: typeof target.exit_code === 'number' && Number.isInteger(target.exit_code) ? target.exit_code : null,
    timed_out: target.timed_out === true,
  })) : [];

  return {
    task_id: taskId,
    status: asText(value.status),
    targets,
    result_url: typeof value.result_url === 'string' ? value.result_url : undefined,
    waited_seconds: typeof value.waited_seconds === 'number' ? value.waited_seconds : undefined,
    kind: typeof value.kind === 'string' ? value.kind : undefined,
  };
}

const JOB_RESULT_URL = /^\/job\/execution\/job-record\?id=\d+$/;

const escapeHtml = (value: string) =>
  value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

const waitedPrefix = (seconds: number | undefined) => {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) {
    return '';
  }
  if (seconds >= 60) {
    return `已等待 ${Math.floor(seconds / 60)} 分钟`;
  }
  return `已等待 ${Math.floor(seconds)} 秒`;
};

const waitText = (seconds: number | undefined) => {
  const waited = waitedPrefix(seconds);
  return waited ? `${waited}，还没有脚本输出。` : '还没有脚本输出。';
};

const fileWaitText = (seconds: number | undefined) => {
  const waited = waitedPrefix(seconds);
  const action = '到作业管理查看任务状态。';
  return waited ? `${waited}。${action}` : action;
};

export const jobOutputTitle = (value: JobOutputValue) => `作业 ${value.task_id}：${value.status}`;

export const renderJobOutputHtml = (value: JobOutputValue) => {
  const targets = value.targets;
  const produced = targets.some((target) => Boolean(target.stdout || target.stderr || target.timed_out));
  const heading = escapeHtml(jobOutputTitle(value));
  if (!produced) {
    const url = value.result_url && JOB_RESULT_URL.test(value.result_url) ? value.result_url : '';
    const link = url
      ? `<p><a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">查看作业 ${value.task_id} 的结果</a></p>`
      : '';
    const detail = value.kind === 'file' ? fileWaitText(value.waited_seconds) : waitText(value.waited_seconds);
    return `<div class="job-script-output"><p>${heading}。${escapeHtml(detail)}</p>${link}</div>`;
  }
  const blocks = targets.map((target) => {
    const title = [target.name, target.ip].filter(Boolean).join(' ');
    const timeout = target.timed_out ? '\n该目标执行超时' : '';
    const body = `stdout:\n${target.stdout || ''}\nstderr:\n${target.stderr || ''}${timeout}`;
    return `<p>${escapeHtml(title || '目标')}</p><pre>${escapeHtml(body)}</pre>`;
  }).join('');
  return `<div class="job-script-output"><p>${heading}</p>${blocks}</div>`;
};
