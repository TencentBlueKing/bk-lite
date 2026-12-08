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
  tool_call_id?: string;
  job_name?: string;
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
    ...(typeof value.tool_call_id === 'string' && value.tool_call_id.trim() ? { tool_call_id: value.tool_call_id } : {}),
    job_name: typeof value.job_name === 'string' ? value.job_name : undefined,
    status: asText(value.status),
    targets,
    result_url: typeof value.result_url === 'string' ? value.result_url : undefined,
    waited_seconds: typeof value.waited_seconds === 'number' ? value.waited_seconds : undefined,
    kind: typeof value.kind === 'string' ? value.kind : undefined,
  };
}

export const jobOutputTitle = (value: JobOutputValue) => `作业 ${value.task_id}：${value.status}`;
