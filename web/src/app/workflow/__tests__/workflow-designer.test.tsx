import './test-mocks';

import { App } from 'antd';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';

import { WorkflowOrchestrationConsole } from '../components/workflow-console';

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  push: vi.fn(),
  replace: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/workflow/workflows/1',
  useRouter: () => ({ push: mocks.push, replace: mocks.replace }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('@/utils/request', () => ({
  HandledRequestError: class extends Error {},
  default: () => ({ get: mocks.get, patch: mocks.patch, post: mocks.post, del: mocks.del }),
}));

async function closeTopDialog() {
  const buttons = await screen.findAllByRole('button', { name: 'Close' });
  fireEvent.click(buttons[buttons.length - 1]!);
}

const workflow = {
  id: 1,
  name: '主机健康巡检',
  description: '生成巡检报告',
  status: 'DRAFT',
  current_version: 0,
  enabled: false,
  has_draft: true,
  draft_revision: 0,
  draft_base_version: 0,
  definition: {
    name: 'health-check', version: 1, schemaVersion: 2,
    tasks: [{ name: 'bklite_notification', taskReferenceName: 'notify', type: 'SIMPLE', inputParameters: { notification_type: 'EMAIL', channel_id: 1, recipients: ['1', '5'], title: '巡检完成', body: '完成' } }],
  },
  canvas_metadata: { node_titles: { notify: '发送巡检结果' } },
  engine_name: 'bklite_workflow_1',
  created_by: 'admin', updated_by: 'admin', created_at: '2026-09-03T01:00:00Z', updated_at: '2026-09-03T01:00:00Z',
};

const atoms = [
  {
    key: 'bklite_notification',
    name: '系统通知',
    category: '协作',
    description: '发送通知',
    input_schema: {
      type: 'object',
      properties: {
        notification_type: { type: 'string', title: '通知类型', enum: ['EMAIL'], default: 'EMAIL' },
        channel_id: { type: 'integer', title: '通知渠道', enum: [1], 'x-enum-labels': { 1: '默认邮件渠道' } },
        recipients: {
          type: 'array',
          title: '接收人',
          items: {
            type: 'string',
            enum: ['1', '5'],
            'x-enum-labels': { '1': '管理员 (admin)', '5': '值班工程师 (demo_oncall)' },
            'x-enum-usernames': { '1': 'admin', '5': 'demo_oncall' },
          },
        },
        title: { type: 'string', title: '通知标题' },
        body: { type: 'string', title: '通知内容', 'x-widget': 'textarea' },
        report_artifact: { type: 'object', title: '附件' },
        artifacts: { type: 'array', title: 'Office 附件', items: { type: 'string' } },
      },
      required: ['notification_type', 'channel_id', 'recipients', 'title', 'body'],
    },
    output_schema: { type: 'object', properties: { delivery: { type: 'object', title: '投递回执', additionalProperties: true } } },
    safety_level: 'MUTATION',
  },
  {
    key: 'bklite_http_request',
    name: 'HTTP 请求',
    category: '动作',
    description: '按 Method 与完整 URL 发起 HTTP 请求',
    input_schema: {
      type: 'object',
      properties: {
        method: { type: 'string', title: '请求方法', enum: ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], default: 'GET', 'x-binding': 'literal-only' },
        url: { type: 'string', title: 'URL', maxLength: 2000 },
        query: { type: 'object', title: '查询参数', 'x-widget': 'key-value', additionalProperties: { type: 'string' } },
        headers: { type: 'object', title: '请求头', 'x-widget': 'key-value', additionalProperties: { type: 'string' } },
        body: { type: 'object', title: '请求体', jsonEditorAllowed: true },
        timeout: { type: 'integer', title: '超时时间（秒）', default: 30 },
      },
      required: ['method', 'url'],
    },
    output_schema: { type: 'object', properties: { status_code: { type: 'integer', title: '状态码' }, body: { title: '响应体' }, size: { type: 'integer', title: '响应大小' } } },
    safety_level: 'MUTATION',
  },
  {
    key: 'bklite_job_execute',
    name: '作业执行',
    category: '作业平台',
    description: '在授权目标上执行脚本',
    input_schema: {
      type: 'object',
      properties: {
        targets: { type: 'array', title: '目标主机', description: '可从左侧拖入兼容字段或手动填写，也可从节点管理或作业平台选择主机；两个来源不能混选', items: { type: 'string' }, maxItems: 100 },
        linux_script_type: { type: 'string', title: 'Linux 脚本类型', enum: ['shell'], default: 'shell' },
        linux_script_content: { type: 'string', title: 'Linux 脚本' },
      },
      required: ['targets'],
    },
    ui_schema: { linux_script_content: { 'ui:widget': 'code', 'ui:language': 'sh' } },
    output_schema: { type: 'object', properties: { results: { type: 'array' } } },
    safety_level: 'MUTATION',
  },
  {
    key: 'bklite_document_render',
    name: '文档生成',
    category: '输出',
    description: '使用用户模板生成文档',
    input_schema: {
      type: 'object',
      properties: {
        template: { type: 'object', title: 'Word / Excel 模板' },
        data: { type: 'object', title: '文档数据' },
      },
      required: ['template', 'data'],
    },
    output_schema: { type: 'object', properties: { artifact: { type: 'object' } } },
    safety_level: 'READ_ONLY',
  },
];

