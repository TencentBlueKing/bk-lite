import type {
  ApplicationResourceNode,
  ApplicationResourceTopologyData,
} from '@/app/cmdb/types/applicationResourceOverview';

/** 内置默认展示带 id（也是顶层系统根之外的默认 4 层）。 */
export const DEFAULT_BAND_IDS = ['service', 'host', 'appService', 'infrastructure'] as const;

/** 默认层键（含系统根），向后兼容旧代码引用。 */
export const LAYER_KEYS = ['root', ...DEFAULT_BAND_IDS] as const;

/** 层键放宽为字符串，支持组织自定义层 id。 */
export type LayerKey = string;

export const MODEL_APP_TOPO_LAYERS = [
  'system',
  'service',
  'host',
  'appService',
  'infrastructure',
  'none',
] as const;

export type ModelAppTopoLayer = string;

const MODEL_LAYER_SET = new Set<string>(MODEL_APP_TOPO_LAYERS);
const DEFAULT_BAND_SET = new Set<string>(DEFAULT_BAND_IDS);
const IDENTIFIER_RE = /^[A-Za-z][A-Za-z0-9_]*$/;
const HOST_LAYER_MODEL_RE = /(_vm|_ecs|_cvm|_ec2)$/;

export function isModelAppTopoLayer(value: unknown): value is ModelAppTopoLayer {
  return typeof value === 'string' && (MODEL_LAYER_SET.has(value) || IDENTIFIER_RE.test(value));
}

/** 从组织层配置生成有序带键：系统根固定在前，其后按配置顺序。 */
export function buildBandKeys(layers: Array<{ layer_id: string }> | null | undefined): string[] {
  const ids = (layers || [])
    .map((layer) => layer.layer_id)
    .filter((id) => Boolean(id) && id !== 'system' && id !== 'none');
  return ['root', ...(ids.length ? ids : [...DEFAULT_BAND_IDS])];
}

function bandOrNull(id: string, bandIds: Set<string>): string | null {
  return bandIds.has(id) ? id : null;
}

export function resolveLayer(
  topology: ApplicationResourceTopologyData,
  node: ApplicationResourceNode,
  rootNode: ApplicationResourceNode,
  bandIds: Set<string> = DEFAULT_BAND_SET,
): LayerKey | null {
  if (node.id === rootNode.id) return 'root';
  if (node.app_topo_layer === 'none') return null;
  if (node.app_topo_layer === 'system' || node.model_id === 'system') return 'root';
  if (typeof node.app_topo_layer === 'string' && bandIds.has(node.app_topo_layer)) {
    return node.app_topo_layer;
  }
  if (node.category === 'application' || node.model_id === 'application') return bandOrNull('service', bandIds);
  if (
    node.model_id === 'host' ||
    node.model_id === 'manageone_server' ||
    HOST_LAYER_MODEL_RE.test(node.model_id || '')
  ) {
    return bandOrNull('host', bandIds);
  }
  if (
    node.category === 'middleware' ||
    node.category === 'database' ||
    node.category === 'cache' ||
    node.category === 'message_queue'
  ) {
    return bandOrNull('appService', bandIds);
  }
  if (node.category === 'hardware' || node.category === 'rack_room') {
    return bandOrNull('infrastructure', bandIds);
  }
  return null;
}

/** 系统层根节点取跳数最近的应用系统，不是当前打开的实例。 */
export function resolveRootNode(topology: ApplicationResourceTopologyData): ApplicationResourceNode {
  const systemNode = [...(topology.nodes || [])]
    .filter((node) => node.model_id === 'system')
    .sort((left, right) => left.hop - right.hop || left.name.localeCompare(right.name))[0];
  return systemNode || topology.center;
}