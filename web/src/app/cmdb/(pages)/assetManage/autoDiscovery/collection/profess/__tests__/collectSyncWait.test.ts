import { describe, expect, it } from 'vitest';
import { EXEC_STATUS } from '@/app/cmdb/constants/professCollection';
import type { CollectTaskMessage, TaskDetailData } from '@/app/cmdb/types/autoDiscovery';
import {
  applySyncedTaskDetail,
  isCollectSyncRunning,
  waitForCollectSync,
  type CollectSyncStatus,
} from '../collectSyncWait';

const sleepNow = async () => {};

function status(execStatus: number, execTime: string | null): CollectSyncStatus {
  return { exec_status: execStatus, exec_time: execTime };
}

describe('isCollectSyncRunning', () => {
  it('采集中和写入中都算还没结束', () => {
    expect(isCollectSyncRunning(EXEC_STATUS.COLLECTING)).toBe(true);
    expect(isCollectSyncRunning(EXEC_STATUS.WRITING)).toBe(true);
    expect(isCollectSyncRunning(EXEC_STATUS.SUCCESS)).toBe(false);
    expect(isCollectSyncRunning(EXEC_STATUS.ERROR)).toBe(false);
    expect(isCollectSyncRunning(EXEC_STATUS.TIMEOUT)).toBe(false);
  });
});

describe('waitForCollectSync', () => {
  it('一直等到离开采集中和写入中，再带回终态', async () => {
    const polls = [
      status(EXEC_STATUS.COLLECTING, '2026-12-21 15:07:08'),
      status(EXEC_STATUS.WRITING, '2026-12-21 15:07:08'),
      status(EXEC_STATUS.SUCCESS, '2026-12-21 15:07:08'),
    ];
    const settled = await waitForCollectSync({
      baselineExecTime: '2026-12-21 15:07:07',
      loadStatus: async () => polls.shift() as CollectSyncStatus,
      sleep: sleepNow,
    });

    expect(settled).toEqual(status(EXEC_STATUS.SUCCESS, '2026-12-21 15:07:08'));
    expect(polls).toEqual([]);
  });

  it('接口刚返回时还是上一次的成功结果，继续等这次同步', async () => {
    const polls = [
      status(EXEC_STATUS.SUCCESS, '2026-12-21 15:07:07'),
      status(EXEC_STATUS.COLLECTING, '2026-12-21 15:07:20'),
      status(EXEC_STATUS.ERROR, '2026-12-21 15:07:20'),
    ];
    const settled = await waitForCollectSync({
      baselineExecTime: '2026-12-21 15:07:07',
      loadStatus: async () => polls.shift() as CollectSyncStatus,
      sleep: sleepNow,
    });

    expect(settled?.exec_status).toBe(EXEC_STATUS.ERROR);
    expect(settled?.exec_time).toBe('2026-12-21 15:07:20');
  });

  it('同步在请求返回前已经结束时，用新的同步时间收口', async () => {
    const settled = await waitForCollectSync({
      baselineExecTime: null,
      loadStatus: async () => status(EXEC_STATUS.SUCCESS, '2026-12-21 15:08:00'),
      sleep: sleepNow,
    });

    expect(settled).toEqual(status(EXEC_STATUS.SUCCESS, '2026-12-21 15:08:00'));
  });

  it('关掉详情后不再继续等', async () => {
    let open = true;
    const settled = await waitForCollectSync({
      baselineExecTime: null,
      shouldContinue: () => open,
      loadStatus: async () => {
        open = false;
        return status(EXEC_STATUS.COLLECTING, '2026-12-21 15:08:00');
      },
      sleep: async () => {
        throw new Error('closed');
      },
    });

    expect(settled).toBeNull();
  });

  it('查询失败后继续轮询，直到拿到终态', async () => {
    let calls = 0;
    const settled = await waitForCollectSync({
      baselineExecTime: 'old',
      loadStatus: async () => {
        calls += 1;
        if (calls === 1) {
          throw new Error('network');
        }
        return status(EXEC_STATUS.PARTIAL_SUCCESS, 'new');
      },
      sleep: sleepNow,
    });

    expect(settled?.exec_status).toBe(EXEC_STATUS.PARTIAL_SUCCESS);
    expect(calls).toBe(2);
  });
});

describe('applySyncedTaskDetail', () => {
  const current: CollectTaskMessage = {
    all: 1,
    add: 1,
    update: 0,
    delete: 0,
    association: 0,
    add_error: 1,
    add_success: 0,
    delete_error: 0,
    delete_success: 0,
    update_error: 0,
    update_success: 0,
    association_error: 0,
    association_success: 0,
    last_time: 'keep',
  };

  it('用新的明细行数和失败数替换摘要，并保留原来的其它字段', () => {
    const detail: TaskDetailData = {
      all: 4,
      add: { count: 2, data: [{ _status: 'success' }, { _status: 'failed' }] },
      update: { count: 1, data: [{ _status: 'success' }] },
      delete: { count: 1, data: [{ _status: 'failed' }] },
      relation: { count: 0, data: [] },
    };

    expect(applySyncedTaskDetail(current, detail)).toMatchObject({
      all: 4,
      add: 2,
      add_error: 1,
      update: 1,
      update_error: 0,
      delete: 1,
      delete_error: 1,
      association: 0,
      last_time: 'keep',
    });
  });

  it('结果里没有发现总数时沿用原来的总数', () => {
    const detail: TaskDetailData = {
      add: { count: 0, data: [] },
      update: { count: 0, data: [] },
      delete: { count: 0, data: [] },
      relation: { count: 0, data: [] },
    };

    expect(applySyncedTaskDetail(current, detail).all).toBe(1);
  });
});
