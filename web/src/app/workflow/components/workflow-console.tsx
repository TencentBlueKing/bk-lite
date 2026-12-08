'use client';

import { ArrowLeftOutlined, CloseOutlined, CopyOutlined, FileSearchOutlined, HistoryOutlined, PlayCircleOutlined, PlusOutlined, SaveOutlined, SendOutlined, TeamOutlined, UploadOutlined, UserOutlined } from '@ant-design/icons';
import { applyEdgeChanges, Background, BackgroundVariant, ReactFlow, type Connection, type Edge, type EdgeChange, type Node, useEdgesState, useNodesState } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { Alert, App, Button, Descriptions, Drawer, Empty, Form, Input, InputNumber, Popconfirm, Select, Space, Spin, Tag, Timeline, Typography, Upload } from 'antd';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';

import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import OperateModal from '@/components/operate-modal';
import { useUserInfoContext } from '@/context/userInfo';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import useApiClient, { HandledRequestError } from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import { WorkflowCanvasEdge } from './workflow-canvas-edge';
import { defaultNodeInputValues, SchemaNodeField, SchemaNodeForm } from './schema-node-form';
import { WorkflowCanvasNode, type InteractiveWorkflowNodeData, type WorkflowCanvasNodeTestState, type WorkflowNodeAction } from './workflow-canvas-node';
import { WorkflowCanvasActionRail, WorkflowCanvasControls, WorkflowCanvasEmptyState, WorkflowNodeInspector, WorkflowNodePickerPanel, type WorkflowPickerGroup } from './workflow-editor-surface';
import { AtomIcon } from './atom-icon';
import { FormSchemaEditor } from './form-schema-editor';
import { DocumentRenderForm } from './document-render-form';
import { FileSampleLinks } from './file-sample-links';
import { FileDistributeForm } from './file-distribute-form';
import { JobExecuteForm } from './job-execute-form';
import { JobTargetSelectionDialog } from './job-target-selection-dialog';
import type { JsonValueInputHandle } from './json-value-input';
import { WORKFLOW_OVERLAY_MODAL_Z_INDEX } from './workflow-launch-dialog';
import { normalizeScheduleConfig, ScheduleTriggerEditor, type SchedulePreview } from './schedule-trigger-editor';
import { WebhookTriggerPanel, type WebhookTestSession } from './webhook-trigger-panel';
import { missingRequiredFields } from './workflow-schema-form';
import { defaultTriggerRuntimeInputs, WorkflowTriggerRuntimeForm } from './workflow-trigger-runtime-form';
import { OPSPILOT_ATOM_KEYS, OpsPilotAtomForm } from './opspilot-atom-form';
import { ExecutionDetailDrawer } from './execution-detail-drawer';
import { approvalDecisionReference, configureApprovalTask } from '../lib/approval-dsl';
import { localizeAtom } from '../lib/atom-localization';
import { BUILTIN_SAMPLE_TEMPLATE_URLS } from '../lib/sample-templates';
import { buildWorkflowFlow, commonTriggerInputSchema, expandApprovalCanvasEdges, flattenTasks, implicitCanvasEdges, positionBesideSource, projectApprovalCanvasEdges, workflowTriggerNodes, type WorkflowCanvasMetadata, type WorkflowReturnNode, type WorkflowTriggerNode } from '../lib/canvas-dsl';
import { configureConditionTask, type ConditionConfiguration, type ConditionOperator } from '../lib/condition-dsl';
import { layoutWorkflowCanvas } from '../lib/canvas-layout';
import { buildDataReferenceOptions, buildWorkflowOutputReferenceOptions, dataReferencePreview, resolveNodeTestInputs, resolveTriggerGroupLabel, type DataReferenceOption } from '../lib/data-references';
import { executionOrganizationText } from '../lib/organization-display';
import { jobTargetOperatingSystems } from '../lib/job-target-operating-systems';
import { buildNodeTestInputContract, materializeNodeTestInputs } from '../lib/node-test-input-contract';
import type { AtomCatalogItem, ConductorDefinition, ConductorTask, ExecutionNodeDetail, ExecutionNodeState, ExecutionNodesResponse, ExecutionRecord, JsonSchema, PaginatedResponse, WorkflowRecord, WorkflowTriggerType, WorkflowVersionRecord } from '../lib/types';
import { useAutoRequest, useRequestCoordinator } from '../lib/use-request-coordinator';
import { buildNatsAlertEnvelopeSchema } from '../lib/nats-trigger-schema';
import { createUnsavedWorkflowDraft } from '../lib/workflow-draft';
import { WorkflowPermission, type WorkflowPermissionArea } from './workflow-permission';
import { AtomConfigTemplateActions } from './atom-config-template-actions';
import { WorkflowNodeTitleField } from './workflow-node-title-field';

const API = '/workflow/api';
const EMPTY_TARGET_REFERENCES: string[] = [];
const nodeTypes = { workflowCanvas: WorkflowCanvasNode };
const edgeTypes = { workflowCanvas: WorkflowCanvasEdge };
const connectionLineStyle = { stroke: 'var(--color-border-3)', strokeWidth: 2 };
const TERMINAL_EXECUTION_STATUSES = new Set(['SUCCEEDED', 'FAILED', 'TIMED_OUT', 'TERMINATED']);
const ACTIVE_DEBUG_STATUSES = new Set(['QUEUED', 'RUNNING', 'WAITING_APPROVAL', 'TERMINATING', 'UNKNOWN']);

function canvasTestStateFromExecutionNode(state: ExecutionNodeState): WorkflowCanvasNodeTestState {
  if (state === 'RUNNING' || state === 'WAITING' || state === 'ACTIONABLE') return 'running';
  if (state === 'FAILED' || state === 'TIMED_OUT') return 'failed';
  // SKIPPED（分支未走 / 终止收口）不打角标，避免误标成功或与跳过混淆。
  if (state === 'SUCCESS' || state === 'WARNING') return 'success';
  return 'idle';
}

function isUserVisibleDebugNode(node: { task_type: string; task_name: string }): boolean {
  return node.task_type !== 'END' && !(node.task_type === 'SWITCH' && node.task_name === 'approval_decision');
}
const CONDITION_OPERATOR_DEFAULTS: Record<ConditionOperator, string> = {
  EQ: '等于', NEQ: '不等于', GT: '大于', GTE: '大于等于', LT: '小于', LTE: '小于等于', CONTAINS: '包含',
  NOT_CONTAINS: '不包含', STARTS_WITH: '开头是', ENDS_WITH: '结尾是',
};
function buildScheduleOutputSchema(t: (key: string, defaultMessage?: string) => string): JsonSchema {
  return {
    type: 'object',
    properties: {
      triggered_at: { type: 'string', title: t('workflowOrchestration.editor.scheduleOutputTriggeredAt', '触发时间') },
      scheduled_at: { type: 'string', title: t('workflowOrchestration.editor.scheduleOutputScheduledAt', '计划时间') },
      timezone: { type: 'string', title: t('workflowOrchestration.editor.scheduleOutputTimezone', '生效时区') },
      schedule: { type: 'array', title: t('workflowOrchestration.editor.scheduleOutputRules', '调度规则'), items: { type: 'string' } },
      test: { type: 'boolean', title: t('workflowOrchestration.editor.scheduleOutputIsTest', '是否测试') },
    },
    required: ['triggered_at', 'scheduled_at', 'timezone', 'schedule', 'test'],
    additionalProperties: false,
  };
}
function buildWebhookInputSchema(t: (key: string, defaultMessage?: string) => string): JsonSchema {
  return {
    type: 'object',
    properties: {
      body: {
        type: 'object',
        title: t('workflowOrchestration.editor.webhookRequestBody', '请求正文'),
        properties: {},
        additionalProperties: true,
      },
    },
    required: ['body'],
    additionalProperties: false,
  };
}

function webhookBodyFields(schema: JsonSchema | undefined): JsonSchema {
  const body = schema?.properties?.body;
  return {
    type: 'object',
    properties: body?.properties || {},
    required: Array.isArray(body?.required) ? body.required.filter((key): key is string => typeof key === 'string') : [],
    additionalProperties: false,
  };
}

function withWebhookBodyFields(schema: JsonSchema | undefined, bodyFields: JsonSchema): JsonSchema {
  return {
    type: 'object',
    properties: {
      body: {
        type: 'object',
        title: schema?.properties?.body?.title || '请求正文',
        properties: bodyFields.properties || {},
        required: bodyFields.required || [],
        additionalProperties: true,
      },
    },
    required: ['body'],
    additionalProperties: false,
  };
}

interface NatsTestSession {
  token: string;
  subject: string;
  timeout_seconds: number;
}

interface NatsTestResult {
  event: Record<string, unknown>;
  inputs: Record<string, unknown>;
}

interface ReportTemplateReference {
  kind: 'uploaded';
  name: string;
  format: 'docx' | 'xlsx';
  size: number;
  placeholders: string[];
  token: string;
}

interface DocumentTestTemplateEcho {
  name: string;
  format: string;
  size?: number;
  placeholders: string[];
}

interface DocumentTestTemplateState {
  echo: DocumentTestTemplateEcho;
  uploaded?: ReportTemplateReference;
  snapshot?: Record<string, unknown>;
}

function asUploadedReportTemplate(value: unknown): ReportTemplateReference | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  const item = value as Record<string, unknown>;
  if (item.kind !== 'uploaded') return undefined;
  const format = String(item.format || '').toLowerCase();
  if (format !== 'docx' && format !== 'xlsx') return undefined;
  const token = String(item.token || '');
  if (!token) return undefined;
  return {
    kind: 'uploaded',
    name: String(item.name || `template.${format}`),
    format,
    size: typeof item.size === 'number' ? item.size : 0,
    placeholders: Array.isArray(item.placeholders) ? item.placeholders.map(String) : [],
    token,
  };
}

function asDocumentTestTemplateState(inputs: Record<string, unknown>): DocumentTestTemplateState | undefined {
  const uploaded = asUploadedReportTemplate(inputs.template);
  if (uploaded) {
    return {
      echo: {
        name: uploaded.name,
        format: uploaded.format,
        size: uploaded.size,
        placeholders: uploaded.placeholders,
      },
      uploaded,
    };
  }
  const snapshot = inputs.template_snapshot;
  if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) return undefined;
  const frozen = snapshot as Record<string, unknown>;
  const format = String(frozen.format || '').toLowerCase();
  if (format !== 'docx' && format !== 'xlsx') return undefined;
  const prefix = String(frozen.filename_prefix || 'report').trim() || 'report';
  return {
    echo: {
      name: `${prefix}.${format}`,
      format,
      size: typeof frozen.size === 'number' ? frozen.size : undefined,
      placeholders: [],
    },
    snapshot: frozen,
  };
}

function asDocumentTestDataObject(value: unknown): Record<string, unknown> | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  return value as Record<string, unknown>;
}

function conditionOperators(type: string | undefined, t: (id: string, defaultMessage?: string) => string) {
  const operators = Object.entries(CONDITION_OPERATOR_DEFAULTS).map(([value, label]) => ({ value: value as ConditionOperator, label: t(`workflowOrchestration.editor.operator.${value}`, label) }));
  if (type === 'integer' || type === 'number') return operators.filter((item) => ['EQ', 'NEQ', 'GT', 'GTE', 'LT', 'LTE'].includes(item.value));
  if (type === 'string') return operators.filter((item) => ['EQ', 'NEQ', 'CONTAINS', 'NOT_CONTAINS', 'STARTS_WITH', 'ENDS_WITH'].includes(item.value));
  if (type === 'array') return operators.filter((item) => ['EQ', 'NEQ', 'CONTAINS', 'NOT_CONTAINS'].includes(item.value));
  return operators.filter((item) => ['EQ', 'NEQ'].includes(item.value));
}

function notificationRecipientLabels(value: unknown, schema?: JsonSchema): string[] | null {
  if (!Array.isArray(value)) return null;
  const items = schema?.properties?.recipients?.items;
  const labels = items?.['x-enum-labels'] || {};
  const usernameToLabel = new Map(
    Object.entries(items?.['x-enum-usernames'] || {}).map(([id, username]) => [String(username), labels[id] || String(username)]),
  );
  return value.map((item) => {
    const raw = String(item);
    return labels[raw] || usernameToLabel.get(raw) || raw;
  });
}

function uniqueId(prefix: string, used: Set<string>) {
  let value = prefix;
  let suffix = 2;
  while (used.has(value)) value = `${prefix}_${suffix++}`;
  return value;
}

function updateTask(tasks: ConductorTask[], reference: string, patch: (task: ConductorTask) => ConductorTask): ConductorTask[] {
  return tasks.map((task) => ({
    ...(task.taskReferenceName === reference ? patch(task) : task),
    ...(task.forkTasks ? { forkTasks: task.forkTasks.map((branch) => updateTask(branch, reference, patch)) } : {}),
    ...(task.decisionCases ? { decisionCases: Object.fromEntries(Object.entries(task.decisionCases).map(([key, branch]) => [key, updateTask(branch, reference, patch)])) } : {}),
    ...(task.defaultCase ? { defaultCase: updateTask(task.defaultCase, reference, patch) } : {}),
  }));
}

