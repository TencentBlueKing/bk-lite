import type {
  FilterBindings,
  FilterValue,
  LayoutItem,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type {
  ConditionFilterValue,
  InputControlConfig,
  ParamItem,
  PromqlQueryRows,
} from '@/app/ops-analysis/types/dataSource';
import {
  isBindableDataSourceParamType,
  type BindableDataSourceParamType,
} from '@/app/ops-analysis/utils/dataSourceParamContract';
import { normalizeInputConfig } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import {
  optionsSourceCoreKey,
  optionsSourceIdentity,
  optionsSourceIdentityKey,
  optionsSourceSummary,
  type OptionsSourceIdentity,
} from '@/app/ops-analysis/utils/optionsSourceIdentity';
import { migrateParamItemsFromStringList } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';
import { readWidgetQuerySources } from '@/app/ops-analysis/composedLineBar/querySources';
import {
  datasourceFilterId,
  datasourceSourceHandle,
  legacyFilterId,
  parseDatasourceFilterId,
  type DatasourceIdentitySource,
} from '@/app/ops-analysis/utils/filterSourceIdentity';

export interface FilterParamScanInput {
  name: string;
  type: BindableDataSourceParamType;
  alias?: string;
  defaultValue?: FilterValue;
  inputConfig?: InputControlConfig;
  inputMode?: string;
  dataSourceLabel?: string;
  sourceHandle?: string;
}

export interface ScannedFilterGroup {
  key: string;
  type: BindableDataSourceParamType;
  componentCount: number;
  sampleAlias: string;
  sampleDefaultValue: FilterValue;
  sampleInputConfig?: InputControlConfig;
  dataSourceLabels: string[];
  identity: OptionsSourceIdentity;
  mergeKey: string;
  sourceHint: string;
}

export type AssignedFilterGroup = ScannedFilterGroup & {
  id: string;
  suggestedName: string;
};

type ReusableFilterDefinition = Pick<
  UnifiedFilterDefinition,
  'id' | 'key' | 'type' | 'inputConfig' | 'inputMode'
>;

export const isBoardSharedFilterDimension = (input: {
  type?: string;
  inputConfig?: InputControlConfig;
  inputMode?: string;
}): boolean => {
  if (input.type === 'timeRange' || input.type === 'dateRange') return true;
  return normalizeInputConfig(input)?.control === 'organization';
};

/** 有稳定数据源身份时按数据源拆开。没有身份时仍是参数名加类型。 */
export const filterMergeKey = (input: FilterParamScanInput): string =>
  input.sourceHandle
    ? datasourceFilterId(input.sourceHandle, input.name, input.type)
    : `${input.name}__${input.type}`;

const pushLabel = (labels: string[], label?: string) => {
  const next = label?.trim();
  if (next && !labels.includes(next)) labels.push(next);
};

export const groupFilterParams = (params: FilterParamScanInput[]): ScannedFilterGroup[] => {
  const grouped = new Map<string, ScannedFilterGroup>();
  params.forEach((param) => {
    const inputConfig = normalizeInputConfig(param);
    const mergeKey = filterMergeKey({ ...param, inputConfig });
    const existing = grouped.get(mergeKey);
    if (existing) {
      existing.componentCount += 1;
      pushLabel(existing.dataSourceLabels, param.dataSourceLabel);
      existing.sourceHint = existing.dataSourceLabels.join(' / ')
        || optionsSourceSummary(existing.sampleInputConfig);
      // 先扫到的 inputConfig 留下。后挂图的异源选项不覆盖。
      return;
    }
    const labels: string[] = [];
    pushLabel(labels, param.dataSourceLabel);
    grouped.set(mergeKey, {
      key: param.name,
      type: param.type,
      componentCount: 1,
      sampleAlias: param.alias || param.name,
      sampleDefaultValue: param.defaultValue ?? null,
      sampleInputConfig: inputConfig,
      dataSourceLabels: labels,
      identity: optionsSourceIdentity(inputConfig),
      mergeKey,
      sourceHint: labels.join(' / ') || optionsSourceSummary(inputConfig),
    });
  });
  return Array.from(grouped.values());
};

export const assignFilterDefinitionIds = (
  groups: ScannedFilterGroup[],
  existing: ReusableFilterDefinition[] = [],
): AssignedFilterGroup[] => groups.map((group) => {
  const id = group.mergeKey;
  const stored = existing.find((item) => item.id === id)
    ?? existing.find((item) => item.id === legacyFilterId(group.key, group.type));
  return {
    ...group,
    id,
    suggestedName: group.sampleAlias,
    sampleInputConfig: stored?.inputConfig ?? group.sampleInputConfig,
  };
});

export const findReusableFilterDefinition = <T extends ReusableFilterDefinition>(
  existing: T[],
  scanned: { id: string; key: string; type: string; inputConfig?: InputControlConfig; inputMode?: string },
): T | undefined => {
  const byId = existing.find((item) => item.id === scanned.id);
  if (byId) return byId;
  const legacy = existing.find((item) => item.id === legacyFilterId(scanned.key, scanned.type));
  if (legacy && scanned.id !== legacy.id) {
    return {
      ...legacy,
      id: scanned.id,
      inputConfig: legacy.inputConfig
        ? structuredClone(legacy.inputConfig)
        : legacy.inputConfig,
    };
  }
  const same = existing.filter((item) => item.key === scanned.key && item.type === scanned.type);
  if (same.length === 1 && scanned.id === legacyFilterId(scanned.key, scanned.type)) return same[0];
  const scannedKey = optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(scanned)));
  return same.find((item) =>
    optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(item))) === scannedKey);
};

