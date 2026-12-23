import React from 'react';
import { App } from 'antd';
import { cleanup, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import TicketDetailPage from './ticket-detail-page';
import { renderItsm as render } from '../test-utils';

const api = vi.hoisted(() => ({ ready: true, getTicket: vi.fn(), recoverStart: vi.fn(), recoverOperation: vi.fn(), operateTicket: vi.fn() }));
const draftState = vi.hoisted(() => ({
  ticket: null as null | Record<string, unknown>,
  fieldPerm: {} as Record<string, string>,
  error: '',
  busy: false,
  load: vi.fn(),
  save: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useParams: () => ({ id: '9' }), useRouter: () => ({}) }));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('./use-service-draft', () => ({ useServiceDraft: () => draftState }));
vi.mock('../settings/runtime-settings', () => ({ useItsmRuntimeSettings: () => ({ settings: {} }) }));
vi.mock('./ticket-social', () => ({ TicketHeaderSocial: () => null, TicketRelations: () => null }));
vi.mock('./ticket-collaboration', () => ({ TicketCollaboration: () => null, formatTicketTime: () => '' }));
vi.mock('./ticket-flow-board', () => ({ TicketFlowBoard: () => <div data-testid="flow-board" /> }));
vi.mock('./ticket-history', () => ({ TicketHistory: () => null }));
vi.mock('./ticket-trigger-records', () => ({ TicketTriggerRecords: () => null }));
vi.mock('./ticket-survey', () => ({ TicketSurveyPanel: () => null }));
vi.mock('./ticket-sla', () => ({ TicketSla: () => null }));
vi.mock('@/app/opspilot/components/ai-editor', () => ({ default: () => null }));
vi.mock('@/components/group-tree-select', () => ({ default: () => null }));
vi.mock('./user-selector', () => ({ UserSelector: () => null }));
vi.mock('./subprocess-field', () => ({ SubProcessField: () => null }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener() {}, removeListener() {} }) });
afterEach(() => { cleanup(); draftState.ticket = null; draftState.fieldPerm = {}; vi.resetAllMocks(); });
const detail = (id: number) => ({
  id: 9, status: 'processing', title: '并行审批', nodes: [], creator: 'tester', selected_task_id: id,
  fields: [{ key: 'node' + id, type: 'input', label: '节点字段' + id, required: true }], form_data: { ['node' + id]: '原值' },
  tasks: [1, 2].map(key => ({ id: key, node_id: 'node' + key, node_name: '处理' + key, can_operate: true, allowed_actions: ['save'] })),
});
it('新建申请未填标题时页头不拿服务名充当标题', async () => {
  draftState.ticket = {
    id: 0, sn: '', status: 'new', title: '邮箱申请', creator: 'admin', workflow_name: '问题管理',
    form_data: {}, fields: [{ key: 'title', type: 'input', label: '标题', required: true }],
    tasks: [], nodes: [], logs: [],
  };
  draftState.fieldPerm = { title: 'edit' };
  render(<App><TicketDetailPage serviceId={18} /></App>);
  const heading = await screen.findByRole('button', { name: '修改工单标题' });
  expect(heading.textContent).toContain('未填写标题');
  expect(heading.textContent).not.toContain('邮箱申请');
  fireEvent.change(screen.getByRole('textbox', { name: '标题' }), { target: { value: '驳回抽检' } });
  await waitFor(() => expect(heading.textContent).toContain('驳回抽检'));
});

it('办结后不再展示空的当前节点和处理人', async () => {
  api.getTicket.mockResolvedValue({ ...detail(1), status: 'finished', tasks: [], nodes: [{ id: 'end', name: '结束', type: 'end', state: 'done' }] });
  render(<App><TicketDetailPage /></App>);
  await screen.findByText('已完成');
  expect(screen.queryByText(/当前节点/)).toBeNull();
  expect(screen.queryByText(/当前处理人/)).toBeNull();
});

