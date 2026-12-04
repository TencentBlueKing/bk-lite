import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import DistributeFileButton from '../DistributeFileButton';
import StagedDistributeFiles from '../StagedDistributeFiles';
import { JobExecutionDetails } from '@bk-lite/chat-content/ui';

describe('job distribute entry', () => {
  it('stays hidden until the job tool is enabled', () => {
    const hidden = render(<DistributeFileButton enabled={false} label="分发文件" onFile={() => undefined} />);
    expect(hidden.queryByRole('button', { name: '分发文件' })).toBeNull();
    hidden.unmount();

    render(<DistributeFileButton enabled label="分发文件" onFile={() => undefined} />);
    expect(screen.getByRole('button', { name: '分发文件' })).toBeTruthy();
  });

  it('lists staged file names and stays empty without files', () => {
    const empty = render(<StagedDistributeFiles files={[]} label="待分发文件" />);
    expect(empty.queryByTestId('staged-distribute-files')).toBeNull();
    empty.unmount();

    render(<StagedDistributeFiles files={[{ id: 17, name: '1111.txt' }, { id: 18, name: 'readme.md' }]} label="待分发文件" />);
    expect(screen.getByText('待分发文件')).toBeTruthy();
    expect(screen.getByText('1111.txt')).toBeTruthy();
    expect(screen.getByText('readme.md')).toBeTruthy();
  });

});

describe('job execution details', () => {
  it('opens one disclosure for multiple jobs and renders output as text', () => {
    const { container } = render(<JobExecutionDetails outputs={[
      { task_id: 6, status: '成功', job_name: '预检', targets: [] },
      { task_id: 7, status: '部分失败', targets: [{ name: 'web-1', ip: '10.0.0.8', stdout: '<img src=x onerror=alert(1)>', stderr: 'deadline exceeded', exit_code: 124, timed_out: true }] },
    ]} />);
    const summary = screen.getByText('执行过程 · 2 个作业');
    expect(summary.closest('details')?.open).toBe(false);
    fireEvent.click(summary);
    expect(summary.closest('details')?.open).toBe(true);
    expect(screen.getByText('作业 #6 · 成功 · 预检')).toBeTruthy();
    expect(screen.getByText('web-1 10.0.0.8 · 退出码 124 · 执行超时')).toBeTruthy();
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('pre')?.textContent).toContain('<img src=x onerror=alert(1)>');
    expect(container.querySelector('pre')?.textContent).toContain('deadline exceeded');
    expect(screen.getByRole('link', { name: '查看作业 #7 记录' }).getAttribute('href')).toBe('/job/execution/job-record?id=7');
    fireEvent.click(summary);
    expect(summary.closest('details')?.open).toBe(false);
  });

  it('keeps the record link available for a running file job with no output', () => {
    const { container } = render(<JobExecutionDetails outputs={[
      { task_id: 10, status: '仍在执行', kind: 'file', waited_seconds: 300, result_url: 'javascript:alert(1)', targets: [] },
    ]} />);
    fireEvent.click(screen.getByText('执行过程 · 1 个作业'));
    expect(screen.getByText('作业 #10 · 仍在执行')).toBeTruthy();
    expect(screen.getByText('已用时 300 秒')).toBeTruthy();
    expect(screen.getByRole('link', { name: '查看作业 #10 记录' }).getAttribute('href')).toBe('/job/execution/job-record?id=10');
    expect(container.querySelector('pre')).toBeNull();
  });
});
