import type { ConditionConfiguration } from './condition-dsl';
import { conditionSaveIssues } from './condition-dsl';
import type { ConductorDefinition, ConductorTask, ExecutionNodeState } from './types';

export const EXPLICIT_JOIN_NAME = 'join';
export const JOIN_TIMEOUT_MIN_SECONDS = 1;
export const JOIN_TIMEOUT_MAX_SECONDS = 604800;
export const DEFAULT_JOIN_TIMEOUT_SECONDS = 1800;

export type JoinLaneStatus = 'idle' | 'pending' | 'ready' | 'failed' | 'timed_out';

export interface JoinLaneStatusText {
  id: string;
  fallback: string;
  className: string;
}

const JOIN_LANE_STATUS_TEXT: Record<Exclude<JoinLaneStatus, 'idle'>, JoinLaneStatusText> = {
  pending: {
    id: 'workflowOrchestration.editor.joinLanePending',
    fallback: '未就绪',
    className: 'text-[var(--color-text-3)]',
  },
  ready: {
    id: 'workflowOrchestration.editor.joinLaneReady',
    fallback: '已就绪',
    className: 'text-[var(--color-success)]',
  },
  failed: {
    id: 'workflowOrchestration.editor.joinLaneFailed',
    fallback: '失败',
    className: 'text-[var(--color-fail)]',
  },
  timed_out: {
    id: 'workflowOrchestration.editor.joinLaneTimedOut',
    fallback: '超时',
    className: 'text-[var(--color-warning)]',
  },
};

/** 还没开始调试或运行时不展示状态。开始之后才返回未就绪、已就绪、失败或超时。 */
export function joinLaneStatusPresentation(status: JoinLaneStatus): JoinLaneStatusText | null {
  if (status === 'idle') return null;
  return JOIN_LANE_STATUS_TEXT[status];
}

function canvasNodeTitle(nodeTitles: Record<string, string> | undefined, reference: string): string {
  const stored = nodeTitles?.[reference];
  if (typeof stored === 'string' && stored.trim()) return stored.trim();
  return reference;
}

export function mutexJoinMessage(joinId: string, conditionId: string, nodeTitles?: Record<string, string>): string {
  const joinTitle = canvasNodeTitle(nodeTitles, joinId);
  const conditionTitle = canvasNodeTitle(nodeTitles, conditionId);
  return `汇聚『${joinTitle}』不能同时接入『${conditionTitle}』的多条互斥出口。请让各支路分别连到同一个业务节点，不要用汇聚节点等互斥出口。`;
}

export interface JoinLane {
  id: string;
  label: string;
  status: JoinLaneStatus;
}

export interface CanvasEdgeRef {
  source: string;
  target: string;
  sourceHandle?: string | null;
}

export function isExplicitJoinTask(task: Pick<ConductorTask, 'type' | 'name' | 'taskReferenceName'> | undefined): boolean {
  return Boolean(task && task.type === 'JOIN' && task.name === EXPLICIT_JOIN_NAME && !task.taskReferenceName.startsWith('__auto_'));
}

export function joinTimeoutSeconds(task: ConductorTask): number | undefined {
  const candidates = [task.timeoutSeconds, task.inputParameters?.timeoutSeconds];
  for (const value of candidates) {
    if (typeof value === 'number' && Number.isInteger(value) && value >= JOIN_TIMEOUT_MIN_SECONDS && value <= JOIN_TIMEOUT_MAX_SECONDS) {
      return value;
    }
  }
  return undefined;
}

export type JoinTimeoutPolicy = 'TIME_OUT_WF' | 'ALERT_ONLY' | 'CONTINUE';

export function joinTimeoutPolicy(task: ConductorTask): JoinTimeoutPolicy {
  const value = task.inputParameters?.timeoutPolicy ?? task.timeoutPolicy;
  if (value === 'ALERT_ONLY' || value === 'CONTINUE' || value === 'TIME_OUT_WF') return value;
  return 'TIME_OUT_WF';
}

