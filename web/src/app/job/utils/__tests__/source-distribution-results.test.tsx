import React from 'react';
import { render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { SourcePullResults, SourceWriteDetails } from '../../components/source-pull-results';
import type { JobRecordDetail } from '../../types';
import zh from '../../locales/zh.json';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => zh.job[key.split('.')[1] as keyof typeof zh.job] }) }));

it('shows actual writes, failures first and self-copy skips separately', () => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
  const detail = {
    files: [
      { source_kind: 'target', source_target_id: 1, source_target_name: 'ok', file_key: 'key', size: 10 },
      { source_kind: 'target', source_target_id: 'node-2', source_target_name: 'bad', pull_error: '读取被拒绝' },
    ],
    execution_results: [{ target_key: '3', status: 'success', file_results: [
      { file_name: 'report.csv', success: true, source_dir: '10.0.0.1' }, { file_name: 's2', success: true, skipped: true },
    ] }],
  } as JobRecordDetail;
  const ui = render(<><SourcePullResults detail={detail} /><SourceWriteDetails detail={detail} targetKey="3" /></>);
  expect(screen.getByText('源拉取：成功 1 / 失败 1')).toBeTruthy();
  expect(screen.getByText('目标写入：成功 1 / 失败 0')).toBeTruthy();
  expect(screen.getByText('跳过 1')).toBeTruthy();
  expect(within(screen.getAllByRole('row').find(row => row.textContent?.includes('bad'))!).getByText('拉取失败')).toBeTruthy();
  expect(screen.getByText('已写入 10.0.0.1/ 共 1 个文件')).toBeTruthy();
  expect(screen.getByText('已跳过')).toBeTruthy();
  ui.rerender(<SourcePullResults detail={{ ...detail, files: detail.files!.slice(1) }} />);
  expect(screen.queryByRole('table')).toBeNull();
  expect(screen.getByRole('alert').textContent).toContain('读取被拒绝');
});
