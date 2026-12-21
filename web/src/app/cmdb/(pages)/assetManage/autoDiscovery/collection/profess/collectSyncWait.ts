import { EXEC_STATUS } from '@/app/cmdb/constants/professCollection';
import type { CollectTaskMessage, TaskDetailData } from '@/app/cmdb/types/autoDiscovery';

export const COLLECT_SYNC_POLL_INTERVAL_MS = 2000;
const UNCHANGED_TERMINAL_POLLS = 3;

export interface CollectSyncStatus {
  exec_status: number;
  exec_time: string | null;
}

interface DetailRow {
  _status?: string;
}

const EMPTY_MESSAGE: CollectTaskMessage = {
  all: 0,
  add: 0,
  update: 0,
  delete: 0,
  association: 0,
  add_error: 0,
  add_success: 0,
  delete_error: 0,
  delete_success: 0,
  update_error: 0,
  update_success: 0,
  association_error: 0,
  association_success: 0,
};

export function isCollectSyncRunning(status: number | null | undefined): boolean {
  return status === EXEC_STATUS.COLLECTING || status === EXEC_STATUS.WRITING;
}

function countNotSuccess(rows: DetailRow[] | undefined): number {
  return (rows || []).filter((row) => row?._status !== 'success').length;
}

export function applySyncedTaskDetail(
  current: CollectTaskMessage | undefined,
  detail: TaskDetailData,
): CollectTaskMessage {
  return {
    ...(current || EMPTY_MESSAGE),
    ...(typeof detail.all === 'number' ? { all: detail.all } : {}),
    add: detail.add?.count ?? 0,
    add_error: countNotSuccess(detail.add?.data),
    update: detail.update?.count ?? 0,
    update_error: countNotSuccess(detail.update?.data),
    delete: detail.delete?.count ?? 0,
    delete_error: countNotSuccess(detail.delete?.data),
    association: detail.relation?.count ?? 0,
    association_error: countNotSuccess(detail.relation?.data),
  };
}

export async function waitForCollectSync(options: {
  baselineExecTime: string | null;
  loadStatus: () => Promise<CollectSyncStatus>;
  shouldContinue?: () => boolean;
  intervalMs?: number;
  sleep?: (ms: number) => Promise<void>;
}): Promise<CollectSyncStatus | null> {
  const intervalMs = options.intervalMs ?? COLLECT_SYNC_POLL_INTERVAL_MS;
  const sleep = options.sleep ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));
  const shouldContinue = options.shouldContinue ?? (() => true);
  const baselineExecTime = options.baselineExecTime || null;
  let sawRunning = false;
  let unchangedTerminalPolls = 0;

  while (shouldContinue()) {
    let status: CollectSyncStatus;
    try {
      status = await options.loadStatus();
    } catch {
      if (!shouldContinue()) {
        return null;
      }
      await sleep(intervalMs);
      continue;
    }
    if (!shouldContinue()) {
      return null;
    }
    if (isCollectSyncRunning(status.exec_status)) {
      sawRunning = true;
      unchangedTerminalPolls = 0;
      await sleep(intervalMs);
      continue;
    }
    const execTime = status.exec_time || null;
    if (sawRunning || execTime !== baselineExecTime) {
      return status;
    }
    unchangedTerminalPolls += 1;
    if (unchangedTerminalPolls >= UNCHANGED_TERMINAL_POLLS) {
      return status;
    }
    await sleep(intervalMs);
  }
  return null;
}
