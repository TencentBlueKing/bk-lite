import type { ConditionConfiguration } from './condition-dsl';
import { conditionSaveIssues } from './condition-dsl';
import type { ConductorDefinition, ConductorTask, ExecutionNodeState } from './types';

export const EXPLICIT_JOIN_NAME = 'join';
export const JOIN_TIMEOUT_MIN_SECONDS = 1;
export const JOIN_TIMEOUT_MAX_SECONDS = 604800;
export const DEFAULT_JOIN_TIMEOUT_SECONDS = 1800;

export type JoinLaneStatus = 'pending' | 'ready' | 'timed_out';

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

export function configureJoinTask(definition: ConductorDefinition, reference: string, timeoutSeconds: number): ConductorDefinition {
  return {
    ...definition,
    tasks: definition.tasks.map((task) => {
      if (task.taskReferenceName !== reference) return task;
      if (!isExplicitJoinTask(task)) throw new Error('选中的节点不是汇聚');
      return {
        ...task,
        timeoutSeconds,
        timeoutPolicy: 'TIME_OUT_WF' as const,
        inputParameters: { ...(task.inputParameters || {}), timeoutSeconds },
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

function exclusiveConditionExit(
  start: string,
  incoming: Map<string, CanvasEdgeRef[]>,
  conditionIds: Set<string>,
): { conditionId: string; handle: string } | undefined {
  let current = start;
  const seen = new Set<string>();
  while (!seen.has(current)) {
    seen.add(current);
    const edges = incoming.get(current) || [];
    if (edges.length !== 1) return undefined;
    const edge = edges[0];
    if (conditionIds.has(edge.source) && edge.sourceHandle) return { conditionId: edge.source, handle: String(edge.sourceHandle) };
    current = edge.source;
  }
  return undefined;
}

/** 同一条件节点的多条互斥出口不能汇入同一个全到齐汇聚。 */
export function mutexJoinIssues(definition: ConductorDefinition, edges: CanvasEdgeRef[]): string[] {
  const conditionIds = new Set(definition.tasks.filter((task) => task.type === 'SWITCH' && task.name === 'condition').map((task) => task.taskReferenceName));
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
        continue;
      }
      const exclusive = exclusiveConditionExit(edge.source, incoming, conditionIds);
      if (exclusive) exits.push(exclusive);
    }
    const handles = new Map<string, Set<string>>();
    for (const exit of exits) {
      const bucket = handles.get(exit.conditionId) || new Set<string>();
      bucket.add(exit.handle);
      handles.set(exit.conditionId, bucket);
    }
    for (const [conditionId, bucket] of handles) {
      if (bucket.size > 1) issues.push(`汇聚节点 ${joinId} 不能接入条件节点 ${conditionId} 的多条互斥出口`);
    }
  }
  return issues;
}

export function explicitJoinSaveIssues(definition: ConductorDefinition, edges: CanvasEdgeRef[]): string[] {
  const issues: string[] = [];
  for (const task of definition.tasks) {
    if (!isExplicitJoinTask(task)) continue;
    const reference = task.taskReferenceName;
    const incoming = edges.filter((edge) => edge.target === reference);
    const outgoing = edges.filter((edge) => edge.source === reference);
    if (incoming.length < 2) issues.push(`汇聚节点 ${reference} 至少需要两条入边`);
    if (outgoing.length > 1) issues.push(`汇聚节点 ${reference} 只能有一条出边`);
    if (joinTimeoutSeconds(task) === undefined) issues.push(`汇聚节点 ${reference} 必须配置 1 到 ${JOIN_TIMEOUT_MAX_SECONDS} 秒的超时，超时后失败`);
    if (task.timeoutPolicy && task.timeoutPolicy !== 'TIME_OUT_WF') issues.push(`汇聚节点 ${reference} 超时后只能失败`);
  }
  issues.push(...mutexJoinIssues(definition, edges));
  return issues;
}

export function collectCanvasControlIssues(
  definition: ConductorDefinition,
  metadata: { edges?: CanvasEdgeRef[]; condition_nodes?: Record<string, ConditionConfiguration> },
): string[] {
  const edges = metadata.edges || [];
  const issues: string[] = [];
  for (const [reference, config] of Object.entries(metadata.condition_nodes || {})) {
    if (!definition.tasks.some((task) => task.taskReferenceName === reference)) continue;
    for (const issue of conditionSaveIssues(config)) issues.push(`条件节点 ${reference}：${issue}`);
  }
  issues.push(...explicitJoinSaveIssues(definition, edges));
  return issues;
}

export function joinLaneStatus(upstream: ExecutionNodeState | undefined, joinState: ExecutionNodeState | undefined): JoinLaneStatus {
  if (upstream === 'SUCCESS' || upstream === 'WARNING') return 'ready';
  if (joinState === 'TIMED_OUT') return 'timed_out';
  return 'pending';
}