const sameNameDefinitions = <T extends { key: string; type: string }>(
  definitions: T[],
  param: { name: string; type?: string },
): T[] => definitions.filter((definition) =>
  definition.key === param.name && definition.type === param.type);

/**
 * 同名多条时只在能唯一对上时返回。
 * 先比完整 identity，再比选项宇宙（忽略 queryParams 写法）。并列则视为真歧义。
 */
interface MatchableFilterDefinition {
  id: string;
  key: string;
  type: string;
  inputConfig?: InputControlConfig;
  inputMode?: string;
}

export const pickMatchingFilterDefinition = <T extends MatchableFilterDefinition>(
  definitions: T[],
  param: Pick<ParamItem, 'name' | 'type' | 'inputConfig' | 'inputMode'>,
  sourceHandle?: string,
): T | undefined => {
  const named = sameNameDefinitions(definitions, param);
  const same = sourceHandle
    ? named.filter((item) => parseDatasourceFilterId(item.id)?.handle === sourceHandle)
    : named;
  if (sourceHandle && same.length === 0) return undefined;
  if (same.length <= 1) return same[0];
  if (isBoardSharedFilterDimension(param) || same.every((item) => isBoardSharedFilterDimension(item))) {
    return same[0];
  }
  const paramKey = optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(param)));
  const exact = same.filter((definition) =>
    optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(definition))) === paramKey);
  if (exact.length === 1) return exact[0];
  if (exact.length > 1) return undefined;
  const paramCore = optionsSourceCoreKey(normalizeInputConfig(param));
  const core = same.filter((definition) =>
    optionsSourceCoreKey(normalizeInputConfig(definition)) === paramCore);
  return core.length === 1 ? core[0] : undefined;
};

export const matchFilterDefinitionForParam = (
  definitions: UnifiedFilterDefinition[],
  param: Pick<ParamItem, 'name' | 'type' | 'inputConfig' | 'inputMode'>,
  sourceHandle?: string,
): UnifiedFilterDefinition | undefined => {
  const picked = pickMatchingFilterDefinition(definitions, param, sourceHandle);
  if (picked || sourceHandle) return picked;
  const same = sameNameDefinitions(definitions, param);
  if (same.length <= 1) return same[0];
  if (isBoardSharedFilterDimension(param) || same.every((item) => isBoardSharedFilterDimension(item))) {
    return same[0];
  }
  const paramKey = optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(param)));
  return same.find((definition) =>
    optionsSourceIdentityKey(optionsSourceIdentity(normalizeInputConfig(definition))) === paramKey);
};

const toScanInput = (
  param: ParamItem & { type: BindableDataSourceParamType },
  dataSourceLabel?: string,
): FilterParamScanInput => ({
  name: param.name,
  type: param.type,
  alias: param.alias_name || param.name,
  defaultValue: (
    param.value
    && typeof param.value === 'object'
    && !Array.isArray(param.value)
    && 'dataVariableId' in param.value
  )
    ? null
    : (param.value as FilterValue) ?? null,
  inputConfig: param.inputConfig,
  inputMode: param.inputMode,
  dataSourceLabel,
});

export interface ScanDataSourceFilterOptions {
  /** 只留下至少一个组件仍在跟随的参数。绑定缺失算跟随，只有显式 false 才排除。 */
  onlyFollowed?: boolean;
}

const readLayoutDataSourceId = (value: unknown): number | undefined => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value !== 'string' || value.trim() === '') return undefined;
  const parsed = parseInt(value, 10);
  return Number.isFinite(parsed) ? parsed : undefined;
};

/**
 * 与画布重算同一条跟随规则：拆分 id 优先，没有再看旧的 name__type。
 * 两条都没有记录时仍算跟随，避免把从未关过的参数藏起来。
 */
const bindingFollowsParam = (
  bindings: FilterBindings | null | undefined,
  targetId: string,
  name: string,
  type: string,
) => {
  if (bindings && targetId in bindings) return bindings[targetId] !== false;
  const previousId = legacyFilterId(name, type);
  if (targetId !== previousId && bindings && previousId in bindings) {
    return bindings[previousId] !== false;
  }
  return true;
};

/** 主包与旧包各有一份 DatasourceItem，扫描只依赖这些字段。 */
export interface ScannableFilterDataSource extends DatasourceIdentitySource {
  id: number;
  name?: string;
  rest_api?: string;
  params?: ReadonlyArray<{
    name: string;
    type?: string;
    alias_name?: string;
    value?: FilterValue | string | number | boolean | Array<string | number> | PromqlQueryRows | [number, number] | ConditionFilterValue | { dataVariableId: string } | null;
    filterType?: string;
    inputMode?: string;
    inputConfig?: InputControlConfig | {
      control?: 'input' | 'select' | 'radio' | 'organization';
      multiple?: boolean;
    };
  }>;
}

export const scanDataSourceFilterParams = (
  layoutItems: Array<Pick<LayoutItem, 'valueConfig'>>,
  dataSources: ReadonlyArray<ScannableFilterDataSource>,
  existing: ReusableFilterDefinition[] = [],
  options: ScanDataSourceFilterOptions = {},
): AssignedFilterGroup[] => {
  const usedDataSourceIds = new Set<number>();
  const bindingsByDataSource = new Map<number, Array<FilterBindings | null | undefined>>();
  layoutItems.forEach((item) => {
    readWidgetQuerySources(item.valueConfig).forEach((source) => {
      const dataSourceId = readLayoutDataSourceId(source.dataSource);
      if (dataSourceId == null) return;
      usedDataSourceIds.add(dataSourceId);
      if (!options.onlyFollowed) return;
      const bindings = bindingsByDataSource.get(dataSourceId) ?? [];
      bindings.push(source.filterBindings);
      bindingsByDataSource.set(dataSourceId, bindings);
    });
  });

  const inputs: FilterParamScanInput[] = [];
  dataSources.forEach((dataSource) => {
    if (!usedDataSourceIds.has(dataSource.id)) return;
    const params = migrateParamItemsFromStringList(
      (Array.isArray(dataSource.params) ? dataSource.params : []) as ParamItem[],
    ).params;
    const sourceHandle = datasourceSourceHandle(dataSource);
    const bindings = bindingsByDataSource.get(dataSource.id) ?? [];
    params.forEach((param) => {
      if (param.filterType !== 'filter' || !isBindableDataSourceParamType(param.type)) return;
      if (options.onlyFollowed) {
        const targetId = sourceHandle
          ? datasourceFilterId(sourceHandle, param.name, param.type)
          : legacyFilterId(param.name, param.type);
        const followed = bindings.some((item) =>
          bindingFollowsParam(item, targetId, param.name, param.type));
        if (!followed) return;
      }
      inputs.push({
        ...toScanInput(
          param as ParamItem & { type: BindableDataSourceParamType },
          dataSource.name || dataSource.rest_api,
        ),
        sourceHandle,
      });
    });
  });
  return assignFilterDefinitionIds(groupFilterParams(inputs), existing);
};