export function configureJoinTask(
  definition: ConductorDefinition,
  reference: string,
  timeoutSeconds: number,
  timeoutPolicy: JoinTimeoutPolicy = 'TIME_OUT_WF',
): ConductorDefinition {
  return {
    ...definition,
    tasks: definition.tasks.map((task) => {
      if (task.taskReferenceName !== reference) return task;
      if (!isExplicitJoinTask(task)) throw new Error('选中的节点不是汇聚');
      return {
        ...task,
        timeoutSeconds,
        timeoutPolicy,
        optional: timeoutPolicy === 'CONTINUE',
        permissive: timeoutPolicy === 'ALERT_ONLY',
        inputParameters: { ...(task.inputParameters || {}), timeoutSeconds, timeoutPolicy },
      };
    }),
  };
}

/** 画布入边即编译期 joinOn 的直接上游。发布时编译器会按支路终点再写一次。 */
export function syncExplicitJoinTasks(definition: ConductorDefinition, edges: CanvasEdgeRef[]): ConductorDefinition {
  const joins = new Set(definition.tasks.filter(isExplicitJoinTask).map((task) => task.taskReferenceName));
  if (!joins.size) return definition;
  const incoming = new Map<string, string[]>();
  for (const reference of joins) incoming.set(reference, []);
  for (const edge of edges) {
    const bucket = incoming.get(edge.target);
    if (!bucket || bucket.includes(edge.source)) continue;
    bucket.push(edge.source);
  }
  return {
    ...definition,
    tasks: definition.tasks.map((task) => {
      const joinOn = incoming.get(task.taskReferenceName);
      if (!joinOn) return task;
      return { ...task, joinOn };
    }),
  };
}

function conditionExitsOnChain(
  start: string,
  incoming: Map<string, CanvasEdgeRef[]>,
  conditionIds: Set<string>,
): Array<{ conditionId: string; handle: string }> {
  const found: Array<{ conditionId: string; handle: string }> = [];
  let current = start;
  const seen = new Set<string>();
  while (!seen.has(current)) {
    seen.add(current);
    const edges = incoming.get(current) || [];
    if (edges.length !== 1) break;
    const edge = edges[0];
    if (conditionIds.has(edge.source) && edge.sourceHandle) found.push({ conditionId: edge.source, handle: String(edge.sourceHandle) });
    current = edge.source;
  }
  return found;
}

/** 同一条件节点的多条互斥出口不能汇入同一个全到齐汇聚。 */
export function mutexJoinIssues(
  definition: ConductorDefinition,
  edges: CanvasEdgeRef[],
  nodeTitles?: Record<string, string>,
): string[] {
  const conditionIds = new Set(definition.tasks.filter((task) => task.type === 'SWITCH').map((task) => task.taskReferenceName));
  const joins = definition.tasks.filter(isExplicitJoinTask).map((task) => task.taskReferenceName);
  if (!conditionIds.size || !joins.length) return [];
  const incoming = new Map<string, CanvasEdgeRef[]>();
  for (const edge of edges) {
    const bucket = incoming.get(edge.target) || [];
    bucket.push(edge);
    incoming.set(edge.target, bucket);
  }
  const issues: string[] = [];
  for (const joinId of joins) {
    const exits: Array<{ conditionId: string; handle: string }> = [];
    for (const edge of incoming.get(joinId) || []) {
      if (conditionIds.has(edge.source) && edge.sourceHandle) {
        exits.push({ conditionId: edge.source, handle: String(edge.sourceHandle) });
      }
      exits.push(...conditionExitsOnChain(edge.source, incoming, conditionIds));
    }
    const handles = new Map<string, Set<string>>();
    for (const exit of exits) {
      const bucket = handles.get(exit.conditionId) || new Set<string>();
      bucket.add(exit.handle);
      handles.set(exit.conditionId, bucket);
    }
    for (const [conditionId, bucket] of handles) {
      if (bucket.size > 1) issues.push(mutexJoinMessage(joinId, conditionId, nodeTitles));
    }
  }
  return issues;
}

