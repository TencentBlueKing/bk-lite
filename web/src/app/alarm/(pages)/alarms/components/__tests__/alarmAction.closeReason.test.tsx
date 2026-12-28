import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Modal } from 'antd';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  alertActionOperate: vi.fn(),
  incidentActionOperate: vi.fn(),
  getActionRuleList: vi.fn(),
  previewSourceClose: vi.fn(),
}));

vi.mock('next-auth/react', () => ({
  useSession: () => ({ data: { user: { username: 'op1' } } }),
}));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) =>
      ({
        'alarms.close': '关闭',
        'alarms.alert': '告警',
        'alarms.incident': '事故',
        'alarms.reassign': '转派',
        'alarms.closeReasonLabel': '关闭原因',
        'alarms.closeReasonPlaceholder': '请输入关闭原因',
        'alarms.sourceCloseTogether': '同时关闭源端',
        'alarms.sourceCloseAlertOnly': '仅关闭告警中心',
        'alarms.sourceClosePromptMonitor': '该告警来自监控中心。关闭时可同时结束监控侧对应告警。',
        'alarms.sourceClosePromptLog': '该告警来自日志中心。关闭时可同时结束日志侧对应告警。',
        'alarms.sourceClosePromptBoth': '该告警同时关联监控中心和日志中心。关闭时可同时结束源端对应告警。',
        'alarms.sourceCloseTooltip': '同时关闭源端会联动监控/日志；仅关闭告警中心只关告警中心。',
        'common.confirm': '确认',
        'common.cancel': '取消',
        'alarmCommon.success': '成功',
        'alarmCommon.partialFailure': '部分失败',
      })[key] || fallback || key,
  }),
}));
vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ isSuperUser: false, loading: false }),
}));
vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: () => true }),
}));
vi.mock('@/app/alarm/api/alarms', () => ({
  useAlarmApi: () => ({
    alertActionOperate: api.alertActionOperate,
    previewSourceClose: api.previewSourceClose,
  }),
}));
vi.mock('@/app/alarm/api/incidents', () => ({
  useIncidentsApi: () => ({ incidentActionOperate: api.incidentActionOperate }),
}));
vi.mock('@/app/alarm/api/settings', () => ({
  useSettingApi: () => ({
    getActionRuleList: api.getActionRuleList,
    manualTriggerAction: vi.fn(),
  }),
}));
vi.mock('@/app/alarm/context/common', () => ({
  useCommon: () => ({ userList: [] }),
}));

import AlarmAction from '../alarmAction';

const processingAlert = {
  alert_id: 'A1',
  status: 'processing',
  operator: ['op1'],
  team: [1],
};

beforeEach(() => {
  api.previewSourceClose.mockResolvedValue({});
});

afterEach(() => {
  cleanup();
  api.alertActionOperate.mockReset();
  api.incidentActionOperate.mockReset();
  api.getActionRuleList.mockReset();
  api.previewSourceClose.mockReset();
});

beforeAll(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
});

const closeDialog = () =>
  screen.getByPlaceholderText('请输入关闭原因').closest('.ant-modal-content') as HTMLElement;

const confirmButton = () => within(closeDialog()).getByRole('button', { name: /确\s*认/ });

const waitForPreviewReady = async () => {
  await waitFor(() => {
    expect(api.previewSourceClose).toHaveBeenCalledWith(['A1']);
    expect((confirmButton() as HTMLButtonElement).disabled).toBe(false);
  });
};

const openCloseDialog = async () => {
  render(<AlarmAction rowData={[processingAlert]} onAction={vi.fn()} />);
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  });
  await screen.findByText('关闭原因');
  await waitForPreviewReady();
  return screen.getByPlaceholderText('请输入关闭原因');
};

it('手动关闭可以不填原因，请求里不带 reason', async () => {
  api.alertActionOperate.mockResolvedValue({ A1: { result: true } });
  api.getActionRuleList.mockResolvedValue({ items: [] });
  const input = await openCloseDialog();
  expect(input).toBeTruthy();
  fireEvent.click(confirmButton());

  await waitFor(() => {
    expect(api.alertActionOperate).toHaveBeenCalledWith('close', {
      alert_id: ['A1'],
      assignee: [],
    });
  });
});

it('填写的关闭原因会随关闭请求提交，只含空白时不提交', async () => {
  api.alertActionOperate.mockResolvedValue({ A1: { result: true } });
  api.getActionRuleList.mockResolvedValue({ items: [] });
  const onAction = vi.fn();
  render(<AlarmAction rowData={[processingAlert]} onAction={onAction} />);
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  const input = await screen.findByPlaceholderText('请输入关闭原因');
  await waitForPreviewReady();

  fireEvent.change(input, { target: { value: '   ' } });
  fireEvent.click(confirmButton());
  await waitFor(() => expect(api.alertActionOperate).toHaveBeenCalledTimes(1));
  expect(api.alertActionOperate).toHaveBeenLastCalledWith('close', {
    alert_id: ['A1'],
    assignee: [],
  });

  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  const again = await screen.findByPlaceholderText('请输入关闭原因');
  await waitForPreviewReady();
  fireEvent.change(again, { target: { value: '  磁盘已清理  ' } });
  fireEvent.click(confirmButton());

  await waitFor(() => {
    expect(api.alertActionOperate).toHaveBeenLastCalledWith('close', {
      alert_id: ['A1'],
      assignee: [],
      reason: '磁盘已清理',
    });
  });
  await waitFor(() => expect(onAction).toHaveBeenCalled());
});

