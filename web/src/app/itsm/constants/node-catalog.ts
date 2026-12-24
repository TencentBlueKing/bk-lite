import type { NodeActionDisplay } from '../types';

export interface CatalogNode {
  type: string;
  label: string;
  group: string;
  actions?: string[];
}

export const NODE_GROUPS: Array<{ id: string; name: string; items: CatalogNode[] }> = [
  {
    id: 'event',
    name: '起止',
    items: [
      { type: 'start', label: '开始', group: 'event' },
      { type: 'end', label: '结束', group: 'event' },
    ],
  },
  {
    id: 'basic',
    name: '基础',
    items: [
      { type: 'submit', label: '提单节点', group: 'basic', actions: ['submit', 'save', 'template'] },
      { type: 'approval', label: '审批节点', group: 'basic', actions: ['approve', 'reject'] },
      { type: 'manual', label: '手动节点', group: 'basic', actions: ['submit', 'claim'] },
      { type: 'auto', label: '自动节点', group: 'basic', actions: ['retry', 'manual_run'] },
      { type: 'decision', label: '决策节点', group: 'basic' },
      { type: 'notice', label: '发送通知', group: 'basic' },
    ],
  },
  {
    id: 'gateway',
    name: '网关',
    items: [
      { type: 'parallel', label: '并行网关', group: 'gateway' },
      { type: 'branch', label: '分支网关', group: 'gateway' },
      { type: 'parallel_condition', label: '并行条件网关', group: 'gateway' },
      { type: 'converge', label: '汇聚网关', group: 'gateway' },
    ],
  },
  {
    id: 'dispatch',
    name: '派单',
    items: [
      { type: 'manual_trigger', label: '手动触发', group: 'dispatch', actions: ['submit', 'save'] },
      { type: 'rule_trigger', label: '规则组触发', group: 'dispatch' },
      { type: 'auto_dispatch', label: '自动派单', group: 'dispatch' },
    ],
  },
  {
    id: 'subprocess',
    name: '子流程',
    items: [
      { type: 'subprocess', label: '子流程', group: 'subprocess' },
      { type: 'subprocess_submit', label: '子流程提交', group: 'subprocess' },
      { type: 'subprocess_handle', label: '子流程处理', group: 'subprocess', actions: ['submit', 'claim'] },
    ],
  },
  {
    id: 'knowledge',
    name: '知识',
    items: [
      { type: 'knowledge', label: '知识发布', group: 'knowledge' },
    ],
  },
];

export const NODE_PALETTE = NODE_GROUPS.flatMap((group) => group.items);

export const nodeLabelId = (type: string) => `itsm.node.${['exclusive', 'branch_condition'].includes(type) ? 'branch' : type}`;
export const nodeGroupId = (name: string) => `itsm.nodeGroup.${name}`;

export const NODE_ACTIONS = [
  { label: '撤回（提单人）', value: 'withdraw' },
  { label: '催办（提单人）', value: 'urge' },
  { label: '挂起 / 恢复', value: 'suspend' },
  { label: '响应', value: 'respond' },
  { label: '关闭', value: 'close' },
  { label: '终止', value: 'terminate' },
  { label: '回退', value: 'return' },
  { label: '转交', value: 'transfer' },
  { label: '提交', value: 'submit' },
  { label: '保存草稿', value: 'save' },
  { label: '保存模板', value: 'template' },
  { label: '同意', value: 'approve' },
  { label: '拒绝', value: 'reject' },
  { label: '认领', value: 'claim' },
  { label: '重试', value: 'retry' },
  { label: '手动执行', value: 'manual_run' },
];

const nodeActionLabels = new Map(NODE_ACTIONS.map(({ value, label }) => [value, label]));
const ticketActionLabels = new Map(Object.entries({ reject: '驳回', save: '保存', withdraw: '撤回', urge: '催办', suspend: '挂起', resume: '恢复', reopen: '重新打开' }));

type Translate = (id: string, defaultMessage?: string) => string;

export const nodeActionLabel = (action: string, t?: Translate) => {
  const fallback = nodeActionLabels.get(action);
  return fallback && t ? t(`itsm.action.${action}`, fallback) : fallback ?? action;
};
export const ticketActionLabel = (action: string, t?: Translate) => {
  const fallback = ticketActionLabels.get(action);
  return fallback && t ? t(`itsm.ticketAction.${action}`, fallback) : fallback ?? nodeActionLabel(action, t);
};
export const displayActionLabel = ({ action, label }: NodeActionDisplay, defaultLabel = nodeActionLabel) => label?.trim() || defaultLabel(action);

export function readNodeActionDisplay(value: unknown): NodeActionDisplay[] {
  if (!Array.isArray(value)) return [];
  return value.filter(row => typeof row?.action === 'string' && (row.label === undefined || typeof row.label === 'string'));
}

export function orderedNodeActions(actions: string[], display: NodeActionDisplay[] = []) {
  const presentation = new Map(display.map(row => [row.action, row]));
  const order = new Set([...presentation.keys(), ...actions]);
  const enabled = new Set(actions);
  return [...order].filter(action => enabled.has(action)).map(action => presentation.get(action) ?? { action });
}

export function runningNodeLabel(type: string, t?: Translate) {
  return ['call', 'subprocess', 'subprocess_submit'].includes(type)
    ? t?.('itsm.nodeRunning.subprocess', '等待子流程办理') ?? '等待子流程办理'
    : t?.('itsm.nodeRunning.running', '执行中') ?? '执行中';
}