it('展开流程图时占满一行，拖拽只改当次高度', async () => {
  api.getTicket.mockResolvedValue({ ...detail(1), nodes: [{ id: 'a', name: '处理', type: 'manual', state: 'current' }] });
  render(<App><TicketDetailPage /></App>);
  fireEvent.click(await screen.findByRole('button', { name: '流程图' }));
  const board = screen.getByTestId('flow-board');
  const form = screen.getByRole('region', { name: '表单' });
  const aside = screen.getByRole('complementary', { name: '工单协作' });
  const separator = screen.getByRole('separator', { name: '调整流程图高度' });
  expect(form.parentElement).toBe(aside.parentElement);
  expect(form.parentElement?.contains(board)).toBe(false);
  expect(board.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(form.parentElement?.className).toContain('gap-3');
  expect(form.className).toContain('rounded-md');
  expect(aside.className).toContain('rounded-md');
  expect(aside.className).not.toContain('border-l');
  expect(separator.getAttribute('aria-valuenow')).toBe('320');
  fireEvent.mouseDown(separator, { clientY: 400 });
  fireEvent.mouseMove(document, { clientY: 460 });
  fireEvent.mouseUp(document);
  expect(separator.getAttribute('aria-valuenow')).toBe('380');
  expect(window.localStorage.getItem('itsm-ticket-flow-height')).toBeNull();
});

it('读取无权工单后可返回或重试，切换并行任务后仅提交对应表单', async () => {
  api.getTicket.mockRejectedValueOnce(Object.assign(new Error('无权访问'), { status: 403 })).mockImplementation(async (_id, taskId) => detail(taskId || 1));
  api.operateTicket.mockResolvedValue({});
  render(<App><TicketDetailPage /></App>);
  await screen.findByText('工单不存在或当前账号没有访问权限');
  expect(screen.getByRole('link', { name: '返回工单列表' }).getAttribute('href')).toBe('/itsp/tickets');
  fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
  await screen.findByLabelText('节点字段1');
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '处理任务' }));
  fireEvent.click(screen.getByText('处理2'));
  const field = await screen.findByLabelText('节点字段2');
  expect(screen.queryByLabelText('节点字段1')).toBeNull();
  fireEvent.change(field, { target: { value: '实际处理' } });
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(api.operateTicket).toHaveBeenCalledWith(9, expect.objectContaining({ task_id: 2, form_data: { node2: '实际处理' } })));
});

it('未决审批阻止继续操作，核对后刷新节点与权限', async () => {
  api.getTicket.mockResolvedValueOnce({ ...detail(1), manual_recovery: { action: 'approve', status: 'sending', can_check: true } }).mockResolvedValue(detail(1));
  api.recoverOperation.mockResolvedValue({});
  render(<App><TicketDetailPage /></App>);
  fireEvent.click(await screen.findByRole('button', { name: '核对引擎结果' }));
  await waitFor(() => expect(api.recoverOperation).toHaveBeenCalledWith(9));
  await waitFor(() => expect(screen.queryByRole('button', { name: '核对引擎结果' })).toBeNull());
  expect(api.operateTicket).not.toHaveBeenCalled();
});

it('启动结果不明时，只有明确核实未启动并记录依据才允许重发', async () => {
  api.getTicket.mockResolvedValueOnce({ ...detail(1), start_recovery: { id: 7, kind: 'reopen', state: 'sending', business_key: 'REQ-X:reopen:1', sent_at: 'test-time', can_confirm: true } }).mockResolvedValue(detail(1));
  api.recoverStart.mockResolvedValue({});
  render(<App><TicketDetailPage /></App>);
  fireEvent.click(await screen.findByRole('button', { name: '确认未启动并重发' }));
  const submit = await screen.findByRole('button', { name: '重新发送启动请求' });
  expect(submit.hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('核对依据'), { target: { value: '已核对出站请求和引擎历史' } });
  fireEvent.click(submit);
  await waitFor(() => expect(api.recoverStart).toHaveBeenCalledWith(9, { id: 7, action: 'confirmed_not_started', sent_at: 'test-time', reason: '已核对出站请求和引擎历史' }));
});

it('人工确认操作未受理时提交原回执与核对依据', async () => {
  api.getTicket.mockResolvedValueOnce({ ...detail(1), manual_recovery: { action: 'approve', status: 'sending', can_check: true, can_abandon: true, token: 'op-9', sent_at: 'test-time' } }).mockResolvedValue(detail(1));
  render(<App><TicketDetailPage /></App>);
  fireEvent.click(await screen.findByRole('button', { name: '确认操作未受理' }));
  const submit = await screen.findByRole('button', { name: '解除待核对状态' });
  expect(submit.hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('核对依据'), { target: { value: '已核实出站调用结束，原待办仍在' } });
  fireEvent.click(submit);
  await waitFor(() => expect(api.recoverOperation).toHaveBeenCalledWith(9, { decision: 'abandon', token: 'op-9', sent_at: 'test-time', verified: true, reason: '已核实出站调用结束，原待办仍在' }));
  expect(api.operateTicket).not.toHaveBeenCalled();
});