describe('编排中心正式设计器', { timeout: 30000 }, () => {
  beforeAll(() => {
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: vi.fn(() => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn() })),
    });
    class ResizeObserverMock {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', ResizeObserverMock);
  });

  beforeEach(() => {
    mocks.get.mockReset();
    mocks.post.mockReset();
    mocks.patch.mockReset();
    mocks.del.mockReset();
    mocks.push.mockReset();
    mocks.replace.mockReset();
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(workflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      return Promise.resolve([]);
    });
  });

  it('新建时只在前端打开空白画布，首次保存才创建流程', async () => {
    const draftName = '流程20260909101910372';
    const created = { ...workflow, id: 7, name: draftName };
    mocks.get.mockImplementation((url: string) => {
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.reject(new Error(`unexpected GET ${url}`));
    });
    mocks.post.mockResolvedValue(created);

    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName={draftName} /></App>);

    expect(await screen.findByDisplayValue(draftName)).not.toBeNull();
    expect(mocks.get).toHaveBeenCalledTimes(1);
    expect(mocks.get).toHaveBeenCalledWith('/workflow/api/workflows/atoms/', expect.anything());
    expect(mocks.post).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /保存草稿/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/',
      expect.objectContaining({
        name: draftName,
        starter: 'blank',
        definition: expect.objectContaining({ tasks: [] }),
        canvas_metadata: expect.objectContaining({ trigger_nodes: [], return_nodes: [], edges: [] }),
      }),
    ));
    expect(mocks.replace).toHaveBeenCalledWith('/workflow/workflows/7?mode=edit');
  });

  it('保存草稿时只有保存按钮转圈，发布按钮禁用', async () => {
    let resolveSave: (value: unknown) => void = () => undefined;
    mocks.post.mockImplementation(() => new Promise((resolve) => { resolveSave = resolve; }));
    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="空白流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: /保存草稿/ }));

    const saveButton = await screen.findByRole('button', { name: /保存草稿/ });
    const publishButton = screen.getByRole('button', { name: /发布/ });
    expect(saveButton.className).toContain('ant-btn-loading');
    expect(publishButton.className).not.toContain('ant-btn-loading');
    expect(publishButton).toHaveProperty('disabled', true);

    resolveSave({ ...workflow, id: 7, name: '空白流程' });
    await waitFor(() => expect(screen.getByRole('button', { name: /发布/ })).toHaveProperty('disabled', false));
  });

  it('新建流程的第一个节点只能选择触发器', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="空白流程" /></App>);

    const addFirstNode = await screen.findByRole('button', { name: '添加第一个节点' });
    expect(container.querySelector('.react-flow__background-pattern.dots')).not.toBeNull();
    expect(container.querySelector('.react-flow__background')?.getAttribute('style')).toContain('--xy-background-pattern-color-props: var(--color-border-3)');
    expect(screen.queryByText('表单触发器')).toBeNull();

    fireEvent.click(addFirstNode);

    expect(await screen.findByRole('dialog', { name: /选择触发器/ })).not.toBeNull();
    expect(screen.getByText(/每个流程先从一个触发器开始/)).not.toBeNull();
    expect(screen.getByRole('button', { name: /表单触发器/ })).not.toBeNull();
    expect(screen.getByText('由人工填写表单后启动流程')).not.toBeNull();
    expect(screen.getByText('按计划时间自动启动流程')).not.toBeNull();
    expect(screen.getByText('由外部 HTTP 回调启动流程')).not.toBeNull();
    expect(screen.getByText('由 NATS 事件消息启动流程')).not.toBeNull();
    expect(screen.queryByText('创建一个流程入口')).toBeNull();
    expect(screen.queryByRole('button', { name: /系统通知/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /条件分支/ })).toBeNull();
  });

  it('点击触发器后立即加入画布，关闭配置不会撤销节点', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="空白流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));

    const inspectorNameInput = await screen.findByDisplayValue('表单触发器');
    const inspectorDialog = inspectorNameInput.closest<HTMLElement>('.ant-modal-content');
    expect(inspectorDialog).not.toBeNull();
    expect(container.querySelector('[data-workflow-node="trigger"] button[aria-label="表单触发器"]')).not.toBeNull();

    if (!inspectorDialog) return;
    fireEvent.click(within(inspectorDialog).getByRole('button', { name: 'Close' }));

    expect(container.querySelector('[data-workflow-node="trigger"] button[aria-label="表单触发器"]')).not.toBeNull();
    expect(screen.queryByRole('button', { name: '添加第一个节点' })).toBeNull();
  });

  it('允许删除唯一触发器，空画布仍可保存为草稿', async () => {
    const created = { ...workflow, id: 7, name: '可保存的空草稿', definition: { ...workflow.definition, tasks: [] }, canvas_metadata: { trigger_nodes: [], return_nodes: [], edges: [] } };
    mocks.post.mockResolvedValue(created);
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="可保存的空草稿" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    const trigger = container.querySelector<HTMLButtonElement>('[data-workflow-node="trigger"] button[aria-label="表单触发器"]');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('button', { name: '删除节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /^删\s*除$/ }));

    expect(await screen.findByRole('button', { name: '添加第一个节点' })).not.toBeNull();
    expect(screen.queryByText('流程至少需要一个触发器')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /保存草稿/ }));
    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/',
      expect.objectContaining({ canvas_metadata: expect.objectContaining({ trigger_nodes: [] }), starter: 'blank' }),
    ));
  });

  it('未首次保存时单步执行先确认保存，确认后自动继续测试', async () => {
    mocks.post.mockImplementation((url: string, payload: Record<string, unknown>) => {
      if (url === '/workflow/api/workflows/') return Promise.resolve({ ...workflow, id: 7, name: '首次测试', definition: payload.definition, canvas_metadata: payload.canvas_metadata });
      if (url === '/workflow/api/workflows/7/debug/') return Promise.resolve({ id: 'debug-7', status: 'SUCCEEDED', output: { result: { status_code: 200 } }, permission: ['View'] });
      return Promise.resolve({});
    });
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="首次测试" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /HTTP 请求/ }));
    await closeTopDialog();
    const httpNode = container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="HTTP 请求"]');
    expect(httpNode).not.toBeNull();
    if (!httpNode) return;
    fireEvent.click(httpNode);
    fireEvent.click(screen.getByRole('button', { name: '单步执行' }));

    expect((await screen.findAllByText('保存草稿后继续测试？')).length).toBeGreaterThan(0);
    expect(mocks.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /保存并继续/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/workflow/api/workflows/', expect.objectContaining({ starter: 'blank' })));
    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/workflow/api/workflows/7/debug/', expect.objectContaining({ task_reference: 'http_request' })));
    await waitFor(() => expect(screen.getByRole('region', { name: '节点输出' })).not.toBeNull());
    expect(screen.getByRole('button', { name: /调试流程/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /调试详情/ })).toBeNull();
  });

  it('未保存流程连续点击调试只创建一个草稿并打开一个调试表单', async () => {
    mocks.post.mockImplementation((url: string, draft: Record<string, unknown>) => {
      if (url === '/workflow/api/workflows/') return Promise.resolve({ ...workflow, ...draft, id: 7 });
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });
    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="新草稿" /></App>);
    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    const debugButton = screen.getByRole('button', { name: /调试流程/ });
    act(() => { debugButton.click(); debugButton.click(); });
    const confirm = await screen.findByRole('button', { name: /保存并继续/ });
    fireEvent.click(confirm);
    expect(await screen.findByText('调试当前草稿')).not.toBeNull();
    expect(mocks.post).toHaveBeenCalledTimes(1);
  });

  it('表单触发器的节点测试和整流程调试共用 Schema 动态表单', async () => {
    const formWorkflow = {
      ...workflow,
      definition: { ...workflow.definition, tasks: [] },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '健康巡检表单', trigger_type: 'FORM', config: {},
          input_schema: {
            type: 'object',
            properties: {
              targets: {
                type: 'array', title: '目标主机', items: { type: 'string' }, 'x-widget': 'target-selector',
                'x-target-binding': { mode: 'runtime', allowedSources: ['node_mgmt'], allowedOperatingSystems: ['linux', 'windows'], minCount: 1, maxCount: 20 },
              },
              report_template: {
                type: 'object', title: '报告模板', 'x-widget': 'file-upload',
                'x-file-options': { accept: ['docx', 'xlsx'], maxSizeMiB: 5, maxCount: 1, sourceModes: ['upload'] },
              },
            },
            required: ['targets', 'report_template'],
            additionalProperties: false,
          },
        }],
        return_nodes: [],
        edges: [],
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(formWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      return Promise.resolve([]);
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    let trigger: HTMLButtonElement | null = null;
    await waitFor(() => {
      trigger = container.querySelector<HTMLButtonElement>('[data-workflow-node="trigger"] button[aria-label="健康巡检表单"]');
      expect(trigger).not.toBeNull();
    });
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.doubleClick(trigger);
    fireEvent.click(await screen.findByRole('button', { name: /执行节点/ }));

    const nodeTestTitle = await screen.findByText('测试当前节点');
    const nodeTestDialog = nodeTestTitle.closest<HTMLElement>('.ant-modal-content');
    expect(nodeTestDialog).not.toBeNull();
    expect(within(nodeTestDialog!).getByText('目标主机')).not.toBeNull();
    expect(within(nodeTestDialog!).getByText('报告模板')).not.toBeNull();
    expect(within(nodeTestDialog!).getByRole('button', { name: /选择 Word \/ Excel 模板/ })).not.toBeNull();
    expect(within(nodeTestDialog!).getByRole('button', { name: 'Word' })).not.toBeNull();
    expect(within(nodeTestDialog!).getByRole('button', { name: 'Excel' })).not.toBeNull();
    fireEvent.click(within(nodeTestDialog!).getByRole('button', { name: /Cancel|取\s*消/ }));

    const inspector = screen.getByDisplayValue('健康巡检表单').closest<HTMLElement>('.ant-modal-content');
    expect(inspector).not.toBeNull();
    fireEvent.click(within(inspector!).getByRole('button', { name: 'Close' }));
    fireEvent.click(screen.getByRole('button', { name: /调试流程/ }));

    const debugTitle = await screen.findByText('调试当前草稿');
    const debugDialog = debugTitle.closest<HTMLElement>('.ant-modal-content');
    expect(debugDialog).not.toBeNull();
    expect(within(debugDialog!).getByText('目标主机')).not.toBeNull();
    expect(within(debugDialog!).getByText('报告模板')).not.toBeNull();
    expect(within(debugDialog!).queryByText('调试入口')).toBeNull();
    expect(within(debugDialog!).getByRole('button', { name: 'Word' })).not.toBeNull();
    expect(within(debugDialog!).getByRole('button', { name: 'Excel' })).not.toBeNull();
  });

  it('多触发器流程调试时选择一个入口并生成单条调试执行', async () => {
    const multiTriggerWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [
          { id: 'trigger_form', name: '人工表单', trigger_type: 'FORM', input_schema: { type: 'object', properties: {}, required: [] }, config: {} },
          { id: 'trigger_webhook', name: '告警 Webhook', trigger_type: 'WEBHOOK', input_schema: { type: 'object', properties: {}, required: [] }, config: { response_mode: 'IMMEDIATE' } },
        ],
        return_nodes: [],
        edges: [
          { id: 'from-form', source: 'trigger_form', target: 'notify' },
          { id: 'from-webhook', source: 'trigger_webhook', target: 'notify' },
        ],
        node_titles: { notify: '发送巡检结果' },
      },
    };
    const debugRecord = {
      id: 'debug-webhook-1',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'WEBHOOK',
      trigger_id: 'trigger_webhook',
      permission: ['View'],
      workflow_name: multiTriggerWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(multiTriggerWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      if (String(url).endsWith('/executions/debug-webhook-1/')) return Promise.resolve(debugRecord);
      if (String(url).endsWith('/executions/debug-webhook-1/nodes/')) {
        return Promise.resolve({
          nodes: [{ reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'RUNNING', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null }],
          default_node_reference: 'notify',
        });
      }
      if (String(url).includes('/executions/debug-webhook-1/nodes/notify')) {
        return Promise.resolve({
          node: { reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'RUNNING', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null },
          instances: [],
          execution_info: {},
          inputs: {},
          outputs: {},
          artifacts: [],
          error: null,
        });
      }
      return Promise.resolve([]);
    });
    const firstStart = Promise.withResolvers<never>();
    mocks.post.mockReturnValueOnce(firstStart.promise).mockResolvedValue(debugRecord);

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));

    const debugDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    expect(debugDialog).not.toBeNull();
    expect(within(debugDialog!).getByText('调试入口')).not.toBeNull();
    fireEvent.mouseDown(within(debugDialog!).getByRole('combobox'));
    fireEvent.click(await screen.findByText('告警 Webhook · WEBHOOK'));
    const startButton = within(debugDialog!).getByRole('button', { name: '开始调试' });
    act(() => { startButton.click(); startButton.click(); });
    expect(mocks.post).toHaveBeenCalledTimes(1);
    expect(startButton).toHaveProperty('disabled', true);
    await act(async () => firstStart.reject(new Error('启动失败')));
    expect(await screen.findByText('启动失败')).not.toBeNull();
    expect(startButton).toHaveProperty('disabled', false);
    fireEvent.click(startButton);

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ trigger_id: 'trigger_webhook', inputs: {} }),
    ));
    expect(mocks.post.mock.calls.filter(([url]) => String(url).endsWith('/debug/'))).toHaveLength(2);
    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /重新调试/ })).toBeNull();
    expect(await screen.findByText('执行详情')).not.toBeNull();
    expect(mocks.push).not.toHaveBeenCalledWith('/workflow/executions/debug-webhook-1');
  });

  it('单一定时触发调试时跳过表单，按节点配置生成事件后直接开跑', async () => {
    const scheduleWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_schedule',
          name: '定时触发器',
          trigger_type: 'SCHEDULE',
          input_schema: {
            type: 'object',
            properties: {
              triggered_at: { type: 'string', title: '触发时间' },
              scheduled_at: { type: 'string', title: '计划时间' },
              timezone: { type: 'string', title: '生效时区' },
              schedule: { type: 'array', title: '调度规则', items: { type: 'string' } },
              test: { type: 'boolean', title: '是否测试' },
            },
            required: ['triggered_at', 'scheduled_at', 'timezone', 'schedule', 'test'],
          },
          config: { frequency: 'daily', time: ['02:00'] },
        }],
        return_nodes: [],
        edges: [],
      },
    };
    const testOutput = {
      triggered_at: '2026-09-18T09:24:02+08:00',
      scheduled_at: '2026-09-19T02:00:00+08:00',
      timezone: 'Asia/Shanghai',
      schedule: ['0 2 * * *'],
      test: true,
    };
    const debugRecord = {
      id: 'debug-schedule-1',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'SCHEDULE',
      trigger_id: 'trigger_schedule',
      permission: ['View'],
      workflow_name: scheduleWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(scheduleWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      if (String(url).endsWith('/executions/debug-schedule-1/')) return Promise.resolve(debugRecord);
      if (String(url).endsWith('/executions/debug-schedule-1/nodes/')) {
        return Promise.resolve({ nodes: [], default_node_reference: '' });
      }
      return Promise.resolve([]);
    });
    const previewPending = Promise.withResolvers<void>();
    mocks.post.mockImplementation((url: string) => {
      if (url.endsWith('/triggers/schedule-preview/')) {
        return previewPending.promise.then(() => ({
          config: { frequency: 'daily', time: ['02:00'], expressions: ['0 2 * * *'], timezone: 'Asia/Shanghai' },
          expressions: ['0 2 * * *'],
          timezone: 'Asia/Shanghai',
          next_runs: ['2026-09-19T02:00:00+08:00'],
          test_output: testOutput,
        }));
      }
      if (url.endsWith('/workflows/1/debug/')) {
        return Promise.resolve(debugRecord);
      }
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const debugButton = await screen.findByRole('button', { name: /调试流程/, description: '调试账号 admin · 组织 当前组织' });
    const identity = screen.getByRole('group', { name: '调试账号 admin · 组织 当前组织' });
    expect(within(identity).getByText('admin')).not.toBeNull();
    expect(within(identity).getByText('当前组织')).not.toBeNull();
    act(() => { debugButton.click(); debugButton.click(); });
    expect(mocks.post).toHaveBeenCalledTimes(1);
    expect(debugButton).toHaveProperty('disabled', true);
    await act(async () => previewPending.resolve());

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/triggers/schedule-preview/',
      expect.objectContaining({ config: expect.objectContaining({ frequency: 'daily', time: ['02:00'] }) }),
    ));
    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ trigger_id: 'trigger_schedule', inputs: testOutput }),
    ));
    expect(screen.queryByText('调试当前草稿')).toBeNull();
    expect(screen.queryByText('触发时间')).toBeNull();
    expect(screen.queryByText('是否测试')).toBeNull();
    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /重新调试/ })).toBeNull();
    expect(await screen.findByText('执行详情')).not.toBeNull();
    expect(screen.getByRole('button', { name: /保存草稿/ }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('button', { name: /发布/ }).hasAttribute('disabled')).toBe(true);
  });

  it('多触发器调试选定时入口时不展示事件表单，开始调试时自动生成事件', async () => {
    const multiTriggerWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [
          {
            id: 'trigger_nats',
            name: '事件触发器（NATS）',
            trigger_type: 'NATS',
            input_schema: { type: 'object', properties: { message: { type: 'string', title: '告警/输入内容' } }, required: [] },
            config: {},
          },
          {
            id: 'trigger_schedule',
            name: '定时触发器',
            trigger_type: 'SCHEDULE',
            input_schema: {
              type: 'object',
              properties: {
                triggered_at: { type: 'string', title: '触发时间' },
                schedule: { type: 'array', title: '调度规则', items: { type: 'string' } },
                test: { type: 'boolean', title: '是否测试' },
              },
              required: ['triggered_at', 'schedule', 'test'],
            },
            config: { frequency: 'daily', time: ['02:00'], execution_team_id: 8, execution_username: 'publisher' },
          },
        ],
        return_nodes: [],
        edges: [],
      },
    };
    const testOutput = {
      triggered_at: '2026-09-18T09:24:02+08:00',
      scheduled_at: '2026-09-19T02:00:00+08:00',
      timezone: 'Asia/Shanghai',
      schedule: ['0 2 * * *'],
      test: true,
    };
    const debugRecord = {
      id: 'debug-schedule-multi',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'SCHEDULE',
      trigger_id: 'trigger_schedule',
      permission: ['View'],
      workflow_name: multiTriggerWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(multiTriggerWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      if (String(url).endsWith('/executions/debug-schedule-multi/')) return Promise.resolve(debugRecord);
      if (String(url).endsWith('/executions/debug-schedule-multi/nodes/')) {
        return Promise.resolve({ nodes: [], default_node_reference: '' });
      }
      return Promise.resolve([]);
    });
    mocks.post.mockImplementation((url: string) => {
      if (url.endsWith('/triggers/schedule-preview/')) {
        return Promise.resolve({
          config: { frequency: 'daily', time: ['02:00'], expressions: ['0 2 * * *'], timezone: 'Asia/Shanghai' },
          expressions: ['0 2 * * *'],
          timezone: 'Asia/Shanghai',
          next_runs: ['2026-09-19T02:00:00+08:00'],
          test_output: testOutput,
        });
      }
      if (url.endsWith('/workflows/1/debug/')) {
        return Promise.resolve(debugRecord);
      }
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));

    const debugDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    expect(within(debugDialog!).getByRole('button', { name: '开始调试', description: '调试账号 admin · 组织 当前组织' })).not.toBeNull();
    fireEvent.mouseDown(within(debugDialog!).getByRole('combobox'));
    fireEvent.click(await screen.findByText('定时触发器 · SCHEDULE'));

    expect(within(debugDialog!).queryByText('触发时间')).toBeNull();
    expect(within(debugDialog!).queryByText('是否测试')).toBeNull();
    expect(within(debugDialog!).queryByText('调度规则')).toBeNull();

    fireEvent.click(within(debugDialog!).getByRole('button', { name: '开始调试', description: '调试账号 admin · 组织 运维二组' }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ trigger_id: 'trigger_schedule', inputs: testOutput }),
    ));
  });

  it('选择动作原子后立即加入画布，无需在配置弹窗保存', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="空白流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /系统通知/ }));
    expect(await screen.findByRole('dialog')).not.toBeNull();
    expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="系统通知"]')).not.toBeNull();
    expect(screen.queryByRole('button', { name: /^保\s*存$/ })).toBeNull();
    await closeTopDialog();
    expect(screen.queryByRole('button', { name: '添加第一个节点' })).toBeNull();
  });

  it('点击查看原子详情展示目录信息', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="空白流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /文档生成/ }));
    await closeTopDialog();

    fireEvent.click(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')!);
    fireEvent.click(await screen.findByRole('button', { name: '查看原子详情' }));

    const detailDialog = (await screen.findByText('查看原子详情')).closest<HTMLElement>('.ant-modal-content');
    expect(detailDialog).not.toBeNull();
    expect(within(detailDialog!).getByText('bklite_document_render')).not.toBeNull();
    expect(within(detailDialog!).getByText('使用用户模板生成文档')).not.toBeNull();
    expect(within(detailDialog!).getByText('只读')).not.toBeNull();
  });

  it('作业执行可从作业平台选择主机并回填节点固定值', async () => {
    const jobTarget = { id: 'manual:11', source: 'job_mgmt', source_id: 11, name: 'job-linux-01', ip: '10.10.41.101', operating_system: 'linux' };
    mocks.get.mockImplementation((url: string) => {
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (url.includes('/workflows/targets/?') && url.includes('source=job_mgmt')) return Promise.resolve({ source: 'job_mgmt', count: 1, items: [jobTarget] });
      if (url.includes('/workflows/targets/?') && url.includes('source=node_mgmt')) return Promise.resolve({ source: 'node_mgmt', count: 0, items: [] });
      return Promise.resolve([]);
    });
    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="作业流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /作业执行/ }));

    const nodeName = screen.getByDisplayValue('作业执行');
    expect(nodeName.closest('.ant-form-item')?.querySelector('.ant-form-item-required')).not.toBeNull();
    expect(screen.getAllByTestId('workflow-reference-dropzone').length).toBeGreaterThan(0);
    fireEvent.click(await screen.findByRole('button', { name: /选择主机/ }));
    expect(screen.getByRole('tab', { name: /节点管理/ })).not.toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: '作业平台' }));
    const row = (await screen.findByText('job-linux-01')).closest('tr');
    expect(row).not.toBeNull();
    fireEvent.click(within(row!).getByRole('checkbox'));
    expect(await screen.findByText(/已选 1 台/)).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '确认选择' }));

    await waitFor(() => {
      expect(screen.getAllByText(/job-linux-01|作业目标 #11/).length).toBeGreaterThan(0);
    });
    expect(screen.queryByText('manual:11')).toBeNull();
  });

  it('上游表单只允许 Linux 时，作业节点选择主机弹窗禁用 Windows', async () => {
    const linuxHost = { id: 'node:l1', source: 'node_mgmt', source_id: 'l1', name: 'linux-01', ip: '10.0.0.8', operating_system: 'linux', connected: true };
    const windowsHost = { id: 'node:w1', source: 'node_mgmt', source_id: 'w1', name: 'win-01', ip: '10.0.0.9', operating_system: 'windows', connected: true };
    const jobWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [{
          name: 'bklite_job_execute',
          taskReferenceName: 'scan',
          type: 'SIMPLE',
          inputParameters: {
            targets: '${workflow.input.targets}',
            script_type: 'powershell',
            script_content: 'Write-Output ok',
          },
        }],
      },
      canvas_metadata: {
        node_titles: { scan: '作业执行' },
        trigger_nodes: [{
          id: 'trigger_form',
          name: 'Linux 健康巡检表单',
          trigger_type: 'FORM',
          input_schema: {
            type: 'object',
            properties: {
              targets: {
                type: 'array',
                title: '目标主机',
                'x-target-binding': {
                  mode: 'runtime',
                  allowedSources: ['node_mgmt', 'job_mgmt'],
                  allowedOperatingSystems: ['linux'],
                  minCount: 1,
                  maxCount: 100,
                },
              },
            },
            required: ['targets'],
          },
          config: {},
        }],
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(jobWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (url.includes('source=node_mgmt')) return Promise.resolve({ source: 'node_mgmt', count: 2, items: [linuxHost, windowsHost] });
      return Promise.resolve({ source: 'job_mgmt', count: 0, items: [] });
    });
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const node = await waitFor(() => {
      const button = container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="作业执行"]');
      expect(button).not.toBeNull();
      return button!;
    });
    fireEvent.doubleClick(node);
    fireEvent.click(await screen.findByRole('button', { name: /选择主机/ }));

    const linuxRow = (await screen.findByText('linux-01')).closest('tr');
    const windowsRow = (await screen.findByText('win-01')).closest('tr');
    expect(within(linuxRow!).getByRole('checkbox')).toHaveProperty('disabled', false);
    expect(within(windowsRow!).getByRole('checkbox')).toHaveProperty('disabled', true);
  });

  it('Webhook 在立即响应时展示不可添加的响应节点，等待模式才允许添加', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="Webhook 流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /Webhook 触发器/ }));

    expect(await screen.findByText('Webhook 接口')).not.toBeNull();
    const triggerName = screen.getByDisplayValue('Webhook 触发器');
    expect(triggerName.closest('.ant-form-item')?.querySelector('.ant-form-item-required')).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /添加请求输入字段/ }));
    expect(screen.getByDisplayValue('新请求字段')).not.toBeNull();
    expect(screen.getByText('立即响应（返回 execution_id）')).not.toBeNull();
    expect(screen.getByText('调用方要看到流程结果时，改为「等待流程结果」，再从节点列表添加「Webhook 响应」。')).not.toBeNull();

    fireEvent.click(document.querySelector<HTMLButtonElement>('.ant-modal-close')!);
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    expect(screen.getByRole('button', { name: /Webhook 响应/ })).toHaveProperty('disabled', true);
    await closeTopDialog();

    const trigger = container.querySelector<HTMLButtonElement>('[data-workflow-node="trigger"] button[aria-label="Webhook 触发器"]');
    expect(trigger).not.toBeNull();
    fireEvent.doubleClick(trigger!);
    fireEvent.mouseDown(await screen.findByText('立即响应（返回 execution_id）'));
    fireEvent.click(await screen.findByText('等待流程结果（同步）'));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    expect(await screen.findByRole('button', { name: /Webhook 响应/ })).toHaveProperty('disabled', false);
  });

  it('Webhook 监听真实测试请求并用 body 推断输入字段', async () => {
    const webhookWorkflow = {
      ...workflow,
      name: 'Webhook 测试',
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_webhook',
          name: 'Webhook 触发器',
          trigger_type: 'WEBHOOK',
          input_schema: {
            type: 'object',
            properties: { body: { type: 'object', title: '请求正文', properties: {}, additionalProperties: true } },
            required: ['body'],
            additionalProperties: false,
          },
          config: { response_mode: 'IMMEDIATE' },
        }],
        return_nodes: [],
        edges: [],
      },
    };
    let resolveListen: ((value: unknown) => void) | undefined;
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(webhookWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    mocks.post.mockImplementation((url: string) => {
      if (url.endsWith('/triggers/webhook-test-session/')) return Promise.resolve({ token: 'signed-webhook-session', timeout_seconds: 60 });
      if (url.endsWith('/triggers/webhook-test-listen/')) return new Promise((resolve) => { resolveListen = resolve; });
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const trigger = (await screen.findByText('Webhook 触发器')).closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.doubleClick(trigger);
    fireEvent.click(await screen.findByRole('button', { name: /监听测试请求/ }));

    expect(await screen.findByText(/signed-webhook-session/)).not.toBeNull();
    expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/triggers/webhook-test-session/',
      { workflow_id: 1, node_key: 'trigger_webhook' },
    );
    resolveListen?.({ body: { host: '10.0.0.8', severity: 'critical' } });

    expect(await screen.findByText('已捕获请求')).not.toBeNull();
    expect(screen.getByText('body.host')).not.toBeNull();
    expect(screen.getByText('body.severity')).not.toBeNull();
  });

  it('新建 NATS 触发器时默认写入告警信封 input_schema', async () => {
    mocks.post.mockResolvedValue({ ...workflow, id: 8, name: 'NATS 空白流程' });
    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="NATS 空白流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /事件触发器（NATS）/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: /保存草稿/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/',
      expect.objectContaining({
        canvas_metadata: expect.objectContaining({
          trigger_nodes: [
            expect.objectContaining({
              trigger_type: 'NATS',
              input_schema: expect.objectContaining({
                type: 'object',
                additionalProperties: false,
                required: [],
                properties: expect.objectContaining({
                  message: expect.objectContaining({ type: 'string', title: '告警/输入内容' }),
                  team: expect.objectContaining({ type: 'integer', title: '团队' }),
                  user_ids: expect.objectContaining({ type: 'array', title: '用户' }),
                  object_id: expect.objectContaining({ type: 'string', title: '对象ID' }),
                  scene: expect.objectContaining({ type: 'string', title: '场景' }),
                }),
              }),
            }),
          ],
        }),
      }),
    ));
  });

  it('NATS 只配置节点名称，并通过短时主题监听真实测试事件', async () => {
    const natsWorkflow = {
      ...workflow,
      name: 'NATS 流程',
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_nats',
          name: '事件触发器（NATS）',
          trigger_type: 'NATS',
          input_schema: { type: 'object', properties: {}, required: [], additionalProperties: true },
          config: {},
        }],
        return_nodes: [],
        edges: [],
      },
    };
    let resolveListen: ((value: unknown) => void) | undefined;
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(natsWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    mocks.post.mockImplementation((url: string) => {
      if (url.endsWith('/triggers/nats-test-session/')) return Promise.resolve({
        token: 'signed-session',
        subject: 'bklite.workflow.test.1.trigger_nats.session',
        timeout_seconds: 30,
      });
      if (url.endsWith('/triggers/nats-test-listen/')) return new Promise((resolve) => { resolveListen = resolve; });
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const trigger = (await screen.findByText('事件触发器（NATS）')).closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.doubleClick(trigger);

    expect(await screen.findByDisplayValue('事件触发器（NATS）')).not.toBeNull();
    expect(screen.queryByRole('button', { name: /添加事件字段/ })).toBeNull();
    expect(screen.queryByText(/通道标识|输入参数|输出参数/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /监听测试事件/ }));

    expect(await screen.findByText('bklite.workflow.test.1.trigger_nats.session')).not.toBeNull();
    expect(screen.getByRole('button', { name: /取消监听/ })).not.toBeNull();
    expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/triggers/nats-test-session/',
      { workflow_id: 1, node_key: 'trigger_nats' },
    );
    resolveListen?.({
      event: { event_id: 'evt-1', occurred_at: '2026-09-18T10:00:00Z', producer: 'job-platform', payload: { status: 'SUCCESS' } },
      inputs: { status: 'SUCCESS' },
    });

    expect(await screen.findByText('上次测试')).not.toBeNull();
    expect(screen.getByText('status')).not.toBeNull();
    expect(screen.getByText('已捕获事件')).not.toBeNull();
    expect(container.querySelector('[data-workflow-node="trigger"]')).not.toBeNull();

    mocks.post.mockImplementation((url: string) => {
      if (url.endsWith('/triggers/nats-test-session/')) return Promise.resolve({
        token: 'failed-session',
        subject: 'bklite.workflow.test.1.trigger_nats.failed',
        timeout_seconds: 30,
      });
      if (url.endsWith('/triggers/nats-test-listen/')) return Promise.reject(new Error('timeout'));
      return Promise.reject(new Error(`unexpected POST ${url}`));
    });
    const listenAgain = screen.getByRole<HTMLButtonElement>('button', { name: /监听测试事件/ });
    await waitFor(() => expect(listenAgain.disabled).toBe(false));
    fireEvent.click(listenAgain);

    expect(await screen.findByText('监听失败')).not.toBeNull();
    expect(screen.queryByText('已捕获事件')).toBeNull();
  });

  it('只读定时节点展示发布时绑定的账号和组织', async () => {
    mocks.get.mockImplementation(async (url: string) => {
      if (!url.endsWith('/workflows/1/')) return [];
      return {
        ...workflow, current_version: 1, has_draft: false,
        canvas_metadata: {
          trigger_nodes: [{
            id: 'schedule', name: '定时触发器', trigger_type: 'SCHEDULE',
            input_schema: {}, config: { frequency: 'daily', time: ['02:00'], execution_username: 'scheduler-user', execution_team_id: 81 },
          }],
        },
      };
    });
    render(<App><WorkflowOrchestrationConsole workflowId={1} mode="view" /></App>);
    const trigger = await screen.findByText('定时触发器');
    fireEvent.doubleClick(trigger);
    expect(await screen.findByRole('textbox', { name: '执行账号' })).toHaveProperty('value', 'scheduler-user');
    expect(screen.getByDisplayValue('81')).toHaveProperty('readOnly', true);
  });

  it('旧定时节点默认使用当前账号和组织，换组织和频率后保存单个组织并保留输入定义', async () => {
    const extendedSchema = {
      type: 'object',
      properties: {
        triggered_at: { type: 'string', title: '触发时间' },
        schedule: { type: 'array', title: '调度规则', items: { type: 'string' } },
        message: { type: 'string', title: '告警/输入内容' },
      },
      required: ['triggered_at', 'schedule'],
      additionalProperties: false,
    };
    const scheduleWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_schedule',
          name: '定时触发器',
          trigger_type: 'SCHEDULE',
          input_schema: extendedSchema,
          config: { frequency: 'daily', time: ['02:00'] },
        }],
        return_nodes: [],
        edges: [],
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(scheduleWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    mocks.post.mockResolvedValue({
      config: { frequency: 'weekly', time: ['02:00'], weekdays: [1], expressions: ['0 2 * * 1'], timezone: 'Asia/Shanghai' },
      expressions: ['0 2 * * 1'],
      timezone: 'Asia/Shanghai',
      next_runs: ['2026-09-22T02:00:00+08:00'],
      test_output: { triggered_at: '2026-09-18T09:24:02+08:00', scheduled_at: '2026-09-22T02:00:00+08:00', timezone: 'Asia/Shanghai', schedule: ['0 2 * * 1'], test: true },
    });
    mocks.patch.mockResolvedValue({ ...scheduleWorkflow, draft_revision: 1 });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const trigger = (await screen.findByText('定时触发器')).closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.doubleClick(trigger);

    expect(await screen.findByText('触发频率')).not.toBeNull();
    const account = screen.getByRole('textbox', { name: '执行账号' });
    expect(account).toHaveProperty('value', 'admin');
    expect(account).toHaveProperty('readOnly', true);
    fireEvent.click(within(screen.getByRole('dialog')).getByText('当前组织'));
    fireEvent.click(await screen.findByText('运维二组'));
    fireEvent.mouseDown(screen.getByText('每天'));
    fireEvent.click(await screen.findByText('每周'));
    await closeTopDialog();
    expect(screen.getByRole('button', { name: /调试流程/, description: '调试账号 admin · 组织 运维二组' })).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /保存草稿/ }));

    await waitFor(() => expect(mocks.patch).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/',
      expect.objectContaining({
        canvas_metadata: expect.objectContaining({
          trigger_nodes: [
            expect.objectContaining({
              trigger_type: 'SCHEDULE',
              config: { frequency: 'weekly', time: ['02:00'], weekdays: [1], execution_team_id: 8 },
              input_schema: expect.objectContaining({
                properties: expect.objectContaining({
                  message: expect.objectContaining({ type: 'string', title: '告警/输入内容' }),
                }),
              }),
            }),
          ],
        }),
      }),
    ));
  });

  it('改 Webhook 响应模式只更新 config，不冲掉已扩展的 input_schema', async () => {
    const extendedSchema = {
      type: 'object',
      properties: {
        body: {
          type: 'object',
          title: '请求正文',
          properties: { alert: { type: 'string', title: '告警内容' } },
          additionalProperties: true,
        },
      },
      required: ['body'],
      additionalProperties: false,
    };
    const webhookWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_webhook',
          name: 'Webhook 触发器',
          trigger_type: 'WEBHOOK',
          input_schema: extendedSchema,
          config: { response_mode: 'IMMEDIATE' },
        }],
        return_nodes: [],
        edges: [],
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(webhookWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.resolve([]);
    });
    mocks.patch.mockResolvedValue({ ...webhookWorkflow, draft_revision: 1 });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const trigger = (await screen.findByText('Webhook 触发器')).closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.doubleClick(trigger);

    fireEvent.mouseDown(await screen.findByText('立即响应（返回 execution_id）'));
    fireEvent.click(await screen.findByText('等待流程结果（同步）'));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: /保存草稿/ }));

    await waitFor(() => expect(mocks.patch).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/',
      expect.objectContaining({
        canvas_metadata: expect.objectContaining({
          trigger_nodes: [
            expect.objectContaining({
              trigger_type: 'WEBHOOK',
              config: expect.objectContaining({ response_mode: 'WAIT' }),
              input_schema: expect.objectContaining({
                properties: expect.objectContaining({
                  body: expect.objectContaining({
                    properties: expect.objectContaining({
                      alert: expect.objectContaining({ type: 'string', title: '告警内容' }),
                    }),
                  }),
                }),
              }),
            }),
          ],
        }),
      }),
    ));
  });

  it('定时触发使用结构化频率、预览下次执行并可立即模拟触发', async () => {
    mocks.post.mockResolvedValue({
      config: { frequency: 'daily', time: ['02:00'], expressions: ['0 2 * * *'], expression: '0 2 * * *', timezone: 'Asia/Shanghai' },
      expressions: ['0 2 * * *'],
      timezone: 'Asia/Shanghai',
      next_runs: ['2026-09-19T02:00:00+08:00', '2026-09-20T02:00:00+08:00'],
      test_output: {
        triggered_at: '2026-09-18T09:24:02+08:00',
        scheduled_at: '2026-09-19T02:00:00+08:00',
        timezone: 'Asia/Shanghai',
        schedule: ['0 2 * * *'],
        test: true,
      },
    });

    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="定时流程" /></App>);
    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /定时触发器/ }));

    const scheduleDialog = (await screen.findByText('触发频率')).closest<HTMLElement>('[role="dialog"]')!;
    expect(within(scheduleDialog).getByText('当前组织')).not.toBeNull();
    expect(screen.getByText('每天')).not.toBeNull();
    expect(screen.getByLabelText('执行时间 1')).not.toBeNull();
    expect(screen.queryByText('时区')).toBeNull();
    expect(screen.queryByText('输入参数')).toBeNull();
    expect(screen.queryByText('输出参数')).toBeNull();
    expect(await screen.findByText('2026-09-19 02:00:00')).not.toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /执行节点/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/triggers/schedule-preview/',
      expect.objectContaining({ config: expect.objectContaining({ frequency: 'daily', time: ['02:00'], execution_team_id: 7 }) }),
    ));
    expect(await screen.findByText('上次测试')).not.toBeNull();
  });

  it('未保存的条件节点可以将右值切换为字段引用', async () => {
    render(<App><WorkflowOrchestrationConsole workflowId={null} initialName="条件流程" /></App>);

    fireEvent.click(await screen.findByRole('button', { name: '添加第一个节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /表单触发器/ }));
    await closeTopDialog();
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    fireEvent.click(await screen.findByRole('button', { name: /条件分支/ }));
    fireEvent.mouseDown(await screen.findByText('固定值'));
    fireEvent.click(await screen.findByText('字段引用'));

    expect(await screen.findByText('选择同类型右值字段')).not.toBeNull();
  });

  it('以点阵画布为主，并按需打开原子选择和节点配置', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    expect(await screen.findByText('表单触发器')).not.toBeNull();
    expect(container.querySelector('main')?.className).toContain('h-full');
    fireEvent.click(screen.getByRole('button', { name: '添加节点' }));
    expect(await screen.findByText('动作')).not.toBeNull();
    expect(screen.queryByText('子流程触发器')).toBeNull();
    expect(screen.queryByText('子流程响应')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /系统通知/ }));
    expect(await screen.findByText('节点名称')).not.toBeNull();
    expect(screen.queryByText('节点引用')).toBeNull();
    expect(screen.queryByText('节点类型')).toBeNull();
  });

  it('HTTP 请求保留业务配置并可直接执行真实步骤', async () => {
    const httpWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [{
          name: 'bklite_http_request',
          taskReferenceName: 'request_status',
          type: 'SIMPLE',
          inputParameters: { method: 'GET', url: 'https://example.com/health', query: {}, headers: {}, timeout: 30 },
        }],
      },
      canvas_metadata: {
        trigger_nodes: [{ id: 'trigger_schedule', name: '定时触发器', trigger_type: 'SCHEDULE', input_schema: { type: 'object', properties: {}, required: [] }, config: {} }],
        node_titles: { request_status: '检查服务状态' },
      },
    };
    const httpExecution = {
      id: 'execution-http-1',
      status: 'SUCCEEDED',
      output: { result: { status_code: 200, body: { status: 'ok' }, size: 15 } },
      permission: ['View'],
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(httpWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 0, items: [] });
      if (String(url).endsWith('/executions/execution-http-1/')) return Promise.resolve(httpExecution);
      return Promise.resolve([]);
    });
    mocks.post.mockImplementation((url: string) => {
      if (String(url).endsWith('/workflows/1/debug/')) return Promise.resolve(httpExecution);
      return Promise.resolve({});
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="检查服务状态"]')).not.toBeNull());
    const node = container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="检查服务状态"]');
    expect(node).not.toBeNull();
    if (!node) return;
    fireEvent.doubleClick(node);

    expect(await screen.findByDisplayValue('检查服务状态')).not.toBeNull();
    expect(screen.getByText('API')).not.toBeNull();
    expect(screen.getByText('请求参数')).not.toBeNull();
    expect(screen.getByText('请求头')).not.toBeNull();
    expect(screen.getByText('请求体')).not.toBeNull();
    expect(screen.getByText('超时设置（秒）')).not.toBeNull();
    expect(screen.queryByRole('button', { name: '管理连接' })).toBeNull();
    expect(screen.queryByText('高级设置')).toBeNull();
    expect(screen.queryByText('节点引用')).toBeNull();
    expect(screen.queryByText('输入参数')).toBeNull();
    expect(screen.queryByText('输出参数')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /执行节点/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ task_reference: 'request_status', node_inputs: expect.objectContaining({ method: 'GET', url: 'https://example.com/health' }) }),
    ));
    await waitFor(() => expect(screen.getByText('节点测试完成，输出已回填到右侧')).not.toBeNull());
    // 单步只回填右侧输出，不进入全流程调试会话
    expect(screen.getByRole('button', { name: /调试流程/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /调试详情/ })).toBeNull();
    expect(screen.getByRole('button', { name: /保存草稿/ }).hasAttribute('disabled')).toBe(false);
  });

  it('文档生成可引用整个作业输出，并在测试前轻量校验模板', async () => {
    const documentWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [
          { name: 'bklite_job_execute', taskReferenceName: 'job_execute', type: 'SIMPLE', inputParameters: { targets: [] } },
          { name: 'bklite_document_render', taskReferenceName: 'document_render', type: 'SIMPLE', inputParameters: { template: '${workflow.input.file}', data: '${job_execute.output}' } },
        ],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '表单触发器', trigger_type: 'FORM', config: {},
          input_schema: {
            type: 'object',
            properties: { file: { type: 'object', title: '报告模板', 'x-widget': 'file-upload' } },
            required: ['file'],
          },
        }],
        edges: [
          { id: 'edge-1', source: 'trigger_form', target: 'job_execute' },
          { id: 'edge-2', source: 'job_execute', target: 'document_render' },
        ],
        node_titles: { job_execute: '作业执行', document_render: '文档生成' },
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(documentWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      return Promise.resolve([]);
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')!);

    expect(await screen.findByText('${job_execute.output}')).not.toBeNull();
    expect(screen.queryByText('该结构没有可生成表单的子字段')).toBeNull();
    const dataItem = screen.getByText('文档数据').closest('.ant-form-item');
    expect(dataItem?.querySelector('[aria-label="question-circle"]')).not.toBeNull();
    expect(dataItem?.querySelector('.ant-form-item-extra')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /执行节点/ }));
    const testDialogTitle = await screen.findByText('测试当前节点');
    const testDialog = testDialogTitle.closest<HTMLElement>('.ant-modal-content');
    expect(testDialog).not.toBeNull();
    expect(within(testDialog!).getByRole('button', { name: 'Word' })).not.toBeNull();
    expect(within(testDialog!).getByRole('button', { name: 'Excel' })).not.toBeNull();
    expect(within(testDialog!).getByRole('button', { name: /上传测试模板/ })).not.toBeNull();
    fireEvent.click(within(testDialog!).getByRole('button', { name: /执行节点/ }));
    expect(await screen.findByText('请先上传 Word 或 Excel 测试模板')).not.toBeNull();
    expect(mocks.post).not.toHaveBeenCalledWith(expect.stringContaining('/debug/'), expect.anything());
  });

  it('文档生成测试弹窗会带入节点已配置的模板和文档数据引用', async () => {
    const uploadedTemplate = {
      kind: 'uploaded',
      name: 'health-inspection.docx',
      format: 'docx',
      size: 2048,
      placeholders: ['summary.total'],
      token: 'template-token-1',
    };
    const documentWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [
          { name: 'bklite_job_execute', taskReferenceName: 'scan', type: 'SIMPLE', inputParameters: { targets: ['host-1'] } },
          {
            name: 'bklite_document_render',
            taskReferenceName: 'document_render',
            type: 'SIMPLE',
            inputParameters: {
              template: uploadedTemplate,
              data: '${scan.output}',
            },
          },
        ],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '表单触发器', trigger_type: 'FORM', config: {},
          input_schema: { type: 'object', properties: {}, required: [] },
        }],
        edges: [
          { id: 'edge-1', source: 'trigger_form', target: 'scan' },
          { id: 'edge-2', source: 'scan', target: 'document_render' },
        ],
        node_titles: { scan: '作业执行', document_render: '文档生成' },
        node_test_data: {
          scan: { summary: { total: 2 }, results: [{ status: 'ok' }] },
        },
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(documentWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      return Promise.resolve([]);
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')!);
    fireEvent.click(await screen.findByRole('button', { name: /执行节点/ }));

    const testDialog = (await screen.findByText('测试当前节点')).closest<HTMLElement>('.ant-modal-content');
    expect(testDialog).not.toBeNull();
    expect(within(testDialog!).getByText('health-inspection.docx')).not.toBeNull();
    expect(within(testDialog!).getByText(/summary\.total/)).not.toBeNull();
    expect(within(testDialog!).queryByRole('button', { name: /替换测试模板/ })).toBeNull();
    expect(within(testDialog!).queryByRole('button', { name: /上传测试模板/ })).toBeNull();
    expect(within(testDialog!).getByDisplayValue('${scan.output}')).not.toBeNull();

    fireEvent.click(within(testDialog!).getByRole('button', { name: /移除测试模板/ }));
    expect(within(testDialog!).getByRole('button', { name: /上传测试模板/ })).not.toBeNull();
    expect(within(testDialog!).queryByText('health-inspection.docx')).toBeNull();
  });

  it('文档生成测试弹窗也会带入已发布固化的模板快照', async () => {
    const documentWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [{
          name: 'bklite_document_render',
          taskReferenceName: 'document_render',
          type: 'SIMPLE',
          inputParameters: {
            template_snapshot: {
              object_key: 'workflow/templates/team/health.docx',
              format: 'docx',
              size: 4096,
              filename_prefix: 'health-inspection',
              sha256: 'a'.repeat(64),
            },
            data: { summary: { total: 1 } },
          },
        }],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '表单触发器', trigger_type: 'FORM', config: {},
          input_schema: { type: 'object', properties: {}, required: [] },
        }],
        edges: [{ id: 'edge-1', source: 'trigger_form', target: 'document_render' }],
        node_titles: { document_render: '文档生成' },
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(documentWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      return Promise.resolve([]);
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector('[data-workflow-node="atom"] button[aria-label="文档生成"]')!);
    fireEvent.click(await screen.findByRole('button', { name: /执行节点/ }));

    const testDialog = (await screen.findByText('测试当前节点')).closest<HTMLElement>('.ant-modal-content');
    expect(testDialog).not.toBeNull();
    expect(within(testDialog!).getByText('health-inspection.docx')).not.toBeNull();
    expect(within(testDialog!).getByText(/已发布固化/)).not.toBeNull();
    expect(within(testDialog!).getByDisplayValue(/"total": 1/)).not.toBeNull();
  });

  it('作业节点测试以摘要样式展示已配主机并可改选作业平台主机', async () => {
    const jobTarget = { id: 'manual:11', source: 'job_mgmt', source_id: 11, name: 'job-linux-01', ip: '10.10.41.101', operating_system: 'linux' };
    const otherTarget = { id: 'manual:12', source: 'job_mgmt', source_id: 12, name: 'job-linux-02', ip: '10.10.41.102', operating_system: 'linux' };
    const jobWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [{ name: 'bklite_job_execute', taskReferenceName: 'job_execute', type: 'SIMPLE', inputParameters: { targets: ['manual:11'] } }],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '表单触发器', trigger_type: 'FORM', config: {},
          input_schema: {
            type: 'object',
            properties: { report_template: { type: 'object', title: '报告模板', 'x-widget': 'file-upload' } },
            required: ['report_template'],
          },
        }],
        edges: [{ id: 'edge-1', source: 'trigger_form', target: 'job_execute' }],
        node_titles: { job_execute: '作业执行' },
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(jobWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (url.includes('/workflows/targets/?') && url.includes('source=job_mgmt')) {
        return Promise.resolve({ source: 'job_mgmt', count: 2, items: [jobTarget, otherTarget] });
      }
      return Promise.resolve([]);
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="作业执行"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector('[data-workflow-node="atom"] button[aria-label="作业执行"]')!);
    fireEvent.click(await screen.findByRole('button', { name: /执行节点/ }));

    const testDialog = (await screen.findByText('测试当前节点')).closest<HTMLElement>('.ant-modal-content');
    expect(testDialog).not.toBeNull();
    expect(within(testDialog!).queryByText('报告模板')).toBeNull();
    expect(within(testDialog!).getByText('已选择 1 台主机')).not.toBeNull();
    expect(within(testDialog!).getByText('点击打开主机选择器，确认后回填本执行表单')).not.toBeNull();
    expect(within(testDialog!).queryByText('manual:11')).toBeNull();

    fireEvent.click(within(testDialog!).getByRole('button', { name: /已选择 1 台主机/ }));
    expect(await screen.findByText(/已选 1 台/)).not.toBeNull();
    expect(screen.getByRole('tab', { name: /节点管理/ })).not.toBeNull();

    const otherRow = (await screen.findByText(otherTarget.name)).closest('tr');
    expect(otherRow).not.toBeNull();
    fireEvent.click(within(otherRow!).getByRole('checkbox'));
    expect(await screen.findByText(/已选 2 台/)).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '确认选择' }));

    await waitFor(() => {
      expect(within(testDialog!).getByText('已选择 2 台主机')).not.toBeNull();
    });
  });

  it('单节点作业调试将表单和上游测试值按类型提交给执行入口', async () => {
    const script = 'printf "%s\\n" "$1" "${HOME}"';
    const items = [{ name: '告警\n${fetch.output.body}' }];
    const jobWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [
          { name: 'bklite_http_request', taskReferenceName: 'fetch', type: 'SIMPLE', inputParameters: {} },
          { name: 'bklite_job_execute', taskReferenceName: 'job_execute', type: 'SIMPLE', inputParameters: {
            targets: ['manual:11'],
            script_type: 'shell',
            script_content: script,
            execution_param_bindings: [
              { kind: 'reference', expression: '${workflow.input.items}' },
              { kind: 'reference', expression: '${fetch.output.status_code}' },
              { kind: 'reference', expression: '${workflow.input.message}' },
            ],
          } },
        ],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '表单触发器', trigger_type: 'FORM', config: {},
          input_schema: { type: 'object', properties: {
            items: { type: 'array', title: '告警列表', items: { type: 'object' } },
            message: { type: 'string', title: '备注', default: '' },
          } },
        }],
        edges: [
          { id: 'edge-1', source: 'trigger_form', target: 'fetch' },
          { id: 'edge-2', source: 'fetch', target: 'job_execute' },
        ],
        node_titles: { fetch: '请求状态', job_execute: '作业执行' },
        node_test_data: { fetch: { status_code: 200 } },
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(jobWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      return Promise.resolve([]);
    });
    mocks.post.mockResolvedValue({ id: 'debug-job', status: 'SUCCEEDED', output: { result: {} } });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="作业执行"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector('[data-workflow-node="atom"] button[aria-label="作业执行"]')!);
    fireEvent.click(await screen.findByRole('button', { name: /执行节点/ }));

    const dialog = (await screen.findByText('测试当前节点')).closest<HTMLElement>('.ant-modal-content');
    if (!dialog) throw new Error('未打开节点测试');
    const itemsInput = within(dialog).getByRole('textbox', { name: '告警列表' });
    const submit = within(dialog).getByRole('button', { name: '执行节点' });
    fireEvent.change(itemsInput, { target: { value: '[' } });
    fireEvent.click(submit);
    expect(await within(dialog).findByText('请输入有效的 JSON')).not.toBeNull();
    expect(mocks.post).not.toHaveBeenCalledWith('/workflow/api/workflows/1/debug/', expect.anything());

    fireEvent.change(itemsInput, { target: { value: JSON.stringify(items) } });
    fireEvent.click(submit);
    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith('/workflow/api/workflows/1/debug/', expect.objectContaining({
      task_reference: 'job_execute',
      inputs: { items, message: '' },
      node_inputs: expect.objectContaining({
        script_content: script,
        execution_param_bindings: [
          { kind: 'reference', expression: '${workflow.input.items}' },
          { kind: 'literal', value: 200 },
          { kind: 'reference', expression: '${workflow.input.message}' },
        ],
      }),
    })));
  });

  it('对外通知在真实发送前明确确认，并支持修改节点名称', async () => {
    mocks.post.mockResolvedValue({
      id: 'execution-notification-1',
      status: 'SUCCEEDED',
      output: { result: { delivery: { status: 'SENT', message_id: 'message-1' } } },
      permission: ['View'],
    });
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]')).not.toBeNull());
    const node = container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]');
    expect(node).not.toBeNull();
    if (!node) return;
    fireEvent.doubleClick(node);

    const nodeName = await screen.findByDisplayValue('发送巡检结果');
    expect(screen.getByText('通知类别')).not.toBeNull();
    expect(screen.getByText('通知方式')).not.toBeNull();
    expect(screen.getByRole('link', { name: /新增通知渠道/ })).not.toBeNull();
    expect(screen.getByText('通知人')).not.toBeNull();
    expect(screen.getByText('通知标题')).not.toBeNull();
    expect(screen.getByText('附件')).not.toBeNull();
    const attachmentItem = screen.getByText('附件').closest('.ant-form-item');
    expect(attachmentItem?.querySelector('[aria-label="question-circle"]')).not.toBeNull();
    expect(attachmentItem?.querySelector('.ant-form-item-extra')).toBeNull();
    expect(screen.queryByText('邮件通知会自动附带本次工作流运行中生成的全部附件，无需手动选择。')).toBeNull();
    expect(screen.getByText('通知内容')).not.toBeNull();
    expect(screen.queryByText('高级设置')).toBeNull();
    fireEvent.change(nodeName, { target: { value: '通知值班人员' } });
    expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="通知值班人员"]')).not.toBeNull();
    expect(screen.queryByText('节点引用')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /执行节点/ }));

    const confirmTitle = (await screen.findAllByText('发送真实测试通知？')).find((item) => item.closest('.ant-modal'));
    const confirm = confirmTitle?.closest<HTMLElement>('.ant-modal');
    expect(confirm).not.toBeNull();
    expect(within(confirm!).getByText('管理员 (admin)、值班工程师 (demo_oncall)')).not.toBeNull();
    expect(mocks.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /发送测试通知/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ task_reference: 'notify', confirmed: true }),
    ));
    const notificationOutput = screen.getByRole('region', { name: '节点输出' });
    fireEvent.click(within(notificationOutput).getByText('JSON'));
    await waitFor(() => {
      const json = within(notificationOutput).getByRole('textbox', { name: 'code-editor-json' }) as HTMLTextAreaElement;
      expect(json.value).toContain('message-1');
    });
  });

  it('去掉编辑器切换 Tab，从右侧工具栏跳转当前流程的执行记录', async () => {
    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    const executionsButton = await screen.findByRole('button', { name: '执行记录' });
    expect(screen.queryByText('编辑器')).toBeNull();

    fireEvent.click(executionsButton);

    expect(mocks.push).toHaveBeenCalledWith('/workflow/executions?query=%E4%B8%BB%E6%9C%BA%E5%81%A5%E5%BA%B7%E5%B7%A1%E6%A3%80');
  });

  it('未产生调试执行时显示调试流程按钮，且不再展示底部调试输出条', async () => {
    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    expect(await screen.findByRole('button', { name: /调试流程/ })).not.toBeNull();
    expect(screen.queryByText('调试输出')).toBeNull();
    expect(screen.queryByRole('button', { name: '运行后可查看执行详情' })).toBeNull();
  });

  it('存在未终态 DEBUG 时再点调试流程仍直接新开，本页会话内可只读查看配置', async () => {
    const formWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '人工表单', trigger_type: 'FORM',
          input_schema: { type: 'object', properties: {}, required: [] }, config: {},
        }],
        return_nodes: [],
        edges: [{ id: 'from-form', source: 'trigger_form', target: 'notify' }],
        node_titles: { notify: '发送巡检结果' },
      },
    };
    const staleDebug = {
      id: 'debug-stale-1',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      permission: ['View'],
      workflow_name: formWorkflow.name,
    };
    const freshDebug = {
      id: 'debug-fresh-1',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      trigger_id: 'trigger_form',
      permission: ['View'],
      workflow_name: formWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(formWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).includes('/executions/?')) return Promise.resolve({ count: 1, items: [staleDebug] });
      if (String(url).endsWith('/executions/debug-fresh-1/')) return Promise.resolve(freshDebug);
      if (String(url).endsWith('/executions/debug-fresh-1/nodes/')) {
        return Promise.resolve({
          nodes: [{ reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'RUNNING', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null }],
          default_node_reference: 'notify',
        });
      }
      if (String(url).includes('/executions/debug-fresh-1/nodes/notify')) {
        return Promise.resolve({
          node: { reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'RUNNING', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null },
          instances: [],
          execution_info: {},
          inputs: {},
          outputs: {},
          artifacts: [],
          error: null,
        });
      }
      return Promise.resolve([]);
    });
    mocks.post.mockResolvedValue(freshDebug);

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));

    expect(screen.queryByText('已有进行中的调试')).toBeNull();
    const debugDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    expect(debugDialog).not.toBeNull();
    fireEvent.click(within(debugDialog!).getByRole('button', { name: '开始调试' }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/workflows/1/debug/',
      expect.objectContaining({ trigger_id: 'trigger_form' }),
    ));
    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /重新调试/ })).toBeNull();
    expect(screen.getByRole('button', { name: /保存草稿/ }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('button', { name: /发布/ }).hasAttribute('disabled')).toBe(true);
    expect(mocks.push).not.toHaveBeenCalledWith('/workflow/executions/debug-stale-1');
    expect(mocks.push).not.toHaveBeenCalledWith('/workflow/executions/debug-fresh-1');

    await closeTopDialog();
    const atom = await waitFor(() => {
      const button = document.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]');
      expect(button).not.toBeNull();
      return button!;
    });
    expect(atom.closest('.react-flow__node')?.classList.contains('nopan')).toBe(true);
    fireEvent.doubleClick(atom);
    const nodeTitle = await screen.findByDisplayValue('发送巡检结果');
    expect(nodeTitle.hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('只读')).not.toBeNull();
  });

  it('调试终态后保留调试详情并显示重新调试，开跑后重新调试隐藏', async () => {
    const formWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '人工表单', trigger_type: 'FORM',
          input_schema: { type: 'object', properties: {}, required: [] }, config: {},
        }],
        return_nodes: [],
        edges: [{ id: 'from-form', source: 'trigger_form', target: 'notify' }],
        node_titles: { notify: '发送巡检结果' },
      },
    };
    const finishedDebug = {
      id: 'debug-done-1',
      status: 'SUCCEEDED',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      trigger_id: 'trigger_form',
      permission: ['View', 'Execute'],
      workflow_name: formWorkflow.name,
    };
    const nextDebug = {
      id: 'debug-done-2',
      status: 'RUNNING',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      trigger_id: 'trigger_form',
      permission: ['View', 'Execute'],
      workflow_name: formWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(formWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).endsWith('/executions/debug-done-1/')) return Promise.resolve(finishedDebug);
      if (String(url).endsWith('/executions/debug-done-1/nodes/')) {
        return Promise.resolve({ nodes: [], default_node_reference: '' });
      }
      if (String(url).endsWith('/executions/debug-done-2/')) return Promise.resolve(nextDebug);
      if (String(url).endsWith('/executions/debug-done-2/nodes/')) {
        return Promise.resolve({ nodes: [], default_node_reference: '' });
      }
      return Promise.resolve([]);
    });
    mocks.post
      .mockResolvedValueOnce(finishedDebug)
      .mockResolvedValueOnce(nextDebug);

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));
    const firstDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    fireEvent.click(within(firstDialog!).getByRole('button', { name: '开始调试' }));

    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(await screen.findByRole('button', { name: /重新调试/, description: '调试账号 admin · 组织 当前组织' })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /调试流程/ })).toBeNull();
    await closeTopDialog();

    fireEvent.click(screen.getByRole('button', { name: /重新调试/ }));
    const againDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    fireEvent.click(within(againDialog!).getByRole('button', { name: '开始调试' }));

    await waitFor(() => expect(mocks.post.mock.calls.filter(([url]) => String(url).endsWith('/debug/'))).toHaveLength(2));
    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(screen.queryByRole('button', { name: /重新调试/ })).toBeNull();
  });

  it('调试附着时双击原子把本次输出写入右侧 node_test_data，展示与单步测试一致', async () => {
    const formWorkflow = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '人工表单', trigger_type: 'FORM',
          input_schema: { type: 'object', properties: {}, required: [] }, config: {},
        }],
        return_nodes: [],
        edges: [{ id: 'from-form', source: 'trigger_form', target: 'notify' }],
        node_titles: { notify: '发送巡检结果' },
        node_test_data: {
          notify: { delivery: { code: 'stale-test', result: false } },
        },
      },
    };
    const finishedDebug = {
      id: 'debug-evidence-1',
      status: 'SUCCEEDED',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      trigger_id: 'trigger_form',
      permission: ['View'],
      workflow_name: formWorkflow.name,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(formWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).endsWith('/executions/debug-evidence-1/')) return Promise.resolve(finishedDebug);
      if (String(url).endsWith('/executions/debug-evidence-1/nodes/')) {
        return Promise.resolve({
          nodes: [{ reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'SUCCESS', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null }],
          default_node_reference: 'notify',
        });
      }
      if (String(url).includes('/executions/debug-evidence-1/nodes/notify')) {
        return Promise.resolve({
          node: { reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification', parent_reference: null, branch_label: null, depth: 0, state: 'SUCCESS', state_counts: {}, instance_count: 1, actionable_interaction_ids: [], latest_finished_at: null },
          instances: [],
          execution_info: {},
          inputs: { title: '正式通知标题', body: '正式通知正文' },
          outputs: { delivery: { code: 'delivered', result: true, message: 'success' } },
          artifacts: [],
          error: null,
        });
      }
      return Promise.resolve([]);
    });
    mocks.post.mockResolvedValue(finishedDebug);

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));
    const debugDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    fireEvent.click(within(debugDialog!).getByRole('button', { name: '开始调试' }));
    expect(await screen.findByRole('button', { name: /调试详情/ })).not.toBeNull();
    expect(await screen.findByRole('button', { name: /重新调试/ })).not.toBeNull();
    await closeTopDialog();

    const atom = await waitFor(() => {
      const button = document.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]');
      expect(button).not.toBeNull();
      return button!;
    });
    fireEvent.doubleClick(atom);

    const output = await screen.findByRole('region', { name: '节点输出' });
    const input = screen.getByRole('region', { name: '节点输入' });
    expect(within(input).queryByText('本次调试')).toBeNull();
    expect(within(input).queryByText('本次输入')).toBeNull();
    expect(within(output).queryByText('本次调试')).toBeNull();
    await waitFor(() => expect(within(output).getByText('上次测试')).not.toBeNull());
    fireEvent.click(within(output).getByText('JSON'));
    await waitFor(() => {
      const json = within(output).getByRole('textbox', { name: 'code-editor-json' }) as HTMLTextAreaElement;
      expect(json.value).toContain('delivered');
      expect(json.value).not.toContain('stale-test');
    });
  });

  it('调试画布对 SKIPPED 节点不打成功角标，SUCCESS 仍显示成功', async () => {
    const formWorkflow = {
      ...workflow,
      definition: {
        ...workflow.definition,
        tasks: [
          { name: 'bklite_notification', taskReferenceName: 'notify', type: 'SIMPLE', inputParameters: { notification_type: 'EMAIL', channel_id: 1, recipients: ['1'], title: '巡检完成', body: '完成' } },
          { name: 'bklite_http_request', taskReferenceName: 'http', type: 'SIMPLE', inputParameters: { method: 'GET', url: 'https://example.com' } },
        ],
      },
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form', name: '人工表单', trigger_type: 'FORM',
          input_schema: { type: 'object', properties: {}, required: [] }, config: {},
        }],
        return_nodes: [],
        edges: [
          { id: 'from-form', source: 'trigger_form', target: 'notify' },
          { id: 'notify-http', source: 'notify', target: 'http' },
        ],
        node_titles: { notify: '发送巡检结果', http: 'HTTP 请求' },
      },
    };
    const finishedDebug = {
      id: 'debug-skip-badge-1',
      status: 'TERMINATED',
      mode: 'DEBUG',
      trigger_type: 'FORM',
      trigger_id: 'trigger_form',
      permission: ['View', 'Execute'],
      workflow_name: formWorkflow.name,
    };
    const successNode = {
      reference: 'notify', name: '发送巡检结果', task_type: 'SIMPLE', task_name: 'bklite_notification',
      parent_reference: null, branch_label: null, depth: 0, state: 'SUCCESS', state_counts: {}, instance_count: 1,
      actionable_interaction_ids: [], latest_finished_at: null,
    };
    const skippedNode = {
      reference: 'http', name: 'HTTP 请求', task_type: 'SIMPLE', task_name: 'bklite_http_request',
      parent_reference: null, branch_label: null, depth: 0, state: 'SKIPPED', state_counts: {}, instance_count: 1,
      actionable_interaction_ids: [], latest_finished_at: null,
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(formWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (String(url).endsWith('/executions/debug-skip-badge-1/')) return Promise.resolve(finishedDebug);
      if (String(url).endsWith('/executions/debug-skip-badge-1/nodes/')) {
        return Promise.resolve({ nodes: [successNode, skippedNode], default_node_reference: 'notify' });
      }
      if (String(url).includes('/executions/debug-skip-badge-1/nodes/notify')) {
        return Promise.resolve({
          node: successNode, instances: [], execution_info: {}, inputs: {}, outputs: {}, artifacts: [], error: null,
        });
      }
      if (String(url).includes('/executions/debug-skip-badge-1/nodes/http')) {
        return Promise.resolve({
          node: skippedNode, instances: [], execution_info: {}, inputs: {}, outputs: {}, artifacts: [], error: null,
        });
      }
      return Promise.resolve([]);
    });
    mocks.post.mockResolvedValue(finishedDebug);

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    fireEvent.click(await screen.findByRole('button', { name: /调试流程/ }));
    const debugDialog = (await screen.findByText('调试当前草稿')).closest<HTMLElement>('.ant-modal-content');
    fireEvent.click(within(debugDialog!).getByRole('button', { name: '开始调试' }));
    await waitFor(() => expect(screen.getByLabelText('节点执行成功')).not.toBeNull());
    expect(screen.getAllByLabelText('节点执行成功')).toHaveLength(1);
    expect(screen.queryByLabelText('节点执行失败')).toBeNull();
    expect(screen.queryByLabelText('节点执行中')).toBeNull();
    const skippedAtom = document.querySelector<HTMLElement>('[data-workflow-node="atom"] button[aria-label="HTTP 请求"]')?.closest('.react-flow__node');
    expect(skippedAtom?.querySelector('[aria-label="节点执行成功"]')).toBeNull();
  });

  it('从加号添加的节点与源节点同高', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    const addNext = await waitFor(() => {
      const button = container.querySelector<HTMLButtonElement>('button[aria-label="从此节点添加下一步"]');
      expect(button).not.toBeNull();
      return button!;
    });
    fireEvent.click(addNext);
    fireEvent.click(await screen.findByRole('button', { name: /HTTP 请求/ }));

    await screen.findByDisplayValue('HTTP 请求');
    const titles = [...container.querySelectorAll<HTMLElement>('[data-workflow-node-title]')];
    const sourceNode = titles.find((item) => item.textContent === '发送巡检结果')?.closest<HTMLElement>('.react-flow__node');
    const addedNode = titles.find((item) => item.textContent === 'HTTP 请求')?.closest<HTMLElement>('.react-flow__node');
    expect(sourceNode?.style.transform).toBe('translate(260px,260px)');
    expect(addedNode?.style.transform).toBe('translate(500px,260px)');
  });

  it('内置流程双击原子和标题打开配置，空白画布仍可双击缩放', async () => {
    const httpWorkflow = {
      ...workflow,
      is_builtin: true,
      current_version: 1,
      enabled: true,
      has_draft: false,
      definition: {
        ...workflow.definition,
        tasks: [{
          name: 'bklite_http_request',
          taskReferenceName: 'request_status',
          type: 'SIMPLE',
          inputParameters: { method: 'GET', url: 'https://example.com/health', query: {}, headers: {}, timeout: 30 },
        }],
      },
      canvas_metadata: { node_titles: { request_status: '检查服务状态' } },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(httpWorkflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      return Promise.resolve([]);
    });
    const view = render(<App><WorkflowOrchestrationConsole workflowId={1} mode="view" /></App>);
    const { container } = view;

    const node = await waitFor(() => {
      const button = container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="检查服务状态"]');
      expect(button).not.toBeNull();
      return button!;
    });
    const wrapper = node.closest('.react-flow__node');
    expect(wrapper?.classList.contains('nopan')).toBe(true);
    expect(container.querySelector('.react-flow__pane')?.classList.contains('nopan')).toBe(false);

    const title = container.querySelector<HTMLElement>('[data-workflow-node="atom"] [data-workflow-node-title]');
    expect(title?.textContent).toBe('检查服务状态');
    expect(title?.classList.contains('nopan')).toBe(true);
    fireEvent.click(node);
    expect(screen.queryByRole('button', { name: '执行记录' })).toBeNull();
    expect(screen.queryByRole('button', { name: /版本/ })).toBeNull();
    expect(screen.queryByText(/已启用/)).toBeNull();
    expect(screen.queryByText('发布版本不受草稿修改影响')).toBeNull();
    expect(screen.queryByText('调试输出')).toBeNull();
    expect(screen.queryByText('运行后可查看执行详情')).toBeNull();
    expect(screen.queryByRole('button', { name: '配置' })).toBeNull();
    expect(screen.getByRole('button', { name: '查看原子详情' })).not.toBeNull();
    expect(container.querySelector('.react-flow__handle.connectablestart')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '返回' }));
    expect(mocks.push).toHaveBeenCalledWith('/workflow/workflows');
    expect(screen.queryByText('离开并丢失未保存修改？')).toBeNull();

    fireEvent.doubleClick(title!);
    const nameFromTitle = await screen.findByDisplayValue('检查服务状态');
    expect(nameFromTitle.hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('请求参数')).not.toBeNull();
    view.unmount();

    const again = render(<App><WorkflowOrchestrationConsole workflowId={1} mode="view" /></App>);
    const square = await waitFor(() => {
      const button = again.container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="检查服务状态"]');
      expect(button).not.toBeNull();
      return button!;
    });
    fireEvent.doubleClick(square);
    const nameFromSquare = await screen.findByDisplayValue('检查服务状态');
    expect(nameFromSquare.hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('请求参数')).not.toBeNull();
    again.unmount();
  });

  it('单击节点只选中，双击节点才打开业务配置窗口', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    const triggerLabel = await screen.findByText('表单触发器');
    const trigger = triggerLabel.closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button[aria-label="表单触发器"]');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.click(trigger);
    expect(screen.queryByRole('dialog')).toBeNull();

    const selectedTrigger = container.querySelector<HTMLButtonElement>('[data-workflow-node="trigger"] button[aria-label="表单触发器"]');
    expect(selectedTrigger).not.toBeNull();
    if (!selectedTrigger) return;
    fireEvent.doubleClick(selectedTrigger);
    expect(await screen.findByRole('region', { name: '节点参数' })).not.toBeNull();
    expect(screen.queryByRole('region', { name: '节点输入' })).toBeNull();
    expect(screen.getByRole('region', { name: '节点输出' })).not.toBeNull();
  });

  it('节点参数修改立即写入前端草稿，关闭弹窗后仍然保留', async () => {
    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);

    const triggerLabel = await screen.findByText('表单触发器');
    const trigger = triggerLabel.closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button[aria-label="表单触发器"]');
    expect(trigger).not.toBeNull();
    if (!trigger) return;

    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('button', { name: '配置' }));
    const nameInput = await screen.findByDisplayValue('表单触发器');
    fireEvent.change(nameInput, { target: { value: '临时名称' } });
    expect((await screen.findAllByText('临时名称')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /完\s*成/ })).toBeNull();
    expect(screen.queryByText(/刷新前未保存内容会丢失/)).toBeNull();
    await closeTopDialog();

    const reopenedTrigger = container.querySelector<HTMLButtonElement>('[data-workflow-node="trigger"] button[aria-label="临时名称"]');
    expect(reopenedTrigger).not.toBeNull();
    if (!reopenedTrigger) return;
    fireEvent.click(reopenedTrigger);
    fireEvent.click(await screen.findByRole('button', { name: '配置' }));
    expect(await screen.findByDisplayValue('临时名称')).not.toBeNull();
    fireEvent.change(screen.getByDisplayValue('临时名称'), { target: { value: '已暂存名称' } });
    await closeTopDialog();

    expect(mocks.patch).not.toHaveBeenCalled();
    expect(mocks.post).not.toHaveBeenCalled();
    const savedTriggerLabels = await screen.findAllByText('已暂存名称');
    const savedTrigger = savedTriggerLabels
      .map(label => label.closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button[aria-label="已暂存名称"]'))
      .find(Boolean);
    expect(savedTrigger).not.toBeNull();
    if (!savedTrigger) return;
    fireEvent.click(savedTrigger);
    fireEvent.click(await screen.findByRole('button', { name: '配置' }));
    expect(await screen.findByDisplayValue('已暂存名称')).not.toBeNull();
    expect(screen.queryByText(/刷新前未保存内容会丢失/)).toBeNull();
  });

  it('保存和加载同一原子的组织共享配置模板，加载后直接回填前端草稿', async () => {
    const template = {
      id: 9,
      name: '常用邮件通知',
      atom_key: 'bklite_notification',
      parameters: {
        notification_type: 'EMAIL',
        channel_id: 1,
        recipients: ['ops'],
        title: '模板标题',
        body: '模板内容',
        __node_title: '模板节点名称',
      },
      organization_id: 1,
      created_by: 'admin',
      updated_by: 'admin',
      created_at: '2026-09-20T01:00:00Z',
      updated_at: '2026-09-20T01:00:00Z',
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(workflow);
      if (url.includes('/workflows/atoms/')) return Promise.resolve(atoms);
      if (url.includes('/atom-config-templates/')) return Promise.resolve({ count: 1, items: [template] });
      return Promise.resolve([]);
    });
    mocks.post.mockImplementation((url: string, payload: Record<string, unknown>) => {
      if (url === '/workflow/api/atom-config-templates/') return Promise.resolve({ ...template, ...payload });
      return Promise.resolve({});
    });

    const { container } = render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    await waitFor(() => expect(container.querySelector('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]')).not.toBeNull());
    fireEvent.doubleClick(container.querySelector<HTMLButtonElement>('[data-workflow-node="atom"] button[aria-label="发送巡检结果"]')!);
    expect(await screen.findByDisplayValue('发送巡检结果')).not.toBeNull();

    fireEvent.click(await screen.findByRole('button', { name: /配置模板/ }));
    expect(await screen.findByLabelText('模板名称')).not.toBeNull();
    const saveDialog = screen.getAllByRole('dialog').at(-1)!;
    fireEvent.change(within(saveDialog).getByLabelText('模板名称'), { target: { value: '常用邮件通知' } });
    fireEvent.click(within(saveDialog).getByRole('button', { name: /保\s*存/ }));

    await waitFor(() => expect(mocks.post).toHaveBeenCalledWith(
      '/workflow/api/atom-config-templates/',
      expect.objectContaining({
        name: '常用邮件通知',
        atom_key: 'bklite_notification',
        parameters: expect.objectContaining({
          title: '巡检完成',
          body: '完成',
          __node_title: '发送巡检结果',
        }),
      }),
    ));

    fireEvent.click(screen.getByRole('button', { name: /加载模板/ }));
    expect(await screen.findByPlaceholderText('搜索配置模板')).not.toBeNull();
    await waitFor(() => expect(mocks.get).toHaveBeenCalledWith(
      expect.stringMatching(/\/atom-config-templates\/\?.*atom_key=bklite_notification.*page=1.*page_size=10/),
    ));
    const loadDialog = screen.getAllByRole('dialog').at(-1)!;
    expect(within(loadDialog).queryByRole('alert')).toBeNull();
    const templateRow = within(loadDialog).getByText('常用邮件通知').closest('tr');
    expect(templateRow).not.toBeNull();
    expect(within(templateRow!).getByRole('button', { name: '选用' })).not.toBeNull();
    expect(within(templateRow!).getByRole('button', { name: '修改' })).not.toBeNull();
    expect(within(templateRow!).getByRole('button', { name: '删除' })).not.toBeNull();
    fireEvent.click(within(templateRow!).getByRole('button', { name: '选用' }));

    expect(await screen.findByDisplayValue('模板标题')).not.toBeNull();
    expect(screen.getByDisplayValue('模板内容')).not.toBeNull();
    expect(screen.getByDisplayValue('模板节点名称')).not.toBeNull();
    expect(mocks.patch).not.toHaveBeenCalled();
  });

  it('单选和多选字段按 Enter 生成选项 Tag', async () => {
    const workflowWithOptions = {
      ...workflow,
      canvas_metadata: {
        trigger_nodes: [{
          id: 'trigger_form',
          name: '表单触发器',
          trigger_type: 'FORM',
          input_schema: {
            type: 'object',
            properties: {
              os: { type: 'string', title: '操作系统', 'x-widget': 'select', enum: [] },
              regions: { type: 'array', title: '地域', 'x-widget': 'multiselect', items: { type: 'string', enum: [] } },
            },
            required: [],
            additionalProperties: false,
          },
          config: {},
        }],
      },
    };
    mocks.get.mockImplementation((url: string) => {
      if (url.endsWith('/workflows/1/')) return Promise.resolve(workflowWithOptions);
      if (url.includes('/workflows/atoms/')) return Promise.resolve([]);
      return Promise.resolve([]);
    });

    render(<App><WorkflowOrchestrationConsole workflowId={1} /></App>);
    const triggerLabel = await screen.findByText('表单触发器');
    const trigger = triggerLabel.closest('[data-workflow-node]')?.querySelector<HTMLButtonElement>('button[aria-label="表单触发器"]');
    expect(trigger).not.toBeNull();
    if (!trigger) return;
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('button', { name: '配置' }));

    const optionLabels = await screen.findAllByText('选项');
    expect(optionLabels).toHaveLength(2);
    const optionInputs = optionLabels
      .map((label) => label.closest('.ant-form-item')?.querySelector<HTMLInputElement>('input'))
      .filter((item): item is HTMLInputElement => Boolean(item));
    expect(optionInputs).toHaveLength(2);
    expect(optionLabels[0].closest('.ant-form-item')?.querySelector('[aria-label="question-circle"]')).not.toBeNull();
    expect(optionLabels[0].closest('.ant-form-item')?.querySelector('.ant-form-item-extra')).toBeNull();

    fireEvent.change(optionInputs[0], { target: { value: 'Linux' } });
    fireEvent.keyDown(optionInputs[0], { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });
    const outputPanel = screen.getByRole('region', { name: '节点输出' });
    fireEvent.click(within(outputPanel).getByText('JSON'));
    await waitFor(() => {
      const schemaText = (within(outputPanel).getByRole('textbox', { name: 'code-editor-json' }) as HTMLTextAreaElement).value;
      expect(JSON.parse(schemaText)).toMatchObject({ properties: { os: { enum: ['Linux'] } } });
    });
    const currentMultiSelectInput = optionLabels[1].closest('.ant-form-item')?.querySelector<HTMLInputElement>('input');
    expect(currentMultiSelectInput).not.toBeNull();
    if (!currentMultiSelectInput) return;
    fireEvent.change(currentMultiSelectInput, { target: { value: 'Guangzhou' } });
    fireEvent.keyDown(currentMultiSelectInput, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });

    await waitFor(() => {
      const schemaText = (within(outputPanel).getByRole('textbox', { name: 'code-editor-json' }) as HTMLTextAreaElement).value;
      expect(JSON.parse(schemaText)).toMatchObject({
        properties: {
          os: { enum: ['Linux'] },
          regions: { items: { enum: ['Guangzhou'] } },
        },
      });
    });
  });

});