export function explicitJoinSaveIssues(
  definition: ConductorDefinition,
  edges: CanvasEdgeRef[],
  nodeTitles?: Record<string, string>,
): string[] {
  const issues: string[] = [];
  for (const task of definition.tasks) {
    if (!isExplicitJoinTask(task)) continue;
    const reference = task.taskReferenceName;
    const incoming = edges.filter((edge) => edge.target === reference);
    const outgoing = edges.filter((edge) => edge.source === reference);
    if (incoming.length < 2) issues.push(`汇聚节点 ${reference} 至少需要两条入边`);
    if (outgoing.length > 1) issues.push(`汇聚节点 ${reference} 只能有一条出边`);
    if (joinTimeoutSeconds(task) === undefined) issues.push(`汇聚节点 ${reference} 必须配置 1 到 ${JOIN_TIMEOUT_MAX_SECONDS} 秒的超时`);
    const policy = task.inputParameters?.timeoutPolicy ?? task.timeoutPolicy;
    if (policy && !['TIME_OUT_WF', 'ALERT_ONLY', 'CONTINUE'].includes(String(policy))) issues.push(`汇聚节点 ${reference} 的超时策略只能是失败、告警或继续`);
  }
  issues.push(...mutexJoinIssues(definition, edges, nodeTitles));
  return issues;
}

export function collectCanvasControlIssues(
  definition: ConductorDefinition,
  metadata: {
    edges?: CanvasEdgeRef[];
    condition_nodes?: Record<string, ConditionConfiguration>;
    node_titles?: Record<string, string>;
  },
): string[] {
  const edges = metadata.edges || [];
  const issues: string[] = [];
  for (const [reference, config] of Object.entries(metadata.condition_nodes || {})) {
    if (!definition.tasks.some((task) => task.taskReferenceName === reference)) continue;
    for (const issue of conditionSaveIssues(config)) issues.push(`条件节点 ${reference}：${issue}`);
  }
  issues.push(...explicitJoinSaveIssues(definition, edges, metadata.node_titles));
  return issues;
}

export function disambiguateRepeatedLabels(labels: string[]): string[] {
  const counts = new Map<string, number>();
  labels.forEach((label) => counts.set(label, (counts.get(label) || 0) + 1));
  const seen = new Map<string, number>();
  return labels.map((label) => {
    if ((counts.get(label) || 0) < 2) return label;
    const next = (seen.get(label) || 0) + 1;
    seen.set(label, next);
    return `${label} ${next}`;
  });
}

export function executionJoinLanes(
  joinOn: unknown,
  nodes: Array<{ reference: string; name: string; state: ExecutionNodeState }>,
  joinState: ExecutionNodeState | undefined,
): JoinLane[] {
  if (!Array.isArray(joinOn)) return [];
  const ids = joinOn.filter((item): item is string => typeof item === 'string' && item.length > 0 && !item.startsWith('__auto_'));
  const labels = disambiguateRepeatedLabels(ids.map((id) => nodes.find((node) => node.reference === id)?.name || id));
  return ids.map((id, index) => ({
    id,
    label: labels[index] || id,
    status: joinLaneStatus(nodes.find((node) => node.reference === id)?.state, joinState, true),
  }));
}

export function joinLaneStatus(
  upstream: ExecutionNodeState | undefined,
  joinState: ExecutionNodeState | undefined,
  runStarted = true,
): JoinLaneStatus {
  if (!runStarted) return 'idle';
  if (upstream === 'SUCCESS' || upstream === 'WARNING') return 'ready';
  if (upstream === 'TIMED_OUT' || joinState === 'TIMED_OUT') return 'timed_out';
  if (upstream === 'FAILED') return 'failed';
  return 'pending';
}
