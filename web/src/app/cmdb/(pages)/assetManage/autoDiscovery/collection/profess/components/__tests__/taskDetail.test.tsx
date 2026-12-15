import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { CollectTask } from '@/app/cmdb/types/autoDiscovery';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

import { TaskDetailDrawerTitle } from '../taskDetail';

function task(execTime: string | null): CollectTask {
  return {
    id: 1,
    name: 'vc采集上数',
    task_type: 'protocol',
    driver_type: 'protocol',
    model_id: 'vmware_vc',
    exec_status: 0,
    updated_at: '2026-12-10 15:55:01',
    message: {
      all: 0,
      add: 0,
      update: 38,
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
    },
    exec_time: execTime,
    input_method: 0,
    examine: false,
  };
}

function titleText(node: HTMLElement) {
  return node.textContent;
}

afterEach(() => {
  cleanup();
});

describe('任务详情标题后的同步时间', () => {
  it('跟在任务详情后面', () => {
    render(<TaskDetailDrawerTitle task={task('2026-12-10 15:55:01')} />);

    const title = screen.getByText('Collection.taskDetail.title');
    expect(titleText(title.parentElement as HTMLElement)).toBe(
      'Collection.taskDetail.titleCollection.taskDetail.lastSyncTime：2026-12-10 15:55:01',
    );
  });

  it('还没有同步过时显示占位符', () => {
    render(<TaskDetailDrawerTitle task={task(null)} />);

    expect(screen.getByText((_, node) => node?.textContent === 'Collection.taskDetail.lastSyncTime：--')).toBeTruthy();
  });
});