it('取消关闭不调用关闭接口', async () => {
  const input = await openCloseDialog();
  fireEvent.change(input, { target: { value: '先不关' } });
  fireEvent.click(within(closeDialog()).getByRole('button', { name: /取\s*消/ }));
  expect(api.alertActionOperate).not.toHaveBeenCalled();
});

it('涉及监控中心时展示三选一并允许只关告警中心', async () => {
  api.alertActionOperate.mockResolvedValue({ A1: { result: true } });
  api.getActionRuleList.mockResolvedValue({ items: [] });
  api.previewSourceClose.mockResolvedValue({
    monitor_involved: true,
    log_involved: false,
  });
  render(<AlarmAction rowData={[processingAlert]} onAction={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  await screen.findByText('该告警来自监控中心。关闭时可同时结束监控侧对应告警。');
  fireEvent.click(screen.getByRole('button', { name: '仅关闭告警中心' }));
  await waitFor(() => {
    expect(api.alertActionOperate).toHaveBeenCalledWith('close', {
      alert_id: ['A1'],
      assignee: [],
      close_source: false,
    });
  });
});

it('同时关闭源端不传 close_source，默认回写源侧', async () => {
  api.alertActionOperate.mockResolvedValue({ A1: { result: true } });
  api.getActionRuleList.mockResolvedValue({ items: [] });
  api.previewSourceClose.mockResolvedValue({
    monitor_involved: true,
    log_involved: true,
  });
  render(<AlarmAction rowData={[processingAlert]} onAction={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  await screen.findByText('该告警同时关联监控中心和日志中心。关闭时可同时结束源端对应告警。');
  fireEvent.click(screen.getByRole('button', { name: '同时关闭源端' }));
  await waitFor(() => {
    expect(api.alertActionOperate).toHaveBeenCalledWith('close', {
      alert_id: ['A1'],
      assignee: [],
    });
  });
});

it('预览返回前确认不可用且不会关闭', async () => {
  let resolvePreview: (value: Record<string, boolean>) => void = () => undefined;
  api.previewSourceClose.mockReturnValue(
    new Promise((resolve) => {
      resolvePreview = resolve;
    })
  );
  render(<AlarmAction rowData={[processingAlert]} onAction={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  await screen.findByText('关闭原因');
  expect(api.previewSourceClose).toHaveBeenCalledWith(['A1']);
  expect((confirmButton() as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(confirmButton());
  expect(api.alertActionOperate).not.toHaveBeenCalled();
  resolvePreview({});
  await waitFor(() => {
    expect((confirmButton() as HTMLButtonElement).disabled).toBe(false);
  });
});

it('预览失败时不出现三选一，确定仍关闭且默认回写', async () => {
  api.alertActionOperate.mockResolvedValue({ A1: { result: true } });
  api.getActionRuleList.mockResolvedValue({ items: [] });
  api.previewSourceClose.mockRejectedValue(new Error('preview failed'));
  await openCloseDialog();
  expect(screen.queryByText('该告警来自监控中心。关闭时可同时结束监控侧对应告警。')).toBeNull();
  expect(screen.queryByRole('button', { name: '仅关闭告警中心' })).toBeNull();
  fireEvent.click(confirmButton());
  await waitFor(() => {
    expect(api.alertActionOperate).toHaveBeenCalledWith('close', {
      alert_id: ['A1'],
      assignee: [],
    });
  });
});

it('列表已带 lite-monitor 时不等预览就展示三选一', async () => {
  api.previewSourceClose.mockReturnValue(new Promise(() => undefined));
  render(
    <AlarmAction
      rowData={[{ ...processingAlert, push_source_ids: ['lite-monitor'] }]}
      onAction={vi.fn()}
    />
  );
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  await screen.findByText('该告警来自监控中心。关闭时可同时结束监控侧对应告警。');
  expect(screen.getByRole('button', { name: '同时关闭源端' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '仅关闭告警中心' })).toBeTruthy();
  expect(api.previewSourceClose).not.toHaveBeenCalled();
});

it('涉及日志中心时展示提示和 tooltip', async () => {
  api.previewSourceClose.mockResolvedValue({
    monitor_involved: false,
    log_involved: true,
  });
  render(<AlarmAction rowData={[processingAlert]} onAction={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  await screen.findByText('该告警来自日志中心。关闭时可同时结束日志侧对应告警。');
  expect(
    screen.getByLabelText('同时关闭源端会联动监控/日志；仅关闭告警中心只关告警中心。')
  ).toBeTruthy();
  expect(screen.getByRole('button', { name: '同时关闭源端' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '仅关闭告警中心' })).toBeTruthy();
});

it('事故关闭仍走确认框，不打开关闭原因，也不请求预览', () => {
  const confirm = vi.spyOn(Modal, 'confirm').mockReturnValue({
    destroy: vi.fn(),
    update: vi.fn(),
  } as ReturnType<typeof Modal.confirm>);
  render(
    <AlarmAction
      from="incident"
      rowData={[{ incident_id: 'I1', status: 'processing', operator: ['op1'] }]}
      onAction={vi.fn()}
    />
  );
  fireEvent.click(screen.getByRole('button', { name: '关闭' }));
  expect(confirm).toHaveBeenCalled();
  expect(api.previewSourceClose).not.toHaveBeenCalled();
  const reasonInput = screen.getByPlaceholderText('请输入关闭原因');
  expect((reasonInput.closest('.ant-modal-wrap') as HTMLElement).style.display).toBe('none');
  confirm.mockRestore();
});
