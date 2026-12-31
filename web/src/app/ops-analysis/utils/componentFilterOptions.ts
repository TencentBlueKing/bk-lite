import type { FilterBindings, UnifiedFilterDefinition } from '../types/dashBoard';
import type { ParamItem } from '../types/dataSource';
import { catalogOptionDeps, prefersCatalogOptionDeps } from './catalogOptionDeps';
import { collectUnifiedFilterQueryIssues } from './optionsQueryParamRefs';
import { linkedFilter } from './requiredParams';
import { matchFilterDefinitionForParam } from './scanUnifiedFilterParams';
import { getBindableFilterParams, getFilterDefinitionId } from './widgetDataTransform';

export { catalogOptionDeps, prefersCatalogOptionDeps };

export const applyParamInputOverrides = (
  catalog: ParamItem[],
  overrides?: ParamItem[],
  options?: { preferCatalogOptionDeps?: boolean },
) =>
  catalog.map((param) => {
    const override = overrides?.find((item) => item.name === param.name);
    if (!override?.inputConfig) return param;
    const inputConfig = options?.preferCatalogOptionDeps
      ? catalogOptionDeps(param.inputConfig, override.inputConfig)
      : override.inputConfig;
    if (param.filterType !== 'filter') return { ...param, inputConfig };
    if (!override.filterInputCustomized || param.type !== 'string') return param;
    return {
      ...param,
      options: undefined,
      inputMode: undefined,
      inputConfig,
      filterInputCustomized: true,
    };
  });

// 已有全局项负责联动取值。仅清理提交副本，保留抽屉内尚未确认的独立草稿。
export const discardLinkedFilterDrafts = (
  params: ParamItem[],
  catalog: ParamItem[],
  definitions: UnifiedFilterDefinition[],
  bindings?: FilterBindings | null,
) => params.map((param) => {
  if (!linkedFilter(param, definitions, bindings)) return param;
  return catalog.find((item) => item.name === param.name && item.type === param.type) ?? param;
});

export const pendingFilterParams = (
  params: ParamItem[],
  definitions: UnifiedFilterDefinition[],
  bindings?: FilterBindings | null,
) => getBindableFilterParams(params).filter((param) =>
  !matchFilterDefinitionForParam(definitions, param)
  && bindings?.[getFilterDefinitionId(param.name, param.type)] !== false);

export const pendingFilterOptions = (
  params: ParamItem[],
  definitions: UnifiedFilterDefinition[],
  bindings?: FilterBindings | null,
  siblingFilters: ParamItem[] = [],
) => {
  const pending = pendingFilterParams(params, definitions, bindings);
  const siblings = getBindableFilterParams(siblingFilters).filter((other) =>
    !pending.some((param) => param.name === other.name && param.type === other.type));
  const candidates = [...pending, ...siblings];
  const available = definitions.filter((item) => item.enabled !== false);
  const invalid = new Map<string, string>();
  if (pending.length) {
    const nodes = candidates.map((param) => ({
      key: param.name,
      id: getFilterDefinitionId(param.name, param.type),
      type: param.type,
      inputConfig: param.inputConfig,
    }));
    for (const issue of collectUnifiedFilterQueryIssues([...available, ...nodes])) {
      if (!issue.name || invalid.has(issue.name)) continue;
      const dependency = issue.code === 'missing'
        ? definitions.find((item) => item.id === issue.ref || item.key === issue.ref)?.name
          || params.find((item) => item.name === issue.ref)?.alias_name || issue.ref
        : '';
      invalid.set(issue.name, dependency);
    }
  }
  return { pending, candidates, available, invalid };
};
