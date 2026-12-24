import { renderHook } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { useItsmApi, itsmRequestPath } from './useItsmApi';
const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn(), isLoading: false }));
vi.mock('@/utils/request', () => ({ default: () => client }));
beforeEach(() => { vi.clearAllMocks(); client.get.mockResolvedValue({ items: [], count: 0 }); });
it('查询和写入统一使用无重定向的 ITSM 代理路径，保留参数和请求体', async () => {
  const { result } = renderHook(() => useItsmApi());
  await result.current.getIntegration(7);
  await result.current.saveIntegration({ name: '甲' }, 7);
  await result.current.saveIntegration({ name: '乙' });
  await result.current.remove('/itsm/api/integrations/7/', { data: { reason: '测试' } });
  expect(client.get).toHaveBeenCalledWith('/itsm/api/integrations/7', undefined);
  expect(client.put).toHaveBeenCalledWith('/itsm/api/integrations/7', { name: '甲' }, undefined);
  expect(client.post).toHaveBeenCalledWith('/itsm/api/integrations', { name: '乙' }, undefined);
  expect(client.del).toHaveBeenCalledWith('/itsm/api/integrations/7', { data: { reason: '测试' } });
});
it('刷新重新读取数据，且回调不随组件重绘变化', async () => {
  const { result, rerender } = renderHook(() => useItsmApi());
  const getIntegration = result.current.getIntegration;
  await getIntegration(1); rerender(); await result.current.getIntegration(1);
  expect(result.current.getIntegration).toBe(getIntegration);
  expect(client.get).toHaveBeenCalledTimes(2);
});

it('查询值中的斜杠与外部 URL 保持原样', () => {
  expect(itsmRequestPath('/itsm/api/stages/?id=1')).toBe('/itsm/api/stages?id=1');
  expect(itsmRequestPath('/itsm/api/search?q=https://example.com/')).toBe('/itsm/api/search?q=https://example.com/');
  expect(itsmRequestPath('https://example.com/')).toBe('https://example.com/');
});

it.each([undefined, { ticket_id: 91 }, { ticket_id: 91, field: 'files', task_id: 12 }])('附件通过平台上传文件与授权上下文 %j', async context => {
  const { result } = renderHook(() => useItsmApi());
  const file = new File(['样例'], '节点附件.txt');
  const uploaded = { object_name: 'example.txt', ...(context ? { receipt: 'receipt' } : {}) };
  client.post.mockResolvedValueOnce(uploaded);
  expect(await result.current.uploadAttachment(file, context)).toEqual(uploaded);
  expect(client.post).toHaveBeenCalledExactlyOnceWith('/itsm/api/attachments/presign', expect.any(FormData), {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  const body = client.post.mock.calls[0][1] as FormData;
  expect(body.get('file')).toBe(file);
  expect(JSON.parse(String(body.get('context')))).toEqual(context ?? {});
});

it('工单附件下载通过鉴权代理读取文件内容', async () => {
  const { result } = renderHook(() => useItsmApi());
  const file = new Blob(['样例']);
  client.get.mockResolvedValueOnce(file);
  expect(await result.current.downloadAttachment(91, 7)).toBe(file);
  expect(client.get).toHaveBeenCalledExactlyOnceWith('/itsm/api/tickets/91/attachments/7', { params: { download: 1 }, responseType: 'blob' });
});
