/**
 * 执行记录的返回只看这次从哪一页进来。
 * 快速执行和文件分发要回到原页面，并靠暂存把提交前的表单填回去。
 */

export const RECORD_ENTRY = {
  quickExec: 'quick-exec',
  fileDist: 'file-dist',
  home: 'home',
  scriptLibrary: 'script-library',
  playbookLibrary: 'playbook-library',
  cronTask: 'cron-task',
} as const;

export type RecordEntry = (typeof RECORD_ENTRY)[keyof typeof RECORD_ENTRY];

export const QUICK_EXEC_RETURN_KEY = 'job.quick-exec.return';
export const FILE_DIST_RETURN_KEY = 'job.file-dist.return';

const ENTRY_PATH: Record<Exclude<RecordEntry, 'cron-task'>, string> = {
  'quick-exec': '/job/execution/quick-exec?restore=1',
  'file-dist': '/job/execution/file-dist?restore=1',
  home: '/job/home',
  'script-library': '/job/template/script-library',
  'playbook-library': '/job/template/playbook-library',
};

const ENTRY_VALUES = new Set<string>(Object.values(RECORD_ENTRY));

export function isRecordEntry(value: string | null | undefined): value is RecordEntry {
  return !!value && ENTRY_VALUES.has(value);
}

/** 从模版库进来的执行，返回模版库；其余从快速执行页提交的，返回快速执行。 */
export function submitEntry(from: string | null | undefined): RecordEntry {
  if (from === RECORD_ENTRY.scriptLibrary || from === RECORD_ENTRY.playbookLibrary) {
    return from;
  }
  return RECORD_ENTRY.quickExec;
}

export function recordDetailHref(
  id: number | string,
  entry?: string | null,
  extra?: Record<string, string | null | undefined>,
): string {
  const params = new URLSearchParams();
  params.set('id', String(id));
  if (isRecordEntry(entry)) {
    params.set('from', entry);
  }
  Object.entries(extra || {}).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  return `/job/execution/job-record?${params.toString()}`;
}

export function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

export function isNamedDraft(value: unknown): value is Record<string, unknown> {
  return isPlainRecord(value) && typeof value.jobName === 'string';
}

export function readStoredDraft<T>(raw: string | null, accept: (value: unknown) => value is T): T | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return accept(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

/** 读出并清掉暂存。present 表示键里有过内容，避免坏数据后再去读另一份草稿。 */
export function takeStoredDraft<T>(
  key: string,
  accept: (value: unknown) => value is T,
): { present: boolean; draft: T | null } {
  if (typeof window === 'undefined') return { present: false, draft: null };
  const raw = window.sessionStorage.getItem(key);
  if (raw === null) return { present: false, draft: null };
  window.sessionStorage.removeItem(key);
  return { present: true, draft: readStoredDraft(raw, accept) };
}

/** 定时任务入口回到该任务的执行记录；其余入口回到对应页面。没有标记时回到作业记录列表。 */
export function recordBackHref(
  entry: string | null | undefined,
  listHref: string,
  scheduledTaskId?: string | null,
): string {
  if (entry === RECORD_ENTRY.cronTask && scheduledTaskId) {
    return `/job/execution/cron-task?records=${encodeURIComponent(scheduledTaskId)}`;
  }
  if (isRecordEntry(entry) && entry !== RECORD_ENTRY.cronTask) {
    return ENTRY_PATH[entry];
  }
  return listHref;
}

let pendingUploadFiles: File[] = [];

export function keepFileDistUploads(files: File[]) {
  pendingUploadFiles = files;
}

export function takeFileDistUploads(): File[] {
  const files = pendingUploadFiles;
  pendingUploadFiles = [];
  return files;
}
