import type { FilterValue, UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { InputControlConfig } from '@/app/ops-analysis/types/dataSource';
import { APPLICATION_TOPOLOGY_DEPTH_FILTER_ID, APPLICATION_TOPOLOGY_FILTER_ID } from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';
import { normalizeInputConfig } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { collectQueryParamRefs, stableStringify } from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import { optionsSourceCoreKey } from '@/app/ops-analysis/utils/optionsSourceIdentity';
import { ROOM3D_FILTER_ID } from '@/app/ops-analysis/utils/room3DScreenFilter';
import { isMultipleSelectInputConfig } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';

const FILTER_ID_PREFIX = '@ds:';

export interface DatasourceIdentitySource {
  is_build_in?: boolean;
  build_in_key?: string | null;
  portable_key?: string | null;
}

export interface ParsedDatasourceFilterId {
  handle: string;
  legacyId: string;
}

/** 内置用 build_in_key，自建用 portable_key。没有稳定身份时不拿数字主键充数。 */
export const datasourceSourceHandle = (
  source: DatasourceIdentitySource,
): string | undefined => {
  const builtin = source.build_in_key?.trim();
  const portable = source.portable_key?.trim();
  if (source.is_build_in && builtin) return `builtin::${builtin}`;
  if (portable) return `portable::${portable}`;
  if (builtin) return `builtin::${builtin}`;
  return undefined;
};

export const datasourceFilterId = (
  handle: string,
  name: string,
  type: string,
): string => `${FILTER_ID_PREFIX}${encodeURIComponent(handle)}:${name}__${type}`;

export const legacyFilterId = (name: string, type: string): string => `${name}__${type}`;

export const parseDatasourceFilterId = (
  id: string,
): ParsedDatasourceFilterId | undefined => {
  if (!id.startsWith(FILTER_ID_PREFIX)) return undefined;
  const rest = id.slice(FILTER_ID_PREFIX.length);
  const separator = rest.indexOf(':');
  if (separator <= 0) return undefined;
  const handle = decodeURIComponent(rest.slice(0, separator));
  const legacyId = rest.slice(separator + 1);
  if (!handle || !legacyId.includes('__')) return undefined;
  return { handle, legacyId };
};

export const isSceneFilterId = (id: string): boolean =>
  id === ROOM3D_FILTER_ID
  || id === APPLICATION_TOPOLOGY_FILTER_ID
  || id === APPLICATION_TOPOLOGY_DEPTH_FILTER_ID;

const hash8 = (value: string): string => {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
};

/** 标题和链接里的区分段。不用数据源名称，名称里可以有空格。 */
export const filterSourceMarker = (id: string): string => {
  const parsed = parseDatasourceFilterId(id);
  if (parsed) return hash8(parsed.handle);
  if (id === ROOM3D_FILTER_ID) return hash8('scene:room3D');
  if (id === APPLICATION_TOPOLOGY_FILTER_ID || id === APPLICATION_TOPOLOGY_DEPTH_FILTER_ID) {
    return hash8(`scene:${id}`);
  }
  return hash8(id);
};

export const isEmptyFilterDefault = (value: FilterValue | undefined): boolean =>
  value == null || value === '' || (Array.isArray(value) && value.length === 0);

const dynamicRefs = (definition: UnifiedFilterDefinition): string[] => {
  const config = normalizeInputConfig(definition);
  if (!config || (config.control !== 'select' && config.control !== 'radio')) return [];
  if (config.optionsSource.type !== 'dynamic') return [];
  return collectQueryParamRefs(config.optionsSource.queryParams);
};

const matchesFilterRef = (item: UnifiedFilterDefinition, ref: string) =>
  item.id === ref || item.key === ref || legacyFilterId(item.key, item.type) === ref;

/** 同一数据源下能对上的上游优先。对不上再接受唯一的 id 或唯一的参数名。 */
const resolveUpstreamDefinition = (
  owner: UnifiedFilterDefinition,
  ref: string,
  definitions: UnifiedFilterDefinition[],
): UnifiedFilterDefinition | undefined => {
  const enabled = definitions.filter((item) => item.enabled !== false);
  const ownerHandle = parseDatasourceFilterId(owner.id)?.handle;
  if (ownerHandle) {
    const owned = enabled.filter((item) =>
      parseDatasourceFilterId(item.id)?.handle === ownerHandle && matchesFilterRef(item, ref));
    if (owned.length === 1) return owned[0];
    if (owned.length > 1) return undefined;
  }
  const exact = enabled.find((item) => item.id === ref);
  if (exact) return exact;
  const byKey = enabled.filter((item) => matchesFilterRef(item, ref));
  return byKey.length === 1 ? byKey[0] : undefined;
};

const leafSignature = (definition: UnifiedFilterDefinition): string => {
  const config: InputControlConfig | undefined = normalizeInputConfig(definition);
  return stableStringify({
    key: definition.key,
    type: definition.type,
    control: config?.control ?? definition.type,
    options: optionsSourceCoreKey(definition),
    multiple: isMultipleSelectInputConfig(config),
    name: definition.name?.trim() ?? '',
    enabled: definition.enabled !== false,
    default: isEmptyFilterDefault(definition.defaultValue) ? null : definition.defaultValue,
  });
};

/** 查看栏合并用。上游先解析到实际筛选，再比那一行的配置，不比存下来的引用文字。 */
export const filterPresentationKey = (
  definition: UnifiedFilterDefinition,
  definitions: UnifiedFilterDefinition[],
  seen: Set<string> = new Set(),
): string => {
  if (seen.has(definition.id)) return `cycle:${leafSignature(definition)}`;
  seen.add(definition.id);
  const upstream = dynamicRefs(definition).map((ref) => {
    const resolved = resolveUpstreamDefinition(definition, ref, definitions);
    return resolved
      ? filterPresentationKey(resolved, definitions, seen)
      : `missing:${ref}`;
  }).join(',');
  seen.delete(definition.id);
  return `${leafSignature(definition)}|up:${upstream}`;
};

export interface FilterDisplayGroup {
  ids: string[];
  definition: UnifiedFilterDefinition;
}

export const groupFiltersForDisplay = (
  definitions: UnifiedFilterDefinition[],
): FilterDisplayGroup[] => {
  const groups: FilterDisplayGroup[] = [];
  const indexByKey = new Map<string, number>();
  definitions.forEach((definition) => {
    const key = filterPresentationKey(definition, definitions);
    const existing = indexByKey.get(key);
    if (existing === undefined) {
      indexByKey.set(key, groups.length);
      groups.push({ ids: [definition.id], definition });
      return;
    }
    groups[existing].ids.push(definition.id);
  });
  return groups;
};

export const inheritSplitFilterValues = <T>(
  definitions: Array<{ id: string }>,
  values: Record<string, T>,
): Record<string, T> => {
  const next: Record<string, T> = { ...values };
  definitions.forEach((definition) => {
    if (Object.prototype.hasOwnProperty.call(next, definition.id)) return;
    const parsed = parseDatasourceFilterId(definition.id);
    if (!parsed) return;
    if (Object.prototype.hasOwnProperty.call(values, parsed.legacyId)) {
      next[definition.id] = values[parsed.legacyId];
    }
  });
  return next;
};

export interface FilterSourceColumn {
  label: string;
  path?: string;
}

export const filterSourceColumn = (
  definition: UnifiedFilterDefinition,
  definitions: UnifiedFilterDefinition[],
  dataSources: Array<DatasourceIdentitySource & { name?: string; rest_api?: string }>,
  labels: { room: string; topology: string },
): FilterSourceColumn => {
  const parsed = parseDatasourceFilterId(definition.id);
  if (!parsed) {
    if (definition.id === ROOM3D_FILTER_ID) return { label: labels.room };
    if (
      definition.id === APPLICATION_TOPOLOGY_FILTER_ID
      || definition.id === APPLICATION_TOPOLOGY_DEPTH_FILTER_ID
    ) {
      return { label: labels.topology };
    }
    return { label: '' };
  }
  const source = dataSources.find((item) => datasourceSourceHandle(item) === parsed.handle);
  const label = source?.name?.trim() || source?.rest_api?.trim() || '';
  const path = source?.rest_api?.trim() || '';
  const handlesWithName = new Set<string>();
  definitions.forEach((item) => {
    const itemParsed = parseDatasourceFilterId(item.id);
    if (!itemParsed) return;
    const itemSource = dataSources.find((candidate) => datasourceSourceHandle(candidate) === itemParsed.handle);
    const itemLabel = itemSource?.name?.trim() || itemSource?.rest_api?.trim() || '';
    if (itemLabel === label) handlesWithName.add(itemParsed.handle);
  });
  return {
    label,
    path: handlesWithName.size > 1 && path && path !== label ? path : undefined,
  };
};
