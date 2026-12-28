import React from 'react';
import { Modal, message } from 'antd';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import MonitorCmdbBindModal from '../MonitorCmdbBindModal';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/utils/request', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/utils/request')>(),
  default: () => client,
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const instUuid = '44553344-abcd-4bac-9456-123456789abc';
const bindUrl = `/cmdb/api/instance/${instUuid}/bind_monitor/`;
const props = { open: true, onSuccess: vi.fn(), onCancel: vi.fn() };
const selectAndSubmit = async () => {
  fireEvent.click(await screen.findByText('Host A'));
  fireEvent.click(screen.getByText('common.confirm'));
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }));
  const style = window.getComputedStyle.bind(window);
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => style(element));
  vi.spyOn(message, 'success').mockImplementation(vi.fn());
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('从资产发起时已绑定关系必须在提交前确认，发送所选监控 ID', async () => {
  client.get.mockResolvedValueOnce([{ id: 78, name: 'Host A' }]);
  const confirm = vi.spyOn(Modal, 'confirm').mockImplementation(vi.fn());
  render(<MonitorCmdbBindModal {...props} source="cmdb" instUuid={instUuid} alreadyLinked />);
  await selectAndSubmit();
  expect(client.get).toHaveBeenCalledWith(
    `/cmdb/api/instance/${instUuid}/monitor_bind_candidates/`, { params: { q: '' } },
  );
  expect(client.post).not.toHaveBeenCalled();
  await act(async () => { await confirm.mock.calls[0][0].onOk?.(); });
  expect(client.post).toHaveBeenCalledWith(
    bindUrl, { monitor_id: '78', confirm: true }, { suppressErrorNotification: true },
  );
  expect(props.onSuccess).toHaveBeenCalledOnce();
});

it('从监控发起时排除旧数字 ID，仅在服务端要求并确认后才传 confirm', async () => {
  client.post.mockResolvedValueOnce({
    insts: [{ inst_uuid: 9, inst_name: 'Legacy' }, { inst_uuid: instUuid.toUpperCase(), inst_name: 'Host A' }],
  }).mockRejectedValueOnce(new HandledRequestError('确认', {
    status: 409, payload: { data: { status: 'confirm_required' } },
  })).mockResolvedValueOnce({});
  const confirm = vi.spyOn(Modal, 'confirm').mockImplementation(vi.fn());
  render(<MonitorCmdbBindModal {...props} source="monitor" modelId="host" monitorId="51" />);
  await selectAndSubmit();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(screen.queryByText('Legacy')).toBeNull();
  expect(client.post).toHaveBeenNthCalledWith(
    2, bindUrl, { monitor_id: '51' }, { suppressErrorNotification: true },
  );
  expect(props.onSuccess).not.toHaveBeenCalled();
  await act(async () => { await confirm.mock.calls[0][0].onOk?.(); });
  expect(client.post).toHaveBeenNthCalledWith(
    3, bindUrl, { monitor_id: '51', confirm: true }, { suppressErrorNotification: true },
  );
  expect(props.onSuccess).toHaveBeenCalledOnce();
});

it.each(['cmdb', 'monitor'] as const)('从 %s 发起绑定时只在提交或清空后查询', async (source) => {
  const fromAsset = source === 'cmdb';
  const request = fromAsset ? client.get : client.post;
  request.mockResolvedValue(fromAsset ? [] : { insts: [] });
  const context = fromAsset
    ? { source: 'cmdb' as const, instUuid, alreadyLinked: false }
    : { source: 'monitor' as const, modelId: 'host', monitorId: '51' };
  const { baseElement } = render(<MonitorCmdbBindModal {...props} {...context} />);
  const input = screen.getByLabelText('Model.systemLinkageBindSearch');
  await waitFor(() => expect(request).toHaveBeenCalledOnce());
  fireEvent.change(input, { target: { value: '  host  ' } });
  expect(request).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: 'common.search' }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  expect(request.mock.calls[1][1]).toMatchObject(fromAsset
    ? { params: { q: 'host' } }
    : { model_id: 'host', query_list: [{ field: 'inst_name', type: 'str*', value: 'host' }] });
  fireEvent.click(baseElement.querySelector('.ant-input-clear-icon')!);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
  expect(request.mock.calls[2][1]).toMatchObject(fromAsset ? { params: { q: '' } } : { query_list: [] });
});