function ConditionEditor({
  value,
  references,
  readOnly,
  nodeTitle,
  onChange,
  onNodeTitleChange,
}: {
  value: ConditionConfiguration;
  references: DataReferenceOption[];
  readOnly: boolean;
  nodeTitle: string;
  onChange: (value: ConditionConfiguration) => void;
  onNodeTitleChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const patchRule = (index: number, patch: Partial<ConditionConfiguration['rules'][number]>) => onChange({
    ...value,
    rules: value.rules.map((rule, ruleIndex) => ruleIndex === index ? { ...rule, ...patch } : rule),
  });
  return <Form className="flex flex-col gap-5" layout="vertical">
    <WorkflowNodeTitleField value={nodeTitle} disabled={readOnly} onChange={onNodeTitleChange} />
    <Alert
      type="info"
      showIcon
      message={t('workflowOrchestration.editor.structuredConditionHint', '条件由结构化规则生成 Conductor SWITCH，不接受自由表达式')}
      description={t('workflowOrchestration.editor.conditionBooleanBranchHint', '多条规则按「满足全部 / 满足任意」合成一个判断结果，画布只提供「满足」和「不满足」两条出口，不会按条件条数拆成多路分支。')}
    />
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.ruleRelation', '规则关系')}><Select disabled={readOnly} value={value.logic} options={[{ value: 'ALL', label: t('workflowOrchestration.editor.matchAll', '满足全部') }, { value: 'ANY', label: t('workflowOrchestration.editor.matchAny', '满足任意一条') }]} onChange={(logic) => onChange({ ...value, logic })} /></Form.Item>
    <div className="flex flex-col gap-3">{value.rules.map((rule, index) => {
      const leftReference = references.find((item) => item.value === rule.left);
      const operators = conditionOperators(leftReference?.type, t);
      const compatibleRightReferences = references.filter((item) => item.type === leftReference?.type || (leftReference?.type === 'number' && item.type === 'integer'));
      return <section key={index} className="rounded-lg border border-[var(--color-border-1)] p-3">
      <Select showSearch optionFilterProp="label" disabled={readOnly} className="w-full" placeholder={t('workflowOrchestration.editor.selectLeftField', '选择左值字段')} value={rule.left || undefined} options={references.map((item) => ({ value: item.value, label: item.label }))} onChange={(left) => {
        const nextType = references.find((item) => item.value === left)?.type;
        const nextOperator = conditionOperators(nextType, t).some((item) => item.value === rule.operator) ? rule.operator : 'EQ';
        patchRule(index, { left, operator: nextOperator, right: '' });
      }} />
      <div className="mt-2 grid grid-cols-2 gap-2">
        <Select disabled={readOnly} value={rule.operator} options={operators} onChange={(operator) => patchRule(index, { operator })} />
        <Select disabled={readOnly} value={rule.rightKind} options={[{ value: 'literal', label: t('workflowOrchestration.editor.literal', '固定值') }, { value: 'reference', label: t('workflowOrchestration.editor.fieldReference', '字段引用') }]} onChange={(rightKind) => patchRule(index, { rightKind, right: '' })} />
      </div>
      <div className="mt-2">{rule.rightKind === 'reference'
        ? <Select showSearch optionFilterProp="label" disabled={readOnly} className="w-full" placeholder={t('workflowOrchestration.editor.selectRightField', '选择同类型右值字段')} value={String(rule.right || '') || undefined} options={compatibleRightReferences.map((item) => ({ value: item.value, label: item.label }))} onChange={(right) => patchRule(index, { right })} />
        : leftReference?.type === 'number' || leftReference?.type === 'integer'
          ? <InputNumber disabled={readOnly} className="w-full" placeholder={t('workflowOrchestration.editor.enterNumber', '输入数值')} value={typeof rule.right === 'number' ? rule.right : null} onChange={(right) => patchRule(index, { right })} />
          : leftReference?.type === 'boolean'
            ? <Select disabled={readOnly} className="w-full" value={typeof rule.right === 'boolean' ? rule.right : undefined} options={[{ value: true, label: t('common.yes', '是') }, { value: false, label: t('common.no', '否') }]} onChange={(right) => patchRule(index, { right })} />
            : <Input disabled={readOnly} placeholder={t('workflowOrchestration.editor.enterLiteral', '输入固定值')} value={String(rule.right ?? '')} onChange={(event) => patchRule(index, { right: event.target.value })} />}</div>
      {!readOnly && value.rules.length > 1 ? <WorkflowPermission operation="Edit"><Button className="mt-2 px-0!" type="link" danger size="small" onClick={() => onChange({ ...value, rules: value.rules.filter((_, ruleIndex) => ruleIndex !== index) })}>{t('workflowOrchestration.editor.deleteCondition', '删除条件')}</Button></WorkflowPermission> : null}
    </section>;
    })}</div>
    {!readOnly && value.rules.length < 10 ? <WorkflowPermission operation="Edit" className="block"><Button block icon={<PlusOutlined />} onClick={() => onChange({ ...value, rules: [...value.rules, { left: '${system.execution_id}', operator: 'EQ', rightKind: 'literal', right: '' }] })}>{t('workflowOrchestration.editor.addCondition', '添加条件')}</Button></WorkflowPermission> : null}
  </Form>;
}

export function WorkflowOrchestrationConsole({ workflowId, initialName, mode = 'edit', listHref = '/workflow/workflows', permissionArea = 'workflows' }: { workflowId: number | null; initialName?: string; mode?: 'view' | 'edit'; listHref?: string; permissionArea?: WorkflowPermissionArea }) {
  const router = useRouter();
  const { message, modal } = App.useApp();
  const { get, patch, post } = useApiClient();
  const { t } = useTranslation();
  const { username, selectedGroup, flatGroups } = useUserInfoContext();
  const debugIdentityId = useId();
  const defaultTeamId = selectedGroup?.id ? Number(selectedGroup.id) : undefined;
  const scheduleOutputSchema = useMemo(() => buildScheduleOutputSchema(t), [t]);
  const webhookInputSchema = useMemo(() => buildWebhookInputSchema(t), [t]);
  const { convertToLocalizedTime } = useLocalizedTime();
  const effectiveInitialName = initialName || t('workflowOrchestration.editor.newWorkflow', '新建流程');
  const [workflow, setWorkflow] = useState<WorkflowRecord>();
  const readOnly = mode === 'view' || Boolean(workflow?.is_builtin) || (workflow?.permission !== undefined && !workflow.permission.includes('Operate'));
  const [definition, setDefinition] = useState<ConductorDefinition>();
  const [metadata, setMetadata] = useState<WorkflowCanvasMetadata>({});
  const [atoms, setAtoms] = useState<AtomCatalogItem[]>([]);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<InteractiveWorkflowNodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [atomDetail, setAtomDetail] = useState<AtomCatalogItem>();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pendingSource, setPendingSource] = useState<{ id: string; handle?: string }>();
  const [query, setQuery] = useState('');
  const [versions, setVersions] = useState<WorkflowVersionRecord[]>([]);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [debugOpen, setDebugOpen] = useState(false);
  const [debugStarting, setDebugStarting] = useState(false);
  const debugStartInFlight = useRef(false);
  const draftConfirmationOpen = useRef(false);
  const [debugTriggerId, setDebugTriggerId] = useState('');
  const [debugInputs, setDebugInputs] = useState<Record<string, unknown>>({});
  const [debugExecution, setDebugExecution] = useState<ExecutionRecord>();
  const [debugDrawerOpen, setDebugDrawerOpen] = useState(false);
  const [debugNodeStates, setDebugNodeStates] = useState<Record<string, WorkflowCanvasNodeTestState>>({});
  const [nodeTestOpen, setNodeTestOpen] = useState(false);
  const [nodeTestBusy, setNodeTestBusy] = useState(false);
  const [nodeTestError, setNodeTestError] = useState('');
  const [nodeTestReference, setNodeTestReference] = useState('');
  const [nodeTestTriggerId, setNodeTestTriggerId] = useState('');
  const [nodeTestInputs, setNodeTestInputs] = useState<Record<string, unknown>>({});
  const [documentTestTemplate, setDocumentTestTemplate] = useState<DocumentTestTemplateState>();
  const [documentTestData, setDocumentTestData] = useState<unknown>();
  const [documentTemplateUploading, setDocumentTemplateUploading] = useState(false);
  const [natsTestSession, setNatsTestSession] = useState<NatsTestSession>();
  const [natsTestBusy, setNatsTestBusy] = useState(false);
  const [natsTestError, setNatsTestError] = useState('');
  const natsTestAbort = useRef<AbortController | undefined>(undefined);
  const [webhookTestSession, setWebhookTestSession] = useState<WebhookTestSession>();
  const [webhookTestBusy, setWebhookTestBusy] = useState(false);
  const [webhookTestError, setWebhookTestError] = useState('');
  const webhookTestAbort = useRef<AbortController | undefined>(undefined);
  const [jobTargetSelectorOpen, setJobTargetSelectorOpen] = useState(false);
  const [jobTargetSelectorPurpose, setJobTargetSelectorPurpose] = useState<'params' | 'test'>('params');
  const [jobTestTargetsField, setJobTestTargetsField] = useState('');
  const [jobTargetRecords, setJobTargetRecords] = useState<Record<string, import('../lib/types').NodeTarget>>({});
  const [schedulePreview, setSchedulePreview] = useState<SchedulePreview>();
  const [schedulePreviewBusy, setSchedulePreviewBusy] = useState(false);
  const [schedulePreviewError, setSchedulePreviewError] = useState('');
  const [issues, setIssues] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [pendingAction, setPendingAction] = useState<'save' | 'publish' | null>(null);
  const [dirty, setDirty] = useState(false);
  const requestCoordinator = useRequestCoordinator(setLoading);
  const versionsRequestCoordinator = useRequestCoordinator(setVersionsLoading);
  const triggerLabels: Record<WorkflowTriggerType, string> = {
    FORM: t('workflowOrchestration.editor.formTrigger', '表单触发器'),
    SCHEDULE: t('workflowOrchestration.editor.scheduleTrigger', '定时触发器'),
    WEBHOOK: t('workflowOrchestration.editor.webhookTrigger', 'Webhook 触发器'),
    NATS: t('workflowOrchestration.editor.natsTrigger', '事件触发器（NATS）'),
  };
  const returnLabels: Record<WorkflowReturnNode['return_type'], string> = {
    WEBHOOK: t('workflowOrchestration.editor.webhookResponse', 'Webhook 响应'),
  };

  const rebuild = useCallback((nextDefinition: ConductorDefinition, nextMetadata: WorkflowCanvasMetadata, catalog: AtomCatalogItem[]) => {
    const localizedCatalog = catalog.map((item) => localizeAtom(item, t));
    const labels = Object.fromEntries(localizedCatalog.map((item) => [item.key, item.name]));
    const categories = Object.fromEntries(localizedCatalog.map((item) => [item.key, item.category]));
    const flow = buildWorkflowFlow(nextDefinition, nextMetadata, labels, categories);
    setNodes(flow.nodes);
    setEdges(flow.edges);
  }, [setEdges, setNodes, t]);

  const load = useCallback(async () => {
    const ticket = requestCoordinator.begin({ visible: true });
    if (!ticket) return;
    try {
      if (workflowId === null) {
        const catalog = await get<AtomCatalogItem[]>(`${API}/workflows/atoms/`, { signal: ticket.signal });
        if (!requestCoordinator.shouldApply(ticket)) return;
        const draft = createUnsavedWorkflowDraft(effectiveInitialName, {
          riskSummary: t('workflowOrchestration.editor.blankWorkflowRisk', '空白流程，尚未添加节点。'),
        });
        setWorkflow(draft.workflow); setDefinition(draft.definition); setMetadata(draft.metadata); setAtoms(catalog || []);
        rebuild(draft.definition, draft.metadata, catalog || []);
        return;
      }
      const [record, catalog] = await Promise.all([
        get<WorkflowRecord>(`${API}/workflows/${workflowId}/`, { signal: ticket.signal }),
        get<AtomCatalogItem[]>(`${API}/workflows/atoms/`, { signal: ticket.signal }),
      ]);
      if (!requestCoordinator.shouldApply(ticket)) return;
      const rawMetadata = record.canvas_metadata as WorkflowCanvasMetadata;
      const nextMetadata: WorkflowCanvasMetadata = rawMetadata.trigger_nodes
        ? rawMetadata
        : { ...rawMetadata, trigger_nodes: workflowTriggerNodes(rawMetadata), return_nodes: rawMetadata.return_nodes || [] };
      setWorkflow(record); setDefinition(record.definition); setMetadata(nextMetadata); setAtoms(catalog || []);
      rebuild(record.definition, nextMetadata, catalog || []);
    } catch {
      if (requestCoordinator.shouldApply(ticket)) {
        setWorkflow(undefined);
        setDefinition(undefined);
        setAtoms([]);
      }
    } finally { requestCoordinator.finish(ticket); }
  }, [effectiveInitialName, get, rebuild, requestCoordinator, t, workflowId]);

  useAutoRequest(`workflow-editor:${workflowId ?? `new:${effectiveInitialName}`}`, load);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const tasks = useMemo(() => flattenTasks(definition?.tasks || []), [definition]);
  const selectedTask = tasks.find((task) => task.taskReferenceName === selectedId);
  const selectedTrigger = workflowTriggerNodes(metadata).find((item) => item.id === selectedId);
  const selectedReturn = (metadata.return_nodes || []).find((item) => item.id === selectedId);
  const localizedAtoms = useMemo(() => atoms.map((item) => localizeAtom(item, t)), [atoms, t]);
  const selectedAtom = localizedAtoms.find((item) => item.key === selectedTask?.name);
  const isOpsPilotStyleAtom = Boolean(selectedTask?.type === 'SIMPLE' && OPSPILOT_ATOM_KEYS.has(selectedTask.name));
  const referenceLabels = useMemo(() => ({
    triggerInput: t('workflowOrchestration.editor.triggerInput', '触发输入'),
    systemContext: t('workflowOrchestration.editor.systemContext', '运行信息'),
    allOutputs: t('workflowOrchestration.editor.allOutputs', '全部输出'),
    systemFields: {
      execution_id: t('workflowOrchestration.editor.systemField.execution_id', '执行号'),
      workflow_id: t('workflowOrchestration.editor.systemField.workflow_id', '流程'),
      workflow_version: t('workflowOrchestration.editor.systemField.workflow_version', '流程版本'),
      organization_id: t('workflowOrchestration.editor.systemField.organization_id', '组织'),
      trigger_id: t('workflowOrchestration.editor.systemField.trigger_id', '触发器'),
      trigger_type: t('workflowOrchestration.editor.systemField.trigger_type', '触发类型'),
      actor_id: t('workflowOrchestration.editor.systemField.actor_id', '发起人标识'),
      actor_name: t('workflowOrchestration.editor.systemField.actor_name', '发起人'),
      started_at: t('workflowOrchestration.editor.systemField.started_at', '开始时间'),
      trace_id: t('workflowOrchestration.editor.systemField.trace_id', '追踪号'),
    },
  }), [t]);
  const visibleEdges = useMemo(() => (definition ? buildWorkflowFlow(definition, metadata).edges : []), [definition, metadata]);
  const triggerGroupLabel = useMemo(() => resolveTriggerGroupLabel(
    selectedTask?.taskReferenceName || '',
    workflowTriggerNodes(metadata).map((item) => ({ id: item.id, name: item.name })),
    visibleEdges,
    referenceLabels.triggerInput,
  ), [metadata, referenceLabels.triggerInput, selectedTask?.taskReferenceName, visibleEdges]);
  const references = useMemo(() => selectedTask && definition ? buildDataReferenceOptions(definition, selectedTask.taskReferenceName, localizedAtoms, commonTriggerInputSchema(metadata), referenceLabels, visibleEdges, metadata.node_titles, triggerGroupLabel) : [], [definition, localizedAtoms, metadata, referenceLabels, selectedTask, triggerGroupLabel, visibleEdges]);
  const inspectorTriggers = useMemo(() => workflowTriggerNodes(metadata), [metadata]);
  const inspectorTestTrigger = inspectorTriggers.find((item) => item.id === nodeTestTriggerId) || inspectorTriggers.find((item) => item.trigger_type === 'FORM') || inspectorTriggers[0];
  const nodeTestInputContract = useMemo(() => buildNodeTestInputContract(
    selectedTask, selectedAtom?.input_schema, inspectorTestTrigger?.input_schema, references,
  ), [inspectorTestTrigger, references, selectedAtom?.input_schema, selectedTask]);
  const jobParameterFields = nodeTestInputContract.jobParameters?.triggerFields;
  const jobParameterJsonEditors = useRef(new Map<string, JsonValueInputHandle>());
  const registerJobParameterJsonEditor = (key: string, editor: JsonValueInputHandle | null) => {
    if (editor) jobParameterJsonEditors.current.set(key, editor);
    else jobParameterJsonEditors.current.delete(key);
  };
  const jobHostOperatingSystems = useMemo(() => jobTargetOperatingSystems({
    targets: selectedTask?.inputParameters?.targets,
    triggers: workflowTriggerNodes(metadata),
  }), [metadata, selectedTask]);
  const inspectorTestData = metadata.node_test_data || {};
  const inspectorTestInputs = inspectorTestTrigger && inspectorTestData[inspectorTestTrigger.id] && typeof inspectorTestData[inspectorTestTrigger.id] === 'object' && !Array.isArray(inspectorTestData[inspectorTestTrigger.id])
    ? inspectorTestData[inspectorTestTrigger.id] as Record<string, unknown>
    : {};
  const inspectorReferences = useMemo(() => references.map((item) => ({
    key: item.value,
    label: item.label,
    value: item.value,
    type: item.type,
    source: item.sourceLabel || item.source,
    sourceKey: item.sourceReference || item.source,
    displayName: item.displayName || item.path || item.label,
    jsonPath: item.jsonPath || item.path,
    path: item.path,
    preview: dataReferencePreview(item, inspectorTestInputs, inspectorTestData),
  })), [inspectorTestData, inspectorTestInputs, references]);
  const returnReferences = useMemo(() => definition ? buildWorkflowOutputReferenceOptions(definition, localizedAtoms, { allOutputs: referenceLabels.allOutputs }, metadata.node_titles) : [], [definition, localizedAtoms, metadata.node_titles, referenceLabels.allOutputs]);
  const selectedCondition = selectedTask?.type === 'SWITCH' && selectedTask.name === 'condition'
    ? metadata.condition_nodes?.[selectedTask.taskReferenceName] || { logic: 'ALL' as const, rules: [{ left: '${system.execution_id}', operator: 'EQ' as const, rightKind: 'literal' as const, right: '' }] }
    : undefined;
  const visibleAtoms = localizedAtoms.filter((item) => !query.trim() || `${item.name} ${item.description || ''} ${item.key} ${item.category}`.toLowerCase().includes(query.trim().toLowerCase()));
  const selectedScheduleConfigKey = selectedTrigger?.trigger_type === 'SCHEDULE'
    ? JSON.stringify(normalizeScheduleConfig(selectedTrigger.config))
    : '';
  const selectedScheduleId = selectedTrigger?.trigger_type === 'SCHEDULE' ? selectedTrigger.id : '';

  useEffect(() => {
    if (!inspectorOpen || !selectedScheduleId || !selectedScheduleConfigKey) {
      setSchedulePreview(undefined);
      setSchedulePreviewError('');
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setSchedulePreviewBusy(true);
      setSchedulePreviewError('');
      try {
        const result = await post<SchedulePreview>(`${API}/triggers/schedule-preview/`, {
          config: JSON.parse(selectedScheduleConfigKey),
          count: 6,
        });
        if (!cancelled) setSchedulePreview(result);
      } catch (error) {
        if (!cancelled) {
          setSchedulePreview(undefined);
          setSchedulePreviewError(error instanceof Error ? error.message : t('workflowOrchestration.editor.schedulePreviewFailed', '无法计算下次执行时间'));
        }
      } finally {
        if (!cancelled) setSchedulePreviewBusy(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [inspectorOpen, post, selectedScheduleConfigKey, selectedScheduleId]);

  const snapshotMetadata = useCallback((): WorkflowCanvasMetadata => {
    const visibleEdges = edges.map(({ id, source, target, sourceHandle, targetHandle }) => ({ id, source, target, sourceHandle, targetHandle }));
    return {
      ...metadata,
      ...(metadata.trigger_nodes && {
        trigger_nodes: metadata.trigger_nodes.map((trigger) => {
          if (trigger.trigger_type !== 'SCHEDULE') return trigger;
          const config = { ...trigger.config };
          delete config.execution_username;
          config.execution_team_id ??= defaultTeamId;
          return { ...trigger, config };
        }),
      }),
      positions: Object.fromEntries(nodes.map((node) => [node.id, node.position])),
      edges: definition ? expandApprovalCanvasEdges(definition, visibleEdges) : visibleEdges,
    };
  }, [defaultTeamId, definition, edges, metadata, nodes]);

  const closeInspector = () => {
    natsTestAbort.current?.abort();
    natsTestAbort.current = undefined;
    setNatsTestBusy(false);
    setNatsTestSession(undefined);
    setNatsTestError('');
    webhookTestAbort.current?.abort();
    webhookTestAbort.current = undefined;
    setWebhookTestBusy(false);
    setWebhookTestSession(undefined);
    setWebhookTestError('');
    setInspectorOpen(false);
  };

  const commit = (nextDefinition: ConductorDefinition, nextMetadata = metadata) => {
    setDefinition(nextDefinition); setMetadata(nextMetadata); setDirty(true); rebuild(nextDefinition, nextMetadata, atoms);
  };

  const changeMetadata = (next: WorkflowCanvasMetadata) => {
    setMetadata(next); setDirty(true); if (definition) rebuild(definition, next, atoms);
  };

  const addNodeToCanvas = (target: string, nextDefinition: ConductorDefinition, nextMetadata: WorkflowCanvasMetadata) => {
    const projectedEdges = projectApprovalCanvasEdges(nextDefinition, nextMetadata.edges || []);
    const stagedVisibleEdges = pendingSource
      ? [
        ...projectedEdges.filter((edge) => !(pendingSource.handle && edge.source === pendingSource.id && (edge.sourceHandle || undefined) === pendingSource.handle)),
        { id: `${pendingSource.id}-${target}-${Date.now()}`, source: pendingSource.id, sourceHandle: pendingSource.handle, target },
      ]
      : projectedEdges.length ? projectedEdges : implicitCanvasEdges(nextDefinition, nextMetadata);
    const sourcePosition = pendingSource ? nodes.find((node) => node.id === pendingSource.id)?.position : undefined;
    const stagedMetadata = {
      ...nextMetadata,
      edges: expandApprovalCanvasEdges(nextDefinition, stagedVisibleEdges),
      ...(sourcePosition ? { positions: { ...(nextMetadata.positions || {}), [target]: positionBesideSource(sourcePosition) } } : {}),
    };
    commit(nextDefinition, stagedMetadata);
    setPendingSource(undefined);
    setSelectedId(target);
    setPickerOpen(false);
    setInspectorOpen(true);
  };

  const addAtom = (atom: AtomCatalogItem) => {
    if (!definition) return;
    const reference = uniqueId(atom.key.replace(/^bklite_/, '').replace(/[^a-z0-9_]/gi, '_'), new Set(tasks.map((item) => item.taskReferenceName)));
    const next = { ...definition, tasks: [...definition.tasks, { name: atom.key, taskReferenceName: reference, type: 'SIMPLE' as const, inputParameters: defaultNodeInputValues(atom.input_schema, atom.ui_schema) }] };
    const current = snapshotMetadata();
    addNodeToCanvas(reference, next, {
      ...current,
      node_titles: { ...(current.node_titles || {}), [reference]: atom.name },
    });
  };

  const addControl = (type: 'SWITCH' | 'HUMAN') => {
    if (!definition) return;
    const used = new Set(tasks.map((item) => item.taskReferenceName));
    let created: ConductorTask[] = [];
    if (type === 'HUMAN') {
      const approvalReference = uniqueId('approval', used);
      used.add(approvalReference);
      created = [
        { name: 'manual_approval', taskReferenceName: approvalReference, type: 'HUMAN', inputParameters: { interactionType: 'APPROVAL', title: t('workflowOrchestration.editor.humanApproval', '人工审批'), description: '', candidates: ['admin'], publicContext: {} } },
        {
          name: 'approval_decision', taskReferenceName: uniqueId(`${approvalReference}_decision`, used), type: 'SWITCH',
          inputParameters: { decision: `\${${approvalReference}.output.approved}` }, evaluatorType: 'value-param', expression: 'decision',
          decisionCases: { true: [], false: [] }, defaultCase: [],
        },
      ];
    }
    if (type === 'SWITCH') created = [{ name: 'condition', taskReferenceName: uniqueId('condition', used), type: 'SWITCH', decisionCases: { true: [], false: [] }, defaultCase: [] }];
    let next: ConductorDefinition = { ...definition, tasks: [...definition.tasks, ...created] };
    let nextMetadata = snapshotMetadata();
    if (type === 'HUMAN') {
      nextMetadata = {
        ...nextMetadata,
        node_titles: {
          ...(nextMetadata.node_titles || {}),
          [created[0].taskReferenceName]: t('workflowOrchestration.editor.humanApproval', '人工审批'),
        },
        edges: [
          ...(nextMetadata.edges || []),
          { id: `${created[0].taskReferenceName}-${created[1].taskReferenceName}`, source: created[0].taskReferenceName, target: created[1].taskReferenceName },
        ],
      };
    }
    if (type === 'SWITCH') {
      const config: ConditionConfiguration = { logic: 'ALL', rules: [{ left: '${system.execution_id}', operator: 'EQ', rightKind: 'literal', right: '' }] };
      next = configureConditionTask(next, created[0].taskReferenceName, config);
      nextMetadata = {
        ...nextMetadata,
        node_titles: {
          ...(nextMetadata.node_titles || {}),
          [created[0].taskReferenceName]: t('workflowOrchestration.editor.conditionBranch', '条件分支'),
        },
        condition_nodes: { ...(metadata.condition_nodes || {}), [created[0].taskReferenceName]: config },
      };
    }
    if (created[0]?.taskReferenceName) addNodeToCanvas(created[0].taskReferenceName, next, nextMetadata);
  };

  const addTrigger = (type: WorkflowTriggerType) => {
    if (!definition) return;
    const existing = workflowTriggerNodes(metadata);
    const id = uniqueId(`trigger_${type.toLowerCase()}`, new Set([...existing.map((item) => item.id), ...tasks.map((item) => item.taskReferenceName)]));
    const item: WorkflowTriggerNode = {
      id,
      name: triggerLabels[type],
      trigger_type: type,
      input_schema: type === 'NATS'
        ? buildNatsAlertEnvelopeSchema()
        : type === 'SCHEDULE'
          ? scheduleOutputSchema
          : type === 'WEBHOOK'
            ? webhookInputSchema
            : { type: 'object', properties: {}, required: [], additionalProperties: false },
      config: type === 'SCHEDULE' ? { frequency: 'daily', time: ['02:00'], execution_team_id: defaultTeamId } : type === 'WEBHOOK' ? { response_mode: 'IMMEDIATE' } : {},
    };
    addNodeToCanvas(id, definition, { ...snapshotMetadata(), trigger_nodes: [...existing, item] });
  };

  const addReturn = (type: WorkflowReturnNode['return_type']) => {
    if (!definition) return;
    const existing = metadata.return_nodes || [];
    const id = uniqueId(`return_${type.toLowerCase()}`, new Set([...existing.map((item) => item.id), ...tasks.map((item) => item.taskReferenceName)]));
    const item: WorkflowReturnNode = { id, name: returnLabels[type], return_type: type, config: { body: '' } };
    addNodeToCanvas(id, definition, { ...snapshotMetadata(), return_nodes: [...existing, item] });
  };

  const removeNode = (id: string) => {
    if (!definition) return;
    const trigger = workflowTriggerNodes(metadata).find((item) => item.id === id);
    const returnNode = (metadata.return_nodes || []).find((item) => item.id === id);
    if (trigger) {
      const triggers = workflowTriggerNodes(metadata);
      const current = snapshotMetadata();
      const nextTestData = { ...(current.node_test_data || {}) };
      const nextPositions = { ...(current.positions || {}) };
      delete nextTestData[id];
      delete nextPositions[id];
      const nextMetadata = {
        ...current,
        trigger_nodes: triggers.filter((item) => item.id !== id),
        edges: edges.filter((edge) => edge.source !== id && edge.target !== id),
        node_test_data: nextTestData,
        positions: nextPositions,
      };
      changeMetadata({ ...nextMetadata, input_schema: commonTriggerInputSchema(nextMetadata) });
    } else if (returnNode) {
      changeMetadata({ ...snapshotMetadata(), return_nodes: (metadata.return_nodes || []).filter((item) => item.id !== id), edges: edges.filter((edge) => edge.source !== id && edge.target !== id) });
    } else if (definition.tasks.some((item) => item.taskReferenceName === id)) {
      const decisionReference = approvalDecisionReference(definition.tasks, id);
      const removedReferences = new Set([id, ...(decisionReference ? [decisionReference] : [])]);
      const next = { ...definition, tasks: definition.tasks.filter((item) => !removedReferences.has(item.taskReferenceName)) };
      const current = snapshotMetadata();
      commit(next, {
        ...current,
        edges: (current.edges || []).filter((edge) => !removedReferences.has(edge.source) && !removedReferences.has(edge.target)),
      });
    } else message.warning(t('workflowOrchestration.editor.adjustNestedNode', '嵌套节点请在所属控制节点中调整'));
    setSelectedId(undefined); setInspectorOpen(false);
  };

  const changeTaskInputs = (value: Record<string, unknown>) => {
    if (readOnly || !definition || !selectedTask) return;
    setDefinition({ ...definition, tasks: updateTask(definition.tasks, selectedTask.taskReferenceName, (task) => ({ ...task, inputParameters: value })) });
    setDirty(true);
  };

  const changeTaskTitle = (value: string) => {
    if (readOnly || !selectedTask) return;
    const nodeTitles = { ...(metadata.node_titles || {}) };
    nodeTitles[selectedTask.taskReferenceName] = value;
    changeMetadata({ ...snapshotMetadata(), node_titles: nodeTitles });
  };

  const resolveEditableNodeTitle = (fallback: string) => {
    if (!selectedTask) return fallback;
    const titles = metadata.node_titles || {};
    if (Object.prototype.hasOwnProperty.call(titles, selectedTask.taskReferenceName)) {
      return titles[selectedTask.taskReferenceName] ?? '';
    }
    return fallback;
  };

  const cacheInspectorTestData = (key: string, value: unknown) => {
    setMetadata((current) => ({ ...current, node_test_data: { ...(current.node_test_data || {}), [key]: value } }));
    setDirty(true);
  };

  const cancelNatsTest = () => {
    natsTestAbort.current?.abort();
    natsTestAbort.current = undefined;
    setNatsTestBusy(false);
    setNatsTestSession(undefined);
    setNatsTestError('');
  };

  const startNatsTest = async (persistedWorkflowId = workflow?.id, trigger = selectedTrigger) => {
    if (!persistedWorkflowId || trigger?.trigger_type !== 'NATS') return;
    const nodeKey = trigger.id;
    natsTestAbort.current?.abort();
    const controller = new AbortController();
    natsTestAbort.current = controller;
    setNodeTestReference(nodeKey);
    setNatsTestBusy(true);
    setNatsTestError('');
    setNatsTestSession(undefined);
    try {
      const session = await post<NatsTestSession>(`${API}/triggers/nats-test-session/`, {
        workflow_id: persistedWorkflowId,
        node_key: nodeKey,
      });
      if (controller.signal.aborted) return;
      setNatsTestSession(session);
      const result = await post<NatsTestResult>(
        `${API}/triggers/nats-test-listen/`,
        { token: session.token },
        { signal: controller.signal, timeout: (session.timeout_seconds + 5) * 1000, suppressErrorNotification: true },
      );
      if (controller.signal.aborted) return;
      cacheInspectorTestData(nodeKey, result.inputs);
      message.success(t('workflowOrchestration.editor.natsEventCaptured', '已捕获 NATS 测试事件，payload 已回填到右侧'));
    } catch (error) {
      if (!controller.signal.aborted) setNatsTestError(error instanceof Error ? error.message : t('workflowOrchestration.editor.natsListenFailed', 'NATS 测试监听失败'));
    } finally {
      if (natsTestAbort.current === controller) natsTestAbort.current = undefined;
      if (!controller.signal.aborted) setNatsTestBusy(false);
    }
  };

  const cancelWebhookTest = () => {
    webhookTestAbort.current?.abort();
    webhookTestAbort.current = undefined;
    setWebhookTestBusy(false);
    setWebhookTestSession(undefined);
    setWebhookTestError('');
  };

  const startWebhookTest = async (persistedWorkflowId = workflow?.id, trigger = selectedTrigger) => {
    if (!persistedWorkflowId || trigger?.trigger_type !== 'WEBHOOK') return;
    const nodeKey = trigger.id;
    webhookTestAbort.current?.abort();
    const controller = new AbortController();
    webhookTestAbort.current = controller;
    setNodeTestReference(nodeKey);
    setWebhookTestBusy(true);
    setWebhookTestError('');
    setWebhookTestSession(undefined);
    try {
      const session = await post<WebhookTestSession>(`${API}/triggers/webhook-test-session/`, {
        workflow_id: persistedWorkflowId,
        node_key: nodeKey,
      });
      if (controller.signal.aborted) return;
      setWebhookTestSession(session);
      const result = await post<{ body: Record<string, unknown> }>(
        `${API}/triggers/webhook-test-listen/`,
        { token: session.token },
        { signal: controller.signal, timeout: (session.timeout_seconds + 5) * 1000, suppressErrorNotification: true },
      );
      if (controller.signal.aborted) return;
      cacheInspectorTestData(nodeKey, result);
      message.success(t('workflowOrchestration.editor.webhookRequestCaptured', '已捕获 Webhook 测试请求，请求正文已回填到右侧'));
    } catch (error) {
      if (!controller.signal.aborted) setWebhookTestError(error instanceof Error ? error.message : t('workflowOrchestration.editor.webhookListenFailed', 'Webhook 测试监听失败'));
    } finally {
      if (webhookTestAbort.current === controller) webhookTestAbort.current = undefined;
      if (!controller.signal.aborted) setWebhookTestBusy(false);
    }
  };

  const runScheduleTest = async (trigger = selectedTrigger) => {
    if (trigger?.trigger_type !== 'SCHEDULE') return;
    setNodeTestReference(trigger.id);
    setNodeTestBusy(true);
    setNodeTestError('');
    try {
      const result = await post<SchedulePreview>(`${API}/triggers/schedule-preview/`, {
        config: normalizeScheduleConfig(trigger.config),
        count: 6,
      });
      setSchedulePreview(result);
      cacheInspectorTestData(selectedTrigger.id, result.test_output);
      setSelectedId(trigger.id);
      setInspectorOpen(true);
      message.success(t('workflowOrchestration.editor.scheduleTestSucceeded', '已立即模拟一次定时触发，未创建正式调度'));
    } catch (error) {
      setNodeTestError(error instanceof Error ? error.message : t('workflowOrchestration.editor.scheduleTestFailed', '定时触发测试失败'));
    } finally {
      setNodeTestBusy(false);
    }
  };

  const runNodeTest = async (
    taskReference: string,
    triggerId: string,
    inputs: Record<string, unknown>,
    nodeInputsOverride?: Record<string, unknown>,
    persistedWorkflowId = workflow?.id,
  ) => {
    if (!persistedWorkflowId || !definition) return;
    const task = flattenTasks(definition.tasks).find((item) => item.taskReferenceName === taskReference);
    if (!task || task.type !== 'SIMPLE') return;
    const testData = { ...(metadata.node_test_data || {}), [triggerId]: inputs };
    const resolved = nodeInputsOverride
      ? { value: nodeInputsOverride, unresolved: [] }
      : resolveNodeTestInputs(task.inputParameters || {}, inputs, testData);
    if (resolved.unresolved.length) {
      const sources = resolved.unresolved.join('、');
      setNodeTestError(t('workflowOrchestration.editor.missingUpstreamTestData', '缺少上游测试数据：{sources}。请先测试对应上游节点。', { sources }));
      setNodeTestOpen(false);
      return;
    }
    setNodeTestBusy(true);
    setNodeTestError('');
    const cachedTrigger = metadata.node_test_data?.[triggerId];
    cacheInspectorTestData(triggerId, task.name === 'bklite_job_execute' && cachedTrigger && typeof cachedTrigger === 'object' && !Array.isArray(cachedTrigger)
      ? { ...cachedTrigger, ...inputs }
      : inputs);
    try {
      // 单步 / 配置内「执行节点」只回填 Inspector 输出，不进入全流程调试会话（不改底钮、不锁编辑、不刷画布态）。
      let execution = await post<ExecutionRecord>(`${API}/workflows/${persistedWorkflowId}/debug/`, {
        inputs,
        trigger_id: triggerId,
        task_reference: taskReference,
        node_inputs: resolved.value,
        confirmed: true,
        definition,
        canvas_metadata: metadata,
      });
      setNodeTestOpen(false);
      setSelectedId(taskReference);
      setInspectorOpen(true);
      for (let attempt = 0; attempt < 75 && !TERMINAL_EXECUTION_STATUSES.has(execution.status); attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 800));
        execution = await get<ExecutionRecord>(`${API}/executions/${execution.id}/`);
      }
      if (execution.status !== 'SUCCEEDED') {
        setNodeTestError(execution.error_message || t('workflowOrchestration.editor.nodeTestDidNotSucceed', '节点测试未成功完成'));
        return;
      }
      const output = Object.hasOwn(execution.output || {}, 'result') ? execution.output.result : execution.output;
      cacheInspectorTestData(taskReference, output);
      setInspectorOpen(true);
      message.success(t('workflowOrchestration.editor.nodeTestSucceeded', '节点测试完成，输出已回填到右侧'));
    } catch (error) {
      setNodeTestError(error instanceof Error ? error.message : t('workflowOrchestration.editor.nodeTestDidNotSucceed', '节点测试未成功完成'));
    } finally {
      setNodeTestBusy(false);
    }
  };

  const prepareNodeTest = (taskReference: string, persistedWorkflowId = workflow?.id) => {
    if (!persistedWorkflowId || !definition) return;
    const trigger = inspectorTestTrigger;
    const task = flattenTasks(definition.tasks).find((item) => item.taskReferenceName === taskReference) || selectedTask;
    setNodeTestReference(taskReference);
    setNodeTestTriggerId(trigger?.id || '');
    setNodeTestError('');
    const atom = localizedAtoms.find((item) => item.key === task?.name);
    const testContract = buildNodeTestInputContract(task, atom?.input_schema, trigger?.input_schema, references);
    const seededInputs = { ...defaultTriggerRuntimeInputs(testContract.schema), ...inspectorTestInputs };
    const targetsField = Object.entries(testContract.nodeOverrides).find(([, field]) => field === 'targets')?.[0] || '';
    setJobTestTargetsField(targetsField);
    if (
      targetsField
      && Array.isArray(task?.inputParameters?.targets)
      && task.inputParameters.targets.every((item) => typeof item === 'string')
    ) {
      const seededTargets = seededInputs[targetsField];
      // defaultTriggerRuntimeInputs seeds arrays as []; still prefer node-fixed hosts for confirm.
      if (!Array.isArray(seededTargets) || seededTargets.length === 0) {
        seededInputs[targetsField] = task.inputParameters.targets;
      }
    }
    setNodeTestInputs(seededInputs);
    if (task?.name === 'bklite_document_render') {
      const configured = {
        ...(task.inputParameters || {}),
        ...(selectedTask?.taskReferenceName === taskReference ? selectedTask.inputParameters : {}),
      };
      setDocumentTestTemplate(asDocumentTestTemplateState(configured));
      setDocumentTestData(configured.data);
      setNodeTestOpen(true);
      return;
    }
    if (task?.name === 'bklite_http_request') {
      void runNodeTest(taskReference, trigger?.id || '', inspectorTestInputs, undefined, persistedWorkflowId);
      return;
    }
    if (task?.name === 'bklite_notification') {
      const configuredRecipients = task.inputParameters?.recipients;
      const recipientLabels = notificationRecipientLabels(configuredRecipients, atom?.input_schema);
      const recipients = recipientLabels
        ? recipientLabels.join('、') || t('workflowOrchestration.editor.noRecipientsConfigured', '未配置')
        : typeof configuredRecipients === 'string' && configuredRecipients.trim()
          ? configuredRecipients
          : t('workflowOrchestration.editor.upstreamRecipients', '由上游数据决定');
      modal.confirm({
        title: t('workflowOrchestration.editor.sendRealTestNotification', '发送真实测试通知？'),
        content: <div className="flex flex-col gap-2 text-sm">
          <p className="m-0 text-[var(--color-text-2)]">{t('workflowOrchestration.editor.realNotificationWarning', '将调用当前组织的真实通知渠道，请确认渠道、接收人和内容均属于测试范围。')}</p>
          <div><span className="text-[var(--color-text-3)]">{t('workflowOrchestration.editor.notificationRecipients', '接收人')}：</span>{recipients}</div>
        </div>,
        okText: t('workflowOrchestration.editor.sendTestNotification', '发送测试通知'),
        cancelText: t('common.cancel', '取消'),
        onOk: () => runNodeTest(taskReference, trigger?.id || '', inspectorTestInputs, undefined, persistedWorkflowId),
      });
      return;
    }
    if (!Object.keys(testContract.schema.properties || {}).length && atom?.safety_level === 'READ_ONLY') {
      void runNodeTest(taskReference, trigger?.id || '', inspectorTestInputs, undefined, persistedWorkflowId);
      return;
    }
    setNodeTestOpen(true);
  };

  const prepareFormTriggerTest = (trigger: WorkflowTriggerNode) => {
    const cached = metadata.node_test_data?.[trigger.id];
    setNodeTestReference(trigger.id);
    setNodeTestTriggerId(trigger.id);
    setNodeTestInputs(cached && typeof cached === 'object' && !Array.isArray(cached)
      ? cached as Record<string, unknown>
      : defaultTriggerRuntimeInputs(trigger.input_schema));
    setNodeTestError('');
    setNodeTestOpen(true);
  };

  const runFormTriggerTest = (trigger: WorkflowTriggerNode) => {
    const missing = missingRequiredFields(trigger.input_schema, nodeTestInputs);
    if (missing.length) {
      message.warning(t('workflowOrchestration.form.completeRequired', '请完成必填字段：{fields}', {
        fields: missing.map((key) => trigger.input_schema.properties?.[key]?.title || key).join('、'),
      }));
      return;
    }
    cacheInspectorTestData(trigger.id, nodeTestInputs);
    setNodeTestOpen(false);
    setSelectedId(trigger.id);
    setInspectorOpen(true);
    message.success(t('workflowOrchestration.editor.formTriggerTestReady', '表单输入已回填，可继续测试下游节点'));
  };

  const uploadDocumentTestTemplate = async (file: File) => {
    if (!workflow?.id) {
      message.error(t('workflowOrchestration.editor.saveBeforeNodeTest', '请先保存流程草稿，再执行当前节点'));
      return;
    }
    const extension = file.name.toLowerCase().split('.').pop();
    if (!extension || !['docx', 'xlsx'].includes(extension)) {
      message.error(t('workflowOrchestration.editor.invalidReportTemplateType', '仅支持 .docx 或 .xlsx 模板'));
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      message.error(t('workflowOrchestration.editor.reportTemplateTooLarge', '模板文件不能超过 5 MiB'));
      return;
    }
    setDocumentTemplateUploading(true);
    try {
      const body = new FormData();
      body.append('file', file);
      const uploaded = await post<ReportTemplateReference>(`${API}/workflows/${workflow.id}/report-template-test-upload/`, body, { headers: { 'Content-Type': 'multipart/form-data' } });
      setDocumentTestTemplate({
        echo: {
          name: uploaded.name,
          format: uploaded.format,
          size: uploaded.size,
          placeholders: uploaded.placeholders,
        },
        uploaded,
      });
      message.success(t('workflowOrchestration.editor.reportTemplateReady', '测试模板已上传并完成占位符检查'));
    } finally {
      setDocumentTemplateUploading(false);
    }
  };

  const runDocumentNodeTest = () => {
    if (!inspectorTestTrigger || !definition) return;
    if (!documentTestTemplate?.uploaded && !documentTestTemplate?.snapshot) {
      message.error(t('workflowOrchestration.editor.uploadTemplateBeforeTest', '请先上传 Word 或 Excel 测试模板'));
      return;
    }
    if (documentTestData === undefined || documentTestData === null || documentTestData === '') {
      message.error(t('workflowOrchestration.editor.testDocumentDataRequired', '请填写测试文档数据'));
      return;
    }
    const testData = { ...(metadata.node_test_data || {}), [inspectorTestTrigger.id]: nodeTestInputs };
    const resolved = resolveNodeTestInputs({ data: documentTestData }, nodeTestInputs, testData);
    if (resolved.unresolved.length) {
      setNodeTestError(t(
        'workflowOrchestration.editor.missingUpstreamTestData',
        '缺少上游测试数据：{sources}。请先测试对应上游节点。',
        { sources: resolved.unresolved.join('、') },
      ));
      return;
    }
    const data = asDocumentTestDataObject(resolved.value.data);
    if (!data) {
      message.error(t('workflowOrchestration.editor.testDocumentDataRequired', '请填写测试文档数据'));
      return;
    }
    const nodeInputs: Record<string, unknown> = { data };
    if (documentTestTemplate.uploaded) nodeInputs.template = documentTestTemplate.uploaded;
    else nodeInputs.template_snapshot = documentTestTemplate.snapshot;
    void runNodeTest(nodeTestReference, inspectorTestTrigger.id, nodeTestInputs, nodeInputs);
  };

  const runConfiguredNodeTest = () => {
    if (!selectedTask || !inspectorTestTrigger) return;
    const testInputs = { ...nodeTestInputs };
    for (const [key, editor] of jobParameterJsonEditors.current) {
      const result = editor.validate();
      if (!result.valid) return;
      testInputs[key] = result.value;
    }
    const missing = missingRequiredFields(nodeTestInputContract.schema, testInputs).filter(
      (key) => !jobParameterFields?.has(key) || testInputs[key] == null,
    );
    if (missing.length) {
      message.warning(t('workflowOrchestration.form.completeRequired', '请完成必填字段：{fields}', {
        fields: missing.map((key) => nodeTestInputContract.schema.properties?.[key]?.title || key).join('、'),
      }));
      return;
    }
    const materialized = materializeNodeTestInputs(
      nodeTestInputContract,
      selectedTask.inputParameters || {},
      testInputs,
      inspectorTestData,
      selectedAtom?.input_schema,
    );
    if (materialized.unresolved.length) {
      setNodeTestError(t('workflowOrchestration.editor.missingUpstreamTestData', '缺少上游测试数据：{sources}。请先测试对应上游节点。', { sources: materialized.unresolved.join('、') }));
      return;
    }
    void runNodeTest(
      nodeTestReference,
      inspectorTestTrigger.id,
      materialized.workflowInputs,
      materialized.nodeInputs,
    );
  };

  const changeTrigger = (patch: Partial<WorkflowTriggerNode>) => {
    if (readOnly || !selectedTrigger) return;
    const currentCanvas = snapshotMetadata();
    const triggers = workflowTriggerNodes(currentCanvas).map((item) => item.id === selectedTrigger.id ? { ...item, ...patch } : item);
    const nextMetadata = { ...currentCanvas, trigger_nodes: triggers };
    changeMetadata({ ...nextMetadata, input_schema: commonTriggerInputSchema(nextMetadata) });
  };

  const changeReturn = (patch: Partial<WorkflowReturnNode>) => {
    if (readOnly || !selectedReturn) return;
    const currentCanvas = snapshotMetadata();
    changeMetadata({ ...currentCanvas, return_nodes: (currentCanvas.return_nodes || []).map((item) => item.id === selectedReturn.id ? { ...item, ...patch } : item) });
  };

  const changeCondition = (config: ConditionConfiguration) => {
    if (readOnly || !definition || !selectedTask || selectedTask.type !== 'SWITCH') return;
    setDefinition(configureConditionTask(definition, selectedTask.taskReferenceName, config));
    setMetadata((current) => ({ ...current, condition_nodes: { ...(current.condition_nodes || {}), [selectedTask.taskReferenceName]: config } }));
    setDirty(true);
  };

  const changeApproval = (patch: Partial<{ title: string; description: string; candidates: string[]; publicContext: Record<string, string> }>) => {
    if (readOnly || !definition || !selectedTask || selectedTask.type !== 'HUMAN') return;
    const inputs = selectedTask.inputParameters || {};
    setDefinition(configureApprovalTask(definition, selectedTask.taskReferenceName, {
      title: patch.title ?? String(inputs.title || ''),
      description: patch.description ?? String(inputs.description || ''),
      candidates: patch.candidates ?? (inputs.candidates || []) as string[],
      publicContext: patch.publicContext ?? (inputs.publicContext || {}) as Record<string, string>,
    }));
    setDirty(true);
  };

  // 暂不展示工具栏「校验」；发布/调试已覆盖同一套服务端校验。改为 true 即可重新开放按钮。
  const showValidateButton = false;

  const validate = async () => {
    if (!workflow || !definition) return;
    if (!workflow.id) { message.info(t('workflowOrchestration.editor.saveBeforeValidate', '请先保存草稿再校验')); return; }
    try {
      await post(`${API}/workflows/${workflow.id}/validate/`, { definition, canvas_metadata: snapshotMetadata() });
      setIssues([]); message.success(t('workflowOrchestration.editor.validationPassed', '流程结构、节点配置、引用与类型校验通过'));
    } catch (error) { setIssues([error instanceof Error ? error.message : t('workflowOrchestration.editor.validationFailed', '流程校验未通过')]); }
  };

  const persistDraft = async ({ syncUrl = true }: { syncUrl?: boolean } = {}): Promise<WorkflowRecord | undefined> => {
    if (!workflow || !definition) return;
    const payload = { name: workflow.name.trim(), description: workflow.description, definition, canvas_metadata: snapshotMetadata() };
    const wasNew = !workflow.id;
    const saved = workflow.id
      ? await patch<WorkflowRecord>(`${API}/workflows/${workflow.id}/`, { ...payload, draft_revision: workflow.draft_revision })
      : await post<WorkflowRecord>(`${API}/workflows/`, { ...payload, starter: 'blank' });
    setWorkflow(saved); setDefinition(saved.definition); setMetadata(saved.canvas_metadata as WorkflowCanvasMetadata); setDirty(false);
    if (wasNew) {
      const nextUrl = `/workflow/workflows/${saved.id}?mode=edit`;
      // 测试前首次保存时避免 router.replace remount，以免冲掉已打开的原子配置抽屉。
      if (syncUrl) router.replace(nextUrl);
      else window.history.replaceState(window.history.state, '', nextUrl);
    }
    return saved;
  };

  const save = async () => {
    setPendingAction('save');
    try {
      const saved = await persistDraft();
      if (!saved) return;
      message.success(t('workflowOrchestration.editor.draftSaved', '草稿已保存'));
    } finally { setPendingAction(null); }
  };

  const withPersistedDraft = (continueAction: (workflowId: number) => void) => {
    if (workflow?.id) {
      continueAction(workflow.id);
      return;
    }
    if (draftConfirmationOpen.current) return;
    draftConfirmationOpen.current = true;
    modal.confirm({
      afterClose: () => { draftConfirmationOpen.current = false; },
      title: t('workflowOrchestration.editor.saveDraftBeforeTestTitle', '保存草稿后继续测试？'),
      content: t('workflowOrchestration.editor.saveDraftBeforeTestHint', '测试需要流程标识。确认后会先保存当前草稿，再继续本次操作。'),
      okText: t('workflowOrchestration.editor.saveAndContinueTest', '保存并继续'),
      cancelText: t('common.cancel', '取消'),
      onOk: async () => {
        setPendingAction('save');
        try {
          const saved = await persistDraft({ syncUrl: false });
          if (!saved) return;
          message.success(t('workflowOrchestration.editor.draftSavedForTest', '草稿已保存，请继续测试'));
          continueAction(saved.id);
        } finally {
          setPendingAction(null);
        }
      },
    });
  };

  const publish = async () => {
    if (!workflow || !definition) return;
    setPendingAction('publish');
    try {
      const canvasMetadata = snapshotMetadata();
      const persisted = workflow.id
        ? workflow
        : await post<WorkflowRecord>(`${API}/workflows/`, { name: workflow.name.trim(), description: workflow.description, definition, canvas_metadata: canvasMetadata, starter: 'blank' });
      const published = await post<WorkflowRecord>(
        `${API}/workflows/${persisted.id}/publish/`,
        { name: persisted.name, description: persisted.description, definition, canvas_metadata: canvasMetadata, draft_revision: persisted.draft_revision },
        { suppressErrorNotification: true },
      );
      setWorkflow(published); setDefinition(published.definition); setMetadata(published.canvas_metadata as WorkflowCanvasMetadata); setDirty(false);
      if (!workflow.id) router.replace(`/workflow/workflows/${published.id}?mode=edit`);
      message.success(t('workflowOrchestration.editor.publishedAndEnabled', 'v{version} 已发布并启用', { version: published.current_version }));
    } catch (error) {
      if (error instanceof HandledRequestError) {
        const hintByCode: Record<string, { id: string; defaultMessage: string }> = {
          DRAFT_REVISION_CONFLICT: {
            id: 'workflowOrchestration.editor.publishDraftConflictHint',
            defaultMessage: '草稿已被更新。请重新载入后再发布，避免覆盖他人修改。',
          },
          PUBLISH_VERSION_CONFLICT: {
            id: 'workflowOrchestration.editor.publishVersionConflictHint',
            defaultMessage: '版本号已被并发发布占用。请刷新后重试。',
          },
          ENGINE_DEFINITION_CONFLICT: {
            id: 'workflowOrchestration.editor.publishEngineConflictHint',
            defaultMessage: '远端定义与本次内容冲突。请刷新核对是否上次发布未完成落库，不要强行覆盖。',
          },
        };
        const hint = error.code ? hintByCode[error.code] : undefined;
        if (hint) {
          message.error(`${error.message} ${t(hint.id, hint.defaultMessage)}`);
        } else if (error.status === 503) {
          message.error(
            t(
              'workflowOrchestration.editor.publishUnavailableHint',
              '发布服务暂时不可用。请稍后重试；不要假定本地已发布成功。',
            ),
          );
        } else {
          message.error(error.message);
        }
      } else {
        message.error(error instanceof Error ? error.message : t('common.failed', '操作失败'));
      }
    } finally { setPendingAction(null); }
  };

  const buildScheduleDebugInputs = async (trigger: WorkflowTriggerNode) => {
    const result = await post<SchedulePreview>(`${API}/triggers/schedule-preview/`, {
      config: normalizeScheduleConfig(trigger.config || {}),
      count: 6,
    });
    return result.test_output;
  };

  const applyDebugNodeSummaries = useCallback((nodesSummary: ExecutionNodesResponse) => {
    const next: Record<string, WorkflowCanvasNodeTestState> = {};
    for (const node of nodesSummary.nodes) {
      if (!isUserVisibleDebugNode(node)) continue;
      const mapped = canvasTestStateFromExecutionNode(node.state);
      if (mapped !== 'idle') next[node.reference] = mapped;
    }
    setDebugNodeStates(next);
  }, []);

  const refreshDebugCanvas = useCallback(async (executionId: string) => {
    const [record, nodesSummary] = await Promise.all([
      get<ExecutionRecord>(`${API}/executions/${executionId}/`),
      get<ExecutionNodesResponse>(`${API}/executions/${executionId}/nodes/`),
    ]);
    setDebugExecution(record);
    applyDebugNodeSummaries(nodesSummary);
    return record;
  }, [applyDebugNodeSummaries, get]);

  const attachDebugSession = useCallback((execution: ExecutionRecord, options?: { openDrawer?: boolean }) => {
    setDebugExecution(execution);
    if (options?.openDrawer !== false) {
      setInspectorOpen(false);
      setDebugDrawerOpen(true);
    }
    void refreshDebugCanvas(execution.id).catch(() => undefined);
  }, [refreshDebugCanvas]);

  const debug = async (persistedWorkflowId = workflow?.id, trigger = debugTrigger) => {
    if (!persistedWorkflowId || !definition || !trigger || debugStartInFlight.current) return;
    let inputs = debugInputs;
    if (trigger.trigger_type !== 'SCHEDULE') {
      const missing = missingRequiredFields(trigger.input_schema, inputs);
      if (missing.length) {
        message.warning(t('workflowOrchestration.form.completeRequired', '请完成必填字段：{fields}', {
          fields: missing.map((key) => trigger.input_schema.properties?.[key]?.title || key).join('、'),
        }));
        return;
      }
    }

    debugStartInFlight.current = true;
    setDebugStarting(true);
    try {
      if (trigger.trigger_type === 'SCHEDULE') {
        inputs = await buildScheduleDebugInputs(trigger);
      }
      const execution = await post<ExecutionRecord>(`${API}/workflows/${persistedWorkflowId}/debug/`, {
        inputs,
        trigger_id: trigger.id,
        definition,
        canvas_metadata: snapshotMetadata(),
      });
      setDebugOpen(false);
      attachDebugSession(execution);
      message.success(t('workflowOrchestration.editor.debugStartedFromSnapshot', '已使用当前未保存快照启动调试'));
    } catch (error) {
      if (!(error instanceof HandledRequestError) || !error.status || error.status === 429) {
        message.error(error instanceof Error ? error.message : t('common.failed', '操作失败'));
      }
    } finally {
      debugStartInFlight.current = false;
      setDebugStarting(false);
    }
  };

  const openDebugDialog = () => {
    if (debugStartInFlight.current || debugOpen) return;
    const preferred = defaultDebugTrigger;
    if (!preferred) {
      message.warning(t('workflowOrchestration.editor.noTriggerForDebug', '请先添加触发器再调试流程'));
      return;
    }
    withPersistedDraft((savedWorkflowId) => {
      setDebugTriggerId(preferred.id);
      // 单一定时入口：与「执行节点」同手感，跳过调试表单直接开跑
      if (debugTriggers.length === 1 && preferred.trigger_type === 'SCHEDULE') {
        void debug(savedWorkflowId, preferred);
        return;
      }
      const cached = metadata.node_test_data?.[preferred.id];
      setDebugInputs(cached && typeof cached === 'object' && !Array.isArray(cached)
        ? cached as Record<string, unknown>
        : defaultTriggerRuntimeInputs(preferred.input_schema));
      setDebugOpen(true);
    });
  };

  // 不跨页探测未终态 DEBUG：离开再进仍显示「调试流程」，点击直接新开。
  const onDebugPrimaryClick = () => openDebugDialog();

  const openDebugDetails = () => {
    setInspectorOpen(false);
    setDebugDrawerOpen(true);
  };

  const debugSessionTerminal = Boolean(debugExecution && !ACTIVE_DEBUG_STATUSES.has(debugExecution.status));

  useEffect(() => {
    if (!debugExecution || !ACTIVE_DEBUG_STATUSES.has(debugExecution.status)) return;
    const executionId = debugExecution.id;
    const poll = () => {
      if (document.visibilityState !== 'visible') return;
      void refreshDebugCanvas(executionId).catch(() => undefined);
    };
    const timer = window.setInterval(poll, 5_000);
    return () => window.clearInterval(timer);
  }, [debugExecution, refreshDebugCanvas]);

  // 调试附着且打开原子配置时，静默拉取节点输出写入 node_test_data（与单步测试同路径）；不改左侧输入，不加 loading。
  useEffect(() => {
    const reference = selectedId;
    const executionId = debugExecution?.id;
    const isTaskNode = Boolean(reference && definition && flattenTasks(definition.tasks || []).some((task) => task.taskReferenceName === reference));
    if (!inspectorOpen || !executionId || !reference || !isTaskNode) return;
    let cancelled = false;
    void get<ExecutionNodeDetail>(`${API}/executions/${executionId}/nodes/${encodeURIComponent(reference)}/`)
      .then((detail) => {
        if (cancelled) return;
        const output = detail.outputs || {};
        const state = debugNodeStates[reference];
        const finished = state === 'success' || state === 'failed';
        const hasOutput = Boolean(output && typeof output === 'object' && !Array.isArray(output) && Object.keys(output).length);
        // 未完成且尚无输出时保留原 node_test_data，避免右侧被空对象刷掉
        if (!finished && !hasOutput) return;
        setMetadata((current) => ({
          ...current,
          node_test_data: { ...(current.node_test_data || {}), [reference]: output },
        }));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // debugNodeStates：画布轮询到节点完成后刷新右侧输出
  }, [debugExecution?.id, debugNodeStates, definition, get, inspectorOpen, selectedId]);

  const openVersions = async () => {
    if (!workflow?.id) return;
    setVersionsOpen(true);
    const ticket = versionsRequestCoordinator.begin({ visible: true });
    if (!ticket) return;
    try {
      const response = await get<PaginatedResponse<WorkflowVersionRecord>>(`${API}/workflows/${workflow.id}/versions/?page_size=100`, { signal: ticket.signal });
      if (versionsRequestCoordinator.shouldApply(ticket)) setVersions(response?.items || []);
    } catch {
      if (versionsRequestCoordinator.shouldApply(ticket)) setVersions([]);
    } finally {
      versionsRequestCoordinator.finish(ticket);
    }
  };

  const restoreVersion = async (version: number) => {
    if (!workflow) return;
    const restored = await post<WorkflowRecord>(`${API}/workflows/${workflow.id}/versions/${version}/restore-draft/`, { draft_revision: workflow.draft_revision });
    const nextMetadata = restored.canvas_metadata as WorkflowCanvasMetadata;
    setWorkflow(restored); setDefinition(restored.definition); setMetadata(nextMetadata);
    rebuild(restored.definition, nextMetadata, atoms); setDirty(false); setVersionsOpen(false);
    message.success(t('workflowOrchestration.editor.versionRestored', '已基于 v{version} 覆盖当前草稿，当前生产版本未改变', { version }));
  };

  const action = (kind: WorkflowNodeAction, id: string, sourceHandle?: string) => {
    setSelectedId(id);
    const editingBlocked = Boolean(debugExecution && ACTIVE_DEBUG_STATUSES.has(debugExecution.status));
    if (kind === 'configure') {
      setInspectorOpen(true);
      return;
    }
    if (kind === 'detail') {
      const task = flattenTasks(definition?.tasks || []).find((item) => item.taskReferenceName === id);
      const atom = localizedAtoms.find((item) => item.key === task?.name);
      if (!atom) {
        message.warning(t('workflowOrchestration.editor.atomDetailMissing', '未找到该原子的目录信息'));
        return;
      }
      setAtomDetail(atom);
      return;
    }
    if (editingBlocked) return;
    if (kind === 'add') {
      setPendingSource({ id, handle: sourceHandle });
      setInspectorOpen(false);
      setPickerOpen(true);
    }
    if (kind === 'test' && definition) {
      const trigger = workflowTriggerNodes(metadata).find((item) => item.id === id);
      if (trigger?.trigger_type === 'FORM') withPersistedDraft(() => prepareFormTriggerTest(trigger));
      else if (trigger?.trigger_type === 'SCHEDULE') void runScheduleTest(trigger);
      else if (trigger?.trigger_type === 'NATS') withPersistedDraft((savedWorkflowId) => void startNatsTest(savedWorkflowId, trigger));
      else if (trigger?.trigger_type === 'WEBHOOK') withPersistedDraft((savedWorkflowId) => void startWebhookTest(savedWorkflowId, trigger));
      else if (flattenTasks(definition.tasks).some((item) => item.taskReferenceName === id)) withPersistedDraft((savedWorkflowId) => prepareNodeTest(id, savedWorkflowId));
    }
    if (kind === 'delete') modal.confirm({ title: t('workflowOrchestration.editor.deleteNodeConfirm', '删除当前节点？'), content: t('workflowOrchestration.editor.deleteNodeHint', '与该节点相连的路径也会被删除。'), okText: t('common.delete', '删除'), okButtonProps: { danger: true }, onOk: () => removeNode(id) });
  };

  if (loading || !workflow || !definition) return <div className="flex h-full min-h-0 max-h-full items-center justify-center overflow-hidden"><Spin aria-label={t('workflowOrchestration.editor.loadingWorkflow', '加载流程')} /></div>;

  const selectedNode = nodes.find((item) => item.id === selectedId);
  const startDebugLabel = t('workflowOrchestration.editor.startDebug', '开始调试');
  const debugTriggers = workflowTriggerNodes(metadata);
  const defaultDebugTrigger = debugTriggers.find((item) => item.trigger_type === 'FORM') || debugTriggers[0];
  const debugTrigger = debugTriggers.find((item) => item.id === debugTriggerId) || defaultDebugTrigger;
  const identityTrigger = debugOpen ? debugTrigger : defaultDebugTrigger;
  const workflowTeamId = defaultTeamId != null && workflow.team?.includes(defaultTeamId)
    ? defaultTeamId : workflow.team?.[0] ?? defaultTeamId;
  const debugTeamId = identityTrigger?.trigger_type === 'SCHEDULE'
    ? normalizeScheduleConfig(identityTrigger.config).execution_team_id ?? defaultTeamId : workflowTeamId;
  const debugOrganization = executionOrganizationText(debugTeamId, flatGroups);
  const debugIdentity = identityTrigger && t('workflowOrchestration.editor.debugIdentity', '调试账号 {account} · 组织 {organization}', {
    account: username || '--',
    organization: debugOrganization,
  });
  const debugLocked = Boolean(debugExecution && ACTIVE_DEBUG_STATUSES.has(debugExecution.status));
  const formReadOnly = readOnly || debugLocked;
  const canvasEditable = !formReadOnly;
  const interactive = nodes.map((node) => ({
    ...node,
    // 调试锁编辑与查看模板一样需要 nopan，否则双击会被画布平移吞掉，打不开只读配置。
    className: formReadOnly ? 'nopan' : node.className,
    data: {
      ...node.data,
      readOnly: formReadOnly,
      locked: debugLocked,
      testState: debugNodeStates[node.id] || node.data.testState,
      onAction: action,
    },
  }));
  const removeEdge = (edgeId: string) => {
    if (!canvasEditable || !definition) return;
    const nextEdges = edges.filter((edge) => edge.id !== edgeId);
    setEdges(nextEdges);
    setMetadata((current) => ({
      ...current,
      edges: expandApprovalCanvasEdges(
        definition,
        nextEdges.map(({ id, source, target, sourceHandle, targetHandle }) => ({ id, source, target, sourceHandle, targetHandle })),
      ),
    }));
    setDirty(true);
  };
  const interactiveEdges = edges.map((edge) => {
    const sourceNode = nodes.find((node) => node.id === edge.source);
    const sourceHandle = edge.sourceHandle ?? (sourceNode?.data.taskType === 'SWITCH' ? 'true' : undefined);
    const branchOptions = sourceNode?.data.branches?.length
      ? sourceNode.data.branches
      : sourceNode?.data.taskType === 'SWITCH'
        ? [{ id: 'true', label: '满足' }, { id: 'false', label: '不满足' }]
        : sourceNode?.data.taskType === 'HUMAN'
          ? [{ id: 'true', label: '通过' }, { id: 'false', label: '驳回' }]
          : [];
    const branch = sourceHandle ? branchOptions.find((item) => item.id === sourceHandle) : undefined;
    const branchLabel = branch
      ? (
        branch.label === '通过' || (sourceNode?.data.taskType === 'HUMAN' && branch.id === 'true')
          ? t('workflowOrchestration.editor.approvalBranchPass', '通过')
          : branch.label === '驳回' || (sourceNode?.data.taskType === 'HUMAN' && branch.id === 'false')
            ? t('workflowOrchestration.editor.approvalBranchReject', '驳回')
            : branch.label === '超时' || branch.id === 'timeout'
              ? t('workflowOrchestration.editor.approvalBranchTimeout', '超时')
              : branch.label === '满足' || (sourceNode?.data.taskType === 'SWITCH' && branch.id === 'true')
                ? t('workflowOrchestration.editor.conditionBranchMatch', '满足')
                : branch.label === '不满足' || (sourceNode?.data.taskType === 'SWITCH' && branch.id === 'false')
                  ? t('workflowOrchestration.editor.conditionBranchMiss', '不满足')
                  : branch.label
      )
      : undefined;
    return {
      ...edge,
      type: 'workflowCanvas' as const,
      sourceHandle,
      data: { ...(edge.data || {}), readOnly: !canvasEditable, onRemove: removeEdge, branchLabel },
    };
  });
  const tidyCanvas = async () => {
    setNodes(await layoutWorkflowCanvas(nodes, edges));
    setDirty(true);
  };
  const matchesPickerQuery = (value: string) => !query.trim() || value.toLowerCase().includes(query.trim().toLowerCase());
  const firstNodeOnly = nodes.length === 0;
  const webhookTriggerExists = workflowTriggerNodes(metadata).some((item) => item.trigger_type === 'WEBHOOK');
  const waitingWebhookExists = workflowTriggerNodes(metadata).some((item) => item.trigger_type === 'WEBHOOK' && item.config.response_mode === 'WAIT');
  const webhookResponseExists = (metadata.return_nodes || []).some((item) => item.return_type === 'WEBHOOK');
  const triggerHints = {
    FORM: t('workflowOrchestration.editor.formTriggerHint', '由人工填写表单后启动流程'),
    SCHEDULE: t('workflowOrchestration.editor.scheduleTriggerHint', '按计划时间自动启动流程'),
    WEBHOOK: t('workflowOrchestration.editor.webhookTriggerHint', '由外部 HTTP 回调启动流程'),
    NATS: t('workflowOrchestration.editor.natsTriggerHint', '由 NATS 事件消息启动流程'),
  } as const;
  const allPickerGroups: WorkflowPickerGroup[] = [
    {
      key: 'trigger',
      title: t('workflowOrchestration.atom.nodeType.trigger', '触发'),
      description: t('workflowOrchestration.editor.triggerGroupHint', '定义流程从何时、以什么输入开始。'),
      items: (pendingSource ? [] : ['FORM', 'SCHEDULE', 'WEBHOOK', 'NATS'] as const)
        .map((type) => ({
          key: type,
          title: triggerLabels[type],
          description: triggerHints[type],
          icon: <AtomIcon nodeType="TRIGGER" triggerType={type} className="text-2xl" />,
          onClick: () => addTrigger(type),
        }))
        .filter((item) => matchesPickerQuery(`${item.title} ${item.key} ${item.description}`)),
    },
    {
      key: 'action',
      title: t('workflowOrchestration.atom.nodeType.action', '动作'),
      description: t('workflowOrchestration.editor.actionGroupHint', '调用作业平台和其他已注册的运维能力。'),
      items: visibleAtoms.map((atom) => ({
        key: atom.key,
        title: atom.name,
        description: atom.description,
        icon: <AtomIcon nodeType="ACTION" category={atom.category} atomKey={atom.key} className="text-2xl" />,
        onClick: () => addAtom(atom),
      })),
    },
    {
      key: 'control',
      title: t('workflowOrchestration.atom.nodeType.control', '控制'),
      description: t('workflowOrchestration.editor.controlGroupHint', '分支、汇聚或暂停流程等待人工决定。'),
      items: [
        { key: 'condition', title: t('workflowOrchestration.editor.conditionBranch', '条件分支'), description: t('workflowOrchestration.editor.conditionBranchHint', '根据结构化条件选择执行路径'), icon: <AtomIcon nodeType="CONTROL" controlKind="condition" className="text-2xl" />, onClick: () => addControl('SWITCH') },
        { key: 'approval', title: t('workflowOrchestration.editor.humanApproval', '人工审批'), description: t('workflowOrchestration.editor.humanApprovalHint', '等待审批通过或驳回后继续'), icon: <AtomIcon nodeType="CONTROL" controlKind="approval" className="text-2xl" />, onClick: () => addControl('HUMAN') },
      ].filter((item) => matchesPickerQuery(`${item.title} ${item.description}`)),
    },
    {
      key: 'return',
      title: t('workflowOrchestration.atom.nodeType.return', '响应'),
      description: t('workflowOrchestration.editor.responseGroupHint', '把流程结果返回给对应的触发入口。'),
      items: (webhookTriggerExists && !webhookResponseExists ? [{
        key: 'WEBHOOK',
        title: returnLabels.WEBHOOK,
        description: waitingWebhookExists
          ? t('workflowOrchestration.editor.returnHint', '结束当前路径，并把选定的节点输出返回给调用方')
          : t('workflowOrchestration.editor.webhookReturnLockedHint', '先把响应模式改为「等待流程结果」，再添加这个节点。它会把选定的节点输出作为这次 HTTP 响应。'),
        meta: waitingWebhookExists ? undefined : t('workflowOrchestration.editor.webhookReturnRequiresWait', '需改为等待'),
        disabled: !waitingWebhookExists,
        icon: <AtomIcon nodeType="RETURN" className="text-2xl" />,
        onClick: () => addReturn('WEBHOOK'),
      }] : [])
        .filter((item) => matchesPickerQuery(`${item.title} ${item.key} ${item.description}`)),
    },
  ];
  const pickerGroups = allPickerGroups.filter((group) => group.items.length > 0 && (!firstNodeOnly || group.key === 'trigger'));

  return <main className="flex h-full min-h-0 max-h-full w-full flex-col overflow-hidden bg-[var(--color-bg-1)]">
    <header className="relative flex h-[65px] shrink-0 items-center gap-3 border-b border-[var(--color-border-1)] bg-[var(--color-bg)] px-5">
      <WorkflowPermission operation="View" area={permissionArea}><Button type="text" aria-label={t('common.back', '返回')} icon={<ArrowLeftOutlined />} onClick={() => !readOnly && dirty ? modal.confirm({ title: t('workflowOrchestration.editor.leaveConfirm', '离开并丢失未保存修改？'), okText: t('workflowOrchestration.editor.leave', '离开'), okButtonProps: { danger: true }, onOk: () => router.push(listHref) }) : router.push(listHref)} /></WorkflowPermission>
      <div className="min-w-0 flex-1">
        <Input variant="borderless" className="max-w-96 font-semibold" value={workflow.name} readOnly={formReadOnly} onChange={(event) => { setWorkflow({ ...workflow, name: event.target.value }); setDirty(true); }} />
        {workflow.is_builtin ? null : <div className="flex items-center gap-2 px-3 text-xs text-[var(--color-text-3)]">
          {workflow.current_version ? <Tag color={workflow.enabled ? 'success' : 'default'}>{workflow.enabled ? t('workflowOrchestration.status.enabled', '已启用') : t('workflowOrchestration.status.disabled', '已停用')} · v{workflow.current_version}</Tag> : <Tag>{t('workflowOrchestration.status.draftOnly', '纯草稿')}</Tag>}
          {(workflow.has_draft || dirty) && workflow.current_version > 0 ? t('workflowOrchestration.editor.hasUnpublishedChanges', '有未发布更改') : t('workflowOrchestration.editor.publishedUnaffected', '发布版本不受草稿修改影响')}
        </div>}
      </div>
      {workflow.is_builtin ? null : <WorkflowPermission operation="View" area="executions" instancePermissions={workflow.permission}><Button disabled={!workflow.id} onClick={() => router.push(`/workflow/executions?query=${encodeURIComponent(workflow.name)}`)}>{t('workflowOrchestration.execution.records', '执行记录')}</Button></WorkflowPermission>}
      {workflow.is_builtin ? null : <WorkflowPermission operation="View" instancePermissions={workflow.permission}><Button disabled={!workflow.id} icon={<HistoryOutlined />} onClick={() => void openVersions()}>{t('common.version', '版本')}</Button></WorkflowPermission>}
      {!readOnly && <>
        {showValidateButton ? <WorkflowPermission operation="Edit" instancePermissions={workflow.permission}><Button disabled={debugLocked} onClick={() => void validate()}>{t('workflowOrchestration.editor.validate', '校验')}</Button></WorkflowPermission> : null}
        <WorkflowPermission operation="Edit" instancePermissions={workflow.permission}><Button icon={<SaveOutlined />} loading={pendingAction === 'save'} disabled={debugLocked || pendingAction === 'publish'} onClick={() => void save()}>{t('workflowOrchestration.editor.saveDraft', '保存草稿')}</Button></WorkflowPermission>
        <WorkflowPermission operation="Publish" instancePermissions={workflow.permission}><Button type="primary" icon={<SendOutlined />} loading={pendingAction === 'publish'} disabled={debugLocked || pendingAction === 'save'} onClick={() => void publish()}>{t('workflowOrchestration.editor.publish', '发布')}</Button></WorkflowPermission>
      </>}
    </header>
    <div className="flex min-h-0 flex-1">
      <section className="relative min-w-0 flex-1 bg-[var(--color-fill-1)]">
        <WorkflowCanvasActionRail readOnly={!canvasEditable} onOpenPicker={() => { setPendingSource(undefined); closeInspector(); setPickerOpen(true); }} />
        <ReactFlow className="h-full!" nodes={interactive} edges={interactiveEdges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} connectionLineStyle={connectionLineStyle} fitView fitViewOptions={{ maxZoom: 1 }} proOptions={{ hideAttribution: true }} deleteKeyCode={null} nodesDraggable={canvasEditable} nodesConnectable={canvasEditable} edgesReconnectable={canvasEditable}
          onNodesChange={(changes) => {
            if (!canvasEditable) {
              onNodesChange(changes.filter((item) => item.type !== 'position' && item.type !== 'remove'));
              return;
            }
            if (changes.some((item) => item.type === 'position')) setDirty(true);
            onNodesChange(changes);
          }}
          onEdgesChange={(changes: EdgeChange<Edge>[]) => {
            if (!canvasEditable) {
              onEdgesChange(changes.filter((item) => item.type === 'select'));
              return;
            }
            const nextEdges = applyEdgeChanges(changes, edges);
            onEdgesChange(changes);
            setDirty(true);
            if (changes.some((item) => item.type === 'remove' || item.type === 'add') && definition) {
              const visibleEdges = nextEdges.map(({ id, source, target, sourceHandle, targetHandle }) => ({ id, source, target, sourceHandle, targetHandle }));
              setMetadata((current) => ({
                ...current,
                edges: expandApprovalCanvasEdges(definition, visibleEdges),
              }));
            }
          }}
          onConnect={(connection: Connection) => {
            if (!canvasEditable) return;
            if (!connection.source || !connection.target || connection.source === connection.target) return;
            if (edges.some((edge) => edge.source === connection.source && edge.target === connection.target)) { message.warning(t('workflowOrchestration.editor.pathExists', '这条路径已经存在')); return; }
            const topLevel = new Set(definition.tasks.map((task) => task.taskReferenceName));
            const triggerIds = new Set(workflowTriggerNodes(metadata).map((item) => item.id));
            const returnIds = new Set((metadata.return_nodes || []).map((item) => item.id));
            const supported = (triggerIds.has(connection.source) && topLevel.has(connection.target))
              || (topLevel.has(connection.source) && topLevel.has(connection.target))
              || (topLevel.has(connection.source) && returnIds.has(connection.target));
            if (!supported) { message.warning(t('workflowOrchestration.editor.unsupportedConnection', '仅支持连接触发器、顶层节点和响应节点；嵌套路径由控制节点配置')); return; }
            const nextVisibleEdges = [
              ...edges.filter((edge) => !(connection.sourceHandle && edge.source === connection.source && edge.sourceHandle === connection.sourceHandle)),
              { id: `${connection.source}-${connection.target}-${Date.now()}`, source: connection.source!, target: connection.target!, sourceHandle: connection.sourceHandle, targetHandle: connection.targetHandle },
            ];
            setEdges(nextVisibleEdges);
            setMetadata((current) => ({
              ...current,
              edges: expandApprovalCanvasEdges(
                definition,
                nextVisibleEdges.map(({ id, source, target, sourceHandle, targetHandle }) => ({ id, source, target, sourceHandle, targetHandle })),
              ),
            }));
            setDirty(true);
          }}
          onPaneClick={() => setSelectedId(undefined)}
          onNodeClick={(_, node) => setSelectedId(node.id)}
          onNodeDoubleClick={(_, node) => { setSelectedId(node.id); setInspectorOpen(true); }}>
          <Background variant={BackgroundVariant.Dots} gap={16} size={1} color="var(--color-border-3)" bgColor="var(--color-fill-1)" />
          <WorkflowCanvasControls viewArea={permissionArea} onTidy={tidyCanvas} />
        </ReactFlow>
        {nodes.length === 0 && canvasEditable && (
          <WorkflowPermission operation="Edit" instancePermissions={workflow.permission} className="contents">
            <WorkflowCanvasEmptyState
              onOpenPicker={() => { setPendingSource(undefined); closeInspector(); setPickerOpen(true); }}
            />
          </WorkflowPermission>
        )}
        {!readOnly && !pickerOpen && (
          <div className="absolute bottom-8 left-1/2 z-20 flex w-max max-w-[calc(100%-2rem)] -translate-x-1/2 items-center gap-2">
            {(!debugExecution || debugSessionTerminal) && (
              <WorkflowPermission operation="Execute" instancePermissions={workflow.permission}>
                <span className="flex items-center">
                  <Button
                    className="h-9! rounded-md! border-[var(--theme-color-status-warning)]! bg-[var(--theme-color-status-warning)]! text-white! shadow-md"
                    aria-describedby={debugIdentity ? debugIdentityId : undefined}
                    icon={<PlayCircleOutlined />}
                    loading={debugStarting && !debugOpen}
                    disabled={debugStarting || pendingAction !== null}
                    onClick={onDebugPrimaryClick}
                  >
                    {debugExecution ? t('workflowOrchestration.editor.debugAgain', '重新调试') : t('workflowOrchestration.editor.debugWorkflow', '调试流程')}
                  </Button>
                  {debugIdentity && (
                    <span
                      role="group"
                      aria-labelledby={debugIdentityId}
                      className="absolute top-full left-1/2 mt-1.5 flex w-max max-w-[min(24rem,80vw)] -translate-x-1/2 items-center gap-1.5 bg-[var(--color-fill-1)] text-xs leading-4 text-[var(--color-text-2)]"
                    >
                      <span id={debugIdentityId} className="sr-only">{debugIdentity}</span>
                      <UserOutlined aria-hidden="true" />
                      <EllipsisWithTooltip text={username || '--'} disclosure="interactive" className="max-w-32 min-w-0 truncate" />
                      <span aria-hidden="true" className="mx-0.5 h-2.5 w-px shrink-0 bg-[var(--color-border-3)]" />
                      <TeamOutlined aria-hidden="true" />
                      <EllipsisWithTooltip text={debugOrganization} disclosure="interactive" className="min-w-0 truncate" />
                    </span>
                  )}
                </span>
              </WorkflowPermission>
            )}
            {debugExecution && (
              <WorkflowPermission operation="View" area="executions" instancePermissions={debugExecution.permission}>
                <Button
                  className="h-9! rounded-md! border-[var(--color-border-2)]! bg-[var(--color-bg)]! text-[var(--color-text-1)]! shadow-md"
                  icon={<FileSearchOutlined />}
                  onClick={openDebugDetails}
                >
                  {t('workflowOrchestration.editor.debugDetails', '调试详情')}
                </Button>
              </WorkflowPermission>
            )}
          </div>
        )}
        {issues.length > 0 && <Alert className="absolute bottom-20 left-1/2 z-10 w-[min(640px,calc(100%-32px))] -translate-x-1/2" type="error" showIcon closable message={t('workflowOrchestration.editor.pendingIssues', '流程存在待处理问题')} description={issues[0]} onClose={() => setIssues([])} />}

        <WorkflowNodePickerPanel firstNodeOnly={firstNodeOnly} open={pickerOpen} query={query} groups={pickerGroups} onQueryChange={setQuery} onClose={() => { setPendingSource(undefined); setPickerOpen(false); }} />
      </section>
      {selectedNode && <WorkflowNodeInspector
        open={inspectorOpen}
        title={selectedNode.data.title}
        meta={selectedNode.data.meta}
        references={inspectorReferences}
        readOnly={formReadOnly}
        parameterActions={!formReadOnly && selectedTask?.type === 'SIMPLE' && selectedAtom ? <AtomConfigTemplateActions
          atomKey={selectedAtom.key}
          parameters={selectedTask.inputParameters || {}}
          nodeTitle={resolveEditableNodeTitle(selectedAtom.name || selectedTask.name)}
          onLoad={changeTaskInputs}
          onLoadNodeTitle={changeTaskTitle}
        /> : undefined}
        outputSchema={selectedTrigger?.trigger_type === 'SCHEDULE' ? scheduleOutputSchema : selectedTrigger?.input_schema || selectedAtom?.output_schema}
        outputData={metadata.node_test_data?.[selectedNode.id]}
        outputBusy={selectedTrigger?.trigger_type === 'NATS' ? natsTestBusy : selectedTrigger?.trigger_type === 'WEBHOOK' ? webhookTestBusy : nodeTestBusy && nodeTestReference === selectedNode.id}
        outputError={selectedTrigger?.trigger_type === 'NATS' ? natsTestError : selectedTrigger?.trigger_type === 'WEBHOOK' ? webhookTestError : nodeTestReference === selectedNode.id ? nodeTestError : ''}
        onExecute={!formReadOnly && (selectedTrigger || selectedTask?.type === 'SIMPLE') ? () => action('test', selectedNode.id) : undefined}
        executeLabel={selectedTrigger?.trigger_type === 'NATS' ? t('workflowOrchestration.editor.listenForTestEvent', '监听测试事件') : selectedTrigger?.trigger_type === 'WEBHOOK' ? t('workflowOrchestration.editor.listenForWebhook', '监听测试请求') : undefined}
        onClose={closeInspector}
        hideUpstreamInput={Boolean(selectedTrigger)}
      >
        <div className="flex flex-col gap-5">
          {selectedTrigger && <Form className="flex flex-col gap-5" layout="vertical"><WorkflowNodeTitleField value={selectedTrigger.name} disabled={formReadOnly} onChange={(name) => changeTrigger({ name })} />
            {selectedTrigger.trigger_type === 'FORM' && <section className="flex flex-col gap-4"><Alert type="info" showIcon message={t('workflowOrchestration.editor.triggerInputHint', '{trigger} 定义本入口的运行输入', { trigger: triggerLabels[selectedTrigger.trigger_type] })} /><FormSchemaEditor context="form" readOnly={formReadOnly} value={selectedTrigger.input_schema} onChange={(inputSchema) => changeTrigger({ input_schema: inputSchema })} /></section>}
            {selectedTrigger.trigger_type === 'SCHEDULE' && <ScheduleTriggerEditor
              value={selectedTrigger.config}
              account={readOnly ? String(selectedTrigger.config.execution_username || '--') : username}
              defaultTeamId={readOnly ? undefined : defaultTeamId}
              readOnly={formReadOnly}
              preview={schedulePreview}
              previewBusy={schedulePreviewBusy}
              previewError={schedulePreviewError}
              onChange={(config) => changeTrigger({ config })}
            />}
            {selectedTrigger.trigger_type === 'WEBHOOK' && <>
              <section className="flex flex-col gap-4">
                <Alert type="info" showIcon message={t('workflowOrchestration.editor.webhookInputHint', '定义外部请求可传入的业务参数，流程只接收通过契约校验的结构化输入。')} />
                <FormSchemaEditor
                  context="webhook"
                  readOnly={formReadOnly}
                  value={webhookBodyFields(selectedTrigger.input_schema)}
                  onChange={(bodySchema) => changeTrigger({ input_schema: withWebhookBodyFields(selectedTrigger.input_schema, bodySchema) })}
                />
              </section>
              <WebhookTriggerPanel
                workflowId={workflow.id || null}
                nodeKey={selectedTrigger.id}
                currentVersion={workflow.current_version}
                testSession={webhookTestSession}
                testBusy={webhookTestBusy}
                testError={webhookTestError}
                onCancelTest={cancelWebhookTest}
              />
              <Form.Item className="mb-0" label={t('workflowOrchestration.editor.responseMode', '响应模式')} tooltip={t('workflowOrchestration.editor.responseModeHint', '立即响应只确认已受理，流程继续异步执行；等待结果会保持请求，直到达 Webhook 响应节点。')} extra={t('workflowOrchestration.editor.webhookReturnDiscoverHint', '调用方要看到流程结果时，改为「等待流程结果」，再从节点列表添加「Webhook 响应」。')}>
                <Select
                  disabled={formReadOnly}
                  value={String(selectedTrigger.config.response_mode || 'IMMEDIATE')}
                  options={[
                    { value: 'IMMEDIATE', label: t('workflowOrchestration.editor.immediateResponse', '立即响应（返回 execution_id）') },
                    { value: 'WAIT', label: t('workflowOrchestration.editor.waitWebhookReturn', '等待流程结果（同步）') },
                  ]}
                  onChange={(value) => changeTrigger({ config: { ...selectedTrigger.config, response_mode: value } })}
                />
              </Form.Item>
            </>}
            {selectedTrigger.trigger_type === 'NATS' && natsTestSession ? <section aria-label={t('workflowOrchestration.editor.natsTestSession', 'NATS 测试监听')} className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-fill-1)] p-4">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2"><Tag color={natsTestBusy ? 'processing' : natsTestError ? 'error' : 'success'}>{natsTestBusy ? t('workflowOrchestration.editor.waitingForEvent', '等待事件') : natsTestError ? t('workflowOrchestration.editor.listenFailed', '监听失败') : t('workflowOrchestration.editor.eventCaptured', '已捕获事件')}</Tag><span className="text-xs text-[var(--color-text-3)]">{t('workflowOrchestration.editor.testSubjectExpires', '{seconds} 秒内有效', { seconds: natsTestSession.timeout_seconds })}</span></div>
                <Space size={4}>
                  <WorkflowPermission operation="View"><Button size="small" icon={<CopyOutlined />} onClick={() => void navigator.clipboard.writeText(natsTestSession.subject).then(() => message.success(t('workflowOrchestration.editor.subjectCopied', '测试主题已复制')))}>{t('common.copy', '复制')}</Button></WorkflowPermission>
                  {natsTestBusy ? <WorkflowPermission operation="Execute"><Button size="small" danger onClick={cancelNatsTest}>{t('workflowOrchestration.editor.cancelListening', '取消监听')}</Button></WorkflowPermission> : null}
                </Space>
              </div>
              <div className="mt-3 text-xs text-[var(--color-text-3)]">{t('workflowOrchestration.editor.publishTestEventHint', '向以下临时主题发送一条标准事件，捕获后 payload 会显示在右侧。')}</div>
              <code className="mt-2 block break-all rounded-md bg-[var(--color-bg)] px-3 py-2 text-xs text-[var(--color-text-2)]">{natsTestSession.subject}</code>
            </section> : null}
          </Form>}
          {selectedTask && <section className="flex flex-col gap-5">{!isOpsPilotStyleAtom ? <Descriptions size="small" column={1} items={[
            { key: 'reference', label: t('workflowOrchestration.editor.nodeReference', '节点引用'), children: selectedTask.taskReferenceName },
            { key: 'type', label: t('workflowOrchestration.atom.nodeTypeLabel', '节点类型'), children: selectedTask.type },
            ...(selectedAtom?.default_timeout_seconds ? [{ key: 'timeout', label: t('workflowOrchestration.editor.effectiveTimeout', '生效超时'), children: t('workflowOrchestration.editor.effectiveTimeoutValue', '{seconds} 秒（由原子契约固定）', { seconds: selectedAtom.default_timeout_seconds }) }] : []),
            ...(selectedAtom?.retry_count !== undefined ? [{ key: 'retry', label: t('workflowOrchestration.editor.effectiveRetry', '失败重试'), children: selectedAtom.retry_count ? t('workflowOrchestration.editor.effectiveRetryValue', '{count} 次，间隔 {seconds} 秒', { count: selectedAtom.retry_count, seconds: selectedAtom.retry_delay_seconds || 0 }) : t('workflowOrchestration.editor.noAutomaticRetry', '不自动重试') }] : []),
          ]} /> : null}
            {selectedTask.type === 'SIMPLE' && (selectedTask.name === 'bklite_document_render'
              ? <DocumentRenderForm
                schema={selectedAtom?.input_schema}
                value={selectedTask.inputParameters || {}}
                references={references}
                nodeTitle={resolveEditableNodeTitle(selectedAtom?.name || selectedTask.name)}
                readOnly={formReadOnly}
                workflowId={workflow.id || null}
                onChange={changeTaskInputs}
                onNodeTitleChange={changeTaskTitle}
              />
              : selectedTask.name === 'bklite_job_execute'
                ? <JobExecuteForm
                  key={selectedTask.taskReferenceName}
                  schema={selectedAtom?.input_schema}
                  value={selectedTask.inputParameters || {}}
                  references={references}
                  nodeTitle={resolveEditableNodeTitle(selectedAtom?.name || selectedTask.name)}
                  readOnly={formReadOnly}
                  targetRecords={jobTargetRecords}
                  fieldActions={formReadOnly ? {} : {
                    targets: <WorkflowPermission operation="Edit" instancePermissions={workflow.permission}><Button onClick={() => {
                      setJobTargetSelectorPurpose('params');
                      setJobTargetSelectorOpen(true);
                    }}>{t('workflowOrchestration.launch.selectTarget', '选择主机')}</Button></WorkflowPermission>,
                  }}
                  onChange={changeTaskInputs}
                  onNodeTitleChange={changeTaskTitle}
                />
                : selectedTask.name === 'bklite_file_distribute'
                  ? <FileDistributeForm
                    key={selectedTask.taskReferenceName}
                    schema={selectedAtom?.input_schema}
                    value={selectedTask.inputParameters || {}}
                    references={references}
                    nodeTitle={resolveEditableNodeTitle(selectedAtom?.name || selectedTask.name)}
                    readOnly={formReadOnly}
                    targetRecords={jobTargetRecords}
                    fieldActions={formReadOnly ? {} : {
                      targets: <WorkflowPermission operation="Edit" instancePermissions={workflow.permission}><Button onClick={() => {
                        setJobTargetSelectorPurpose('params');
                        setJobTargetSelectorOpen(true);
                      }}>{t('workflowOrchestration.launch.selectTarget', '选择主机')}</Button></WorkflowPermission>,
                    }}
                    onChange={changeTaskInputs}
                    onNodeTitleChange={changeTaskTitle}
                  />
                  : OPSPILOT_ATOM_KEYS.has(selectedTask.name)
                    ? <OpsPilotAtomForm
                      atomKey={selectedTask.name}
                      schema={selectedAtom?.input_schema}
                      value={selectedTask.inputParameters || {}}
                      references={references}
                      workflowId={workflow.id || null}
                      nodeTitle={resolveEditableNodeTitle(selectedAtom?.name || selectedTask.name)}
                      readOnly={formReadOnly}
                      onChange={changeTaskInputs}
                      onNodeTitleChange={changeTaskTitle}
                    />
                    : <SchemaNodeForm
                      schema={selectedAtom?.input_schema}
                      uiSchema={selectedAtom?.ui_schema}
                      value={selectedTask.inputParameters || {}}
                      references={references}
                      atomKey={selectedTask.name}
                      nodeTitle={resolveEditableNodeTitle(selectedAtom?.name || selectedTask.name)}
                      readOnly={formReadOnly}
                      onChange={changeTaskInputs}
                      onNodeTitleChange={changeTaskTitle}
                    />)}
            {selectedCondition && <ConditionEditor
              value={selectedCondition}
              references={references}
              readOnly={formReadOnly}
              nodeTitle={resolveEditableNodeTitle(t('workflowOrchestration.editor.conditionBranch', '条件分支'))}
              onChange={changeCondition}
              onNodeTitleChange={changeTaskTitle}
            />}
            {selectedTask.type === 'HUMAN' && <Form className="flex flex-col gap-5" layout="vertical">
              <WorkflowNodeTitleField
                value={resolveEditableNodeTitle(t('workflowOrchestration.editor.humanApproval', '人工审批'))}
                disabled={formReadOnly}
                onChange={changeTaskTitle}
              />
              <Form.Item className="mb-0" label={t('workflowOrchestration.editor.approvalTitle', '审批标题')} required>
                <Input disabled={formReadOnly} value={String(selectedTask.inputParameters?.title || '')} onChange={(event) => changeApproval({ title: event.target.value })} />
              </Form.Item>
              <Form.Item className="mb-0" label={t('workflowOrchestration.approval.candidates', '候选审批人')}>
                <Select mode="tags" disabled={formReadOnly} value={(selectedTask.inputParameters?.candidates || []) as string[]} onChange={(candidates) => changeApproval({ candidates })} />
              </Form.Item>
            </Form>}
          </section>}
          {selectedReturn && <Form className="flex flex-col gap-5" layout="vertical"><WorkflowNodeTitleField value={selectedReturn.name} disabled={formReadOnly} onChange={(name) => changeReturn({ name })} /><Form.Item className="mb-0" label={t('workflowOrchestration.editor.returnReference', '返回数据引用')} tooltip={t('workflowOrchestration.editor.returnReferenceHint', '从可用节点输出中选择，不支持自由表达式')}><Select showSearch optionFilterProp="label" disabled={formReadOnly} value={String(selectedReturn.config.body || '') || undefined} placeholder={t('workflowOrchestration.editor.selectNodeOutput', '选择节点输出')} options={returnReferences.map((item) => ({ value: item.value, label: item.label }))} onChange={(body) => changeReturn({ config: { ...selectedReturn.config, body } })} /></Form.Item></Form>}
        </div>
      </WorkflowNodeInspector>}
    </div>

    <OperateModal
      title={t('workflowOrchestration.editor.testCurrentNode', '测试当前节点')}
      open={nodeTestOpen}
      destroyOnHidden
      zIndex={WORKFLOW_OVERLAY_MODAL_Z_INDEX}
      confirmLoading={nodeTestBusy}
      footer={(
        <div className="flex justify-end gap-2">
          <Button disabled={nodeTestBusy} onClick={() => { if (!nodeTestBusy) setNodeTestOpen(false); }}>{t('common.cancel', '取消')}</Button>
          <WorkflowPermission operation="Execute" instancePermissions={workflow.permission}>
            <Button
              type="primary"
              loading={nodeTestBusy}
              disabled={selectedTrigger?.trigger_type === 'FORM' ? false : !inspectorTestTrigger}
              onClick={() => selectedTrigger?.trigger_type === 'FORM' && nodeTestReference === selectedTrigger.id
                ? runFormTriggerTest(selectedTrigger)
                : selectedTask?.name === 'bklite_document_render'
                  ? runDocumentNodeTest()
                  : runConfiguredNodeTest()}
            >
              {t('workflowOrchestration.editor.executeNode', '执行节点')}
            </Button>
          </WorkflowPermission>
        </div>
      )}
      onCancel={() => { if (!nodeTestBusy) setNodeTestOpen(false); }}
    >
      {selectedTrigger?.trigger_type === 'FORM' && nodeTestReference === selectedTrigger.id && workflow.id ? <WorkflowTriggerRuntimeForm workflowId={workflow.id} schema={selectedTrigger.input_schema} value={nodeTestInputs} onChange={setNodeTestInputs} /> : selectedTask?.name === 'bklite_document_render' ? <div className="flex flex-col gap-4">
        <Form className="flex flex-col gap-5" layout="vertical">
          <Form.Item
            className="mb-0"
            label={t('workflowOrchestration.editor.documentTemplate', '报告模板')}
            required
          >
            <div className="flex flex-col gap-2">
              {documentTestTemplate ? <div className="flex items-start gap-3 rounded-md border border-[var(--color-border-1)] bg-[var(--color-fill-1)] px-3 py-2">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-[var(--color-text-1)]" title={documentTestTemplate.echo.name}>{documentTestTemplate.echo.name}</div>
                  <Typography.Text className="text-xs" type="secondary">
                    {[
                      documentTestTemplate.echo.format ? documentTestTemplate.echo.format.toUpperCase() : '',
                      documentTestTemplate.snapshot ? t('workflowOrchestration.editor.publishedTemplateSnapshot', '已发布固化') : '',
                    ].filter(Boolean).join(' · ')}
                  </Typography.Text>
                  {documentTestTemplate.echo.placeholders.length ? <Typography.Text className="mt-1 block text-xs" type="secondary">
                    {t('workflowOrchestration.editor.detectedPlaceholders', '识别到的占位符')}：{documentTestTemplate.echo.placeholders.join('、')}
                  </Typography.Text> : null}
                </div>
                <Button
                  type="text"
                  size="small"
                  aria-label={t('workflowOrchestration.editor.removeTestTemplate', '移除测试模板')}
                  icon={<CloseOutlined />}
                  onClick={() => setDocumentTestTemplate(undefined)}
                />
              </div> :               <WorkflowPermission operation="Execute" instancePermissions={workflow.permission}>
                <Upload
                  accept=".docx,.xlsx"
                  maxCount={1}
                  showUploadList={false}
                  beforeUpload={(file) => {
                    void uploadDocumentTestTemplate(file);
                    return Upload.LIST_IGNORE;
                  }}
                >
                  <Button loading={documentTemplateUploading} icon={<UploadOutlined />}>
                    {t('workflowOrchestration.editor.uploadTestTemplate', '上传测试模板')}
                  </Button>
                </Upload>
              </WorkflowPermission>}
              <FileSampleLinks schema={{
                'x-file-options': {
                  accept: ['docx', 'xlsx'],
                  maxSizeMiB: 5,
                  maxCount: 1,
                  sourceModes: ['upload'],
                  sampleFiles: [
                    { name: 'Word', url: BUILTIN_SAMPLE_TEMPLATE_URLS.docx },
                    { name: 'Excel', url: BUILTIN_SAMPLE_TEMPLATE_URLS.xlsx },
                  ],
                },
              }} />
            </div>
          </Form.Item>
          <Form.Item
            className="mb-0"
            label={t('workflowOrchestration.editor.testDocumentData', '测试文档数据')}
            required
          >
            <SchemaNodeField
              schema={{
                ...(selectedAtom?.input_schema?.properties?.data || { type: 'object', title: t('workflowOrchestration.editor.documentData', '文档数据') }),
                'x-widget': 'json',
                'x-rows': 12,
                jsonEditorAllowed: true,
              }}
              value={documentTestData}
              references={references}
              onChange={setDocumentTestData}
            />
          </Form.Item>
        </Form>
      </div> : <>
      <Alert
        className="mb-4"
        type={selectedAtom?.safety_level === 'READ_ONLY' ? 'info' : 'warning'}
        showIcon
        message={selectedAtom?.safety_level === 'READ_ONLY'
          ? t('workflowOrchestration.editor.nodeTestInputHint', '这些数据作为本次节点测试的触发输入，执行结果会回填到右侧输出区。')
          : t('workflowOrchestration.editor.realExecutionWarning', '该节点会调用真实平台能力，可能对目标系统产生变更。请确认测试数据和节点参数。')}
      />
      {inspectorTriggers.length > 1 ? <Form layout="vertical">
        <Form.Item className="mb-4" label={t('workflowOrchestration.editor.debugEntry', '调试入口')} required>
          <Select
            value={inspectorTestTrigger?.id}
            options={inspectorTriggers.map((item) => ({ value: item.id, label: `${item.name} · ${item.trigger_type}` }))}
            onChange={(id) => {
              const trigger = inspectorTriggers.find((item) => item.id === id);
              setNodeTestTriggerId(id);
              const cached = inspectorTestData[id];
              const contract = buildNodeTestInputContract(selectedTask, selectedAtom?.input_schema, trigger?.input_schema, references);
              setNodeTestInputs({
                ...defaultTriggerRuntimeInputs(contract.schema),
                ...(cached && typeof cached === 'object' && !Array.isArray(cached) ? cached as Record<string, unknown> : {}),
              });
            }}
          />
        </Form.Item>
      </Form> : null}
      {inspectorTestTrigger
        ? Object.keys(nodeTestInputContract.schema.properties || {}).length
          ? (selectedTask?.name === 'bklite_job_execute' || selectedTask?.name === 'bklite_file_distribute') && jobTestTargetsField
            ? <Form component="div" layout="vertical" className="flex flex-col gap-4">
              <Form.Item className="mb-0" label={t('workflowOrchestration.editor.targetHosts', '目标主机')} required>
                <WorkflowPermission operation="Execute" instancePermissions={workflow.permission} className="block w-full"><button
                  type="button"
                  className="flex w-full items-center justify-between gap-4 rounded-lg border border-[var(--color-border-1)] px-4 py-3 text-left transition-colors hover:border-[var(--color-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-primary)]"
                  onClick={() => {
                    setJobTargetSelectorPurpose('test');
                    setJobTargetSelectorOpen(true);
                  }}
                >
                  <span>
                    <span className="block text-sm font-medium text-[var(--color-text-1)]">
                      {Array.isArray(nodeTestInputs[jobTestTargetsField]) && (nodeTestInputs[jobTestTargetsField] as unknown[]).length
                        ? t('workflowOrchestration.launch.hostsSelected', '已选择 {count} 台主机', { count: (nodeTestInputs[jobTestTargetsField] as unknown[]).length })
                        : t('workflowOrchestration.launch.selectHosts', '请选择目标主机')}
                    </span>
                    <span className="mt-1 block text-xs text-[var(--color-text-3)]">
                      {t('workflowOrchestration.launch.selectorHint', '点击打开主机选择器，确认后回填本执行表单')}
                    </span>
                  </span>
                  <span className="shrink-0 text-sm text-[var(--color-primary)]">
                    {t('workflowOrchestration.launch.selectTarget', '选择主机')}
                  </span>
                </button></WorkflowPermission>
              </Form.Item>
              {Object.keys(nodeTestInputContract.schema.properties || {}).filter((key) => key !== jobTestTargetsField).length && workflow.id
                ? <WorkflowTriggerRuntimeForm
                  workflowId={workflow.id}
                  schema={{
                    ...nodeTestInputContract.schema,
                    properties: Object.fromEntries(Object.entries(nodeTestInputContract.schema.properties || {}).filter(([key]) => key !== jobTestTargetsField)),
                    required: (nodeTestInputContract.schema.required || []).filter((key) => key !== jobTestTargetsField),
                  }}
                  value={nodeTestInputs}
                  onChange={setNodeTestInputs}
                  jobParameterFields={jobParameterFields}
                  onJobParameterJsonEditor={registerJobParameterJsonEditor}
                />
                : null}
            </Form>
            : workflow.id ? <WorkflowTriggerRuntimeForm
              workflowId={workflow.id}
              schema={nodeTestInputContract.schema}
              value={nodeTestInputs}
              onChange={setNodeTestInputs}
              jobParameterFields={jobParameterFields}
              onJobParameterJsonEditor={registerJobParameterJsonEditor}
            /> : null
          : <Empty description={t('workflowOrchestration.editor.noAdditionalNodeTestInput', '当前节点无需额外测试输入')} />
        : <Empty description={t('workflowOrchestration.editor.noTriggers', '当前流程没有触发器')} />}
      </>}
    </OperateModal>
    <JobTargetSelectionDialog
      open={jobTargetSelectorOpen}
      allowedOperatingSystems={jobHostOperatingSystems}
      value={jobTargetSelectorPurpose === 'test' && jobTestTargetsField
        ? (Array.isArray(nodeTestInputs[jobTestTargetsField]) ? (nodeTestInputs[jobTestTargetsField] as unknown[]).map(String) : EMPTY_TARGET_REFERENCES)
        : (Array.isArray(selectedTask?.inputParameters?.targets) ? selectedTask.inputParameters.targets as string[] : EMPTY_TARGET_REFERENCES)}
      maxCount={selectedAtom?.input_schema?.properties?.targets?.maxItems}
      onCancel={() => setJobTargetSelectorOpen(false)}
      onConfirm={(targets, records) => {
        setJobTargetRecords((current) => ({
          ...current,
          ...Object.fromEntries(records.map((item) => [item.id, item])),
        }));
        if (jobTargetSelectorPurpose === 'test' && jobTestTargetsField) {
          setNodeTestInputs({ ...nodeTestInputs, [jobTestTargetsField]: targets });
        } else if (selectedTask) {
          changeTaskInputs({ ...(selectedTask.inputParameters || {}), targets });
        }
        setJobTargetSelectorOpen(false);
      }}
    />
    <OperateModal
      title={t('workflowOrchestration.editor.debugCurrentDraft', '调试当前草稿')}
      open={debugOpen}
      closable={!debugStarting}
      keyboard={!debugStarting}
      destroyOnHidden
      zIndex={WORKFLOW_OVERLAY_MODAL_Z_INDEX}
      footer={(
        <div className="flex flex-wrap items-center justify-end gap-2">
          {debugIdentity && <span id={`${debugIdentityId}-dialog`} className="mr-auto text-start text-xs break-all text-[var(--color-text-2)]">{debugIdentity}</span>}
          <Button disabled={debugStarting} onClick={() => setDebugOpen(false)}>{t('common.cancel', '取消')}</Button>
          <WorkflowPermission operation="Execute" instancePermissions={workflow.permission}>
            <Button
              type="primary"
              aria-label={startDebugLabel}
              aria-describedby={debugIdentity ? `${debugIdentityId}-dialog` : undefined}
              loading={debugStarting}
              disabled={debugStarting || !debugTrigger}
              onClick={() => void debug()}
            >
              {startDebugLabel}
            </Button>
          </WorkflowPermission>
        </div>
      )}
      onCancel={() => setDebugOpen(false)}
    >
      <Alert className="mb-4" type="info" showIcon message={t('workflowOrchestration.editor.debugSnapshotHint', '调试使用当前未保存快照，会生成 DEBUG 执行记录')} />
      {debugTriggers.length > 1 ? <Form layout="vertical"><Form.Item label={t('workflowOrchestration.editor.debugEntry', '调试入口')} required><Select disabled={debugStarting} value={debugTrigger?.id} options={debugTriggers.map((item) => ({ value: item.id, label: `${item.name} · ${item.trigger_type}` }))} onChange={(id) => {
        const trigger = debugTriggers.find((item) => item.id === id);
        setDebugTriggerId(id);
        setDebugInputs(trigger ? defaultTriggerRuntimeInputs(trigger.input_schema) : {});
      }} /></Form.Item></Form> : null}
      {debugTrigger && workflow.id
        ? debugTrigger.trigger_type === 'SCHEDULE'
          ? null
          : <WorkflowTriggerRuntimeForm workflowId={workflow.id} schema={debugTrigger.input_schema} value={debugInputs} onChange={setDebugInputs} />
        : <Empty description={t('workflowOrchestration.editor.noTriggers', '当前流程没有触发器')} />}
    </OperateModal>
    {atomDetail ? (
      <OperateModal
        title={t('workflowOrchestration.editor.viewAtomDetails', '查看原子详情')}
        open
        footer={null}
        destroyOnHidden
        width={560}
        onCancel={() => setAtomDetail(undefined)}
      >
        <Descriptions
          size="small"
          column={1}
          items={[
            { key: 'name', label: t('workflowOrchestration.atom.name', '原子名称'), children: atomDetail.name },
            { key: 'key', label: t('workflowOrchestration.atom.key', '原子标识'), children: atomDetail.key },
            { key: 'category', label: t('workflowOrchestration.atom.category', '分类'), children: atomDetail.category },
            { key: 'description', label: t('workflowOrchestration.atom.description', '说明'), children: atomDetail.description || '--' },
            {
              key: 'safety',
              label: t('workflowOrchestration.atom.safetyLevel', '安全级别'),
              children: atomDetail.safety_level === 'READ_ONLY'
                ? t('workflowOrchestration.atom.safetyReadOnly', '只读')
                : atomDetail.safety_level === 'MUTATION'
                  ? t('workflowOrchestration.atom.safetyMutation', '变更')
                  : '--',
            },
            {
              key: 'timeout',
              label: t('workflowOrchestration.editor.effectiveTimeout', '生效超时'),
              children: atomDetail.default_timeout_seconds
                ? t('workflowOrchestration.editor.effectiveTimeoutValue', '{seconds} 秒（由原子契约固定）', { seconds: atomDetail.default_timeout_seconds })
                : '--',
            },
            {
              key: 'retry',
              label: t('workflowOrchestration.editor.effectiveRetry', '失败重试'),
              children: atomDetail.retry_count === undefined
                ? '--'
                : atomDetail.retry_count
                  ? t('workflowOrchestration.editor.effectiveRetryValue', '{count} 次，间隔 {seconds} 秒', { count: atomDetail.retry_count, seconds: atomDetail.retry_delay_seconds || 0 })
                  : t('workflowOrchestration.editor.noAutomaticRetry', '不自动重试'),
            },
            {
              key: 'idempotent',
              label: t('workflowOrchestration.atom.idempotent', '幂等'),
              children: atomDetail.idempotent === undefined
                ? '--'
                : atomDetail.idempotent
                  ? t('common.yes', '是')
                  : t('common.no', '否'),
            },
          ]}
        />
      </OperateModal>
    ) : null}
    <Drawer
      title={t('workflowOrchestration.editor.versionRecordsPlain', '流程版本记录')}
      width={660}
      open={versionsOpen}
      onClose={() => { versionsRequestCoordinator.invalidate(); setVersionsOpen(false); }}
    >
      <Spin spinning={versionsLoading}>
        {versions.length ? (
          <Timeline
            className="mt-1 px-1"
            items={versions.map((item) => {
              const isCurrent = item.version === workflow.current_version;
              return {
                key: String(item.id),
                color: isCurrent ? 'blue' : 'gray',
                children: (
                  <div className="flex items-start justify-between gap-4 pb-1">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-[var(--color-text-1)]">v{item.version}</span>
                        {isCurrent ? <Tag className="!m-0" color="blue">{t('workflowOrchestration.editor.currentPublishedVersion', '当前发布版本')}</Tag> : null}
                      </div>
                      <div className="mt-1 text-xs text-[var(--color-text-3)]">
                        {item.created_by || '--'}
                        {' · '}
                        {item.created_at ? convertToLocalizedTime(item.created_at) : '--'}
                        {' · '}
                        {t('workflowOrchestration.editor.executionCount', '{count} 次执行', { count: item.execution_count ?? '--' })}
                      </div>
                    </div>
                    {!formReadOnly ? (
                      <WorkflowPermission operation="Edit" instancePermissions={workflow.permission}>
                        <Popconfirm
                          title={t('workflowOrchestration.editor.restoreConfirm', '基于 v{version} 覆盖当前草稿？', { version: item.version })}
                          description={t('workflowOrchestration.editor.restoreHint', '当前发布版本和历史执行不受影响。')}
                          onConfirm={() => void restoreVersion(item.version)}
                        >
                          <Button type="link" size="small" className="h-auto shrink-0 px-0">
                            {t('workflowOrchestration.editor.createDraftFromVersion', '恢复草稿')}
                          </Button>
                        </Popconfirm>
                      </WorkflowPermission>
                    ) : null}
                  </div>
                ),
              };
            })}
          />
        ) : (
          <Empty description={t('workflowOrchestration.editor.noPublishedVersions', '尚未发布版本')} />
        )}
      </Spin>
    </Drawer>
    <ExecutionDetailDrawer
      executionId={debugExecution?.id}
      open={Boolean(debugExecution && debugDrawerOpen)}
      onClose={() => setDebugDrawerOpen(false)}
      onExecutionChanged={() => {
        if (!debugExecution) return;
        void refreshDebugCanvas(debugExecution.id).catch(() => undefined);
      }}
      onRerunStarted={(executionId) => {
        setDebugExecution((current) => current ? { ...current, id: executionId, status: 'QUEUED' } : current);
        setDebugNodeStates({});
        setDebugDrawerOpen(true);
        void refreshDebugCanvas(executionId).catch(() => undefined);
      }}
    />
  </main>;
}
