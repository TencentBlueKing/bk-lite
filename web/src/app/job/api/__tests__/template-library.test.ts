import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import useJobApi from '../index';
import { getJobTemplate, listJobTemplates, uploadJobFile } from '@/app/module-link/jobTemplates';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn() }));
vi.mock('@/utils/request', () => ({ default: () => client }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it.each(['script', 'playbook'] as const)('%s 读取与编排表单同源，版本恢复和删除仅在作业库', async kind => {
  const { result, rerender } = renderHook(useJobApi);
  const api = result.current;
  const script = kind === 'script';
  const list = script ? api.getScriptList : api.getPlaybookList;
  const detail = script ? api.getScriptDetail : api.getPlaybookDetail;
  const restore = script ? api.restoreScriptRevision : api.restorePlaybookRevision;
  const remove = script ? api.deleteScript : api.deletePlaybook;
  const base = `/job_mgmt/api/${kind}/`;
  rerender();
  expect(script ? result.current.getScriptList : result.current.getPlaybookList).toBe(list);

  const params = { page: 1, page_size: 100 };
  const config = { signal: new AbortController().signal };
  await list(params, config);
  await listJobTemplates(client.get, kind, params, config);
  await detail(42, config);
  await getJobTemplate(client.get, kind, 42, config);
  expect(client.get.mock.calls).toEqual([
    [base, { params, ...config }], [base, { params, ...config }],
    [base + '42/', config], [base + '42/', config],
  ]);

  await restore(42, 3);
  expect(client.post).toHaveBeenCalledWith(base + '42/revisions/3/restore/');
  await remove(42);
  expect(client.del).toHaveBeenCalledWith(base + '42/');
});

it('文件暂存按原协议上传，失败保留原错误且不执行分发', async () => {
  const { result } = renderHook(useJobApi);
  const file = new File(['abc'], '部署说明.txt');
  const error = new Error('unavailable');
  client.post.mockRejectedValue(error);
  await expect(result.current.uploadDistributionFile(file)).rejects.toBe(error);
  await expect(uploadJobFile(client.post, file)).rejects.toBe(error);
  expect(client.post).toHaveBeenCalledTimes(2);
  for (const [url, data, config] of client.post.mock.calls) {
    expect(url).toBe('/job_mgmt/api/distribution_file/upload/');
    expect(data.get('file')).toBe(file);
    expect(config).toEqual({ headers: { 'Content-Type': 'multipart/form-data' } });
  }
});
