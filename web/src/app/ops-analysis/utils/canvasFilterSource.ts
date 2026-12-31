import type { FilterBindings, UnifiedFilterDefinition, ValueConfig } from '../types/dashBoard';
import type { DatasourceItem, ParamItem } from '../types/dataSource';
import { prefersCatalogOptionDeps } from './catalogOptionDeps';
import { rewriteParamQueryRefs } from './optionsQueryParamRefs';
import { buildDefaultFilterBindings, preserveUnfollowedFilterBindings } from './widgetDataTransform';

type Source = Pick<ValueConfig, 'dataSource' | 'dataSourceParams' | 'filterBindings'>;
type Surface = 'dashboard' | 'screen' | 'report' | 'topology';

// 组件快照提供参数值，目录参数另外传给筛选发现，用于稳定同名参数的身份。
export const canvasFilterSource = (
  surface: Surface,
  config: Source | undefined,
  dataSources: DatasourceItem[],
  confirmed: boolean,
) => {
  const raw = config?.dataSource;
  const id = typeof raw === 'string' ? parseInt(raw, 10) : raw;
  const catalog = surface === 'report' && raw === undefined
    ? undefined
    : dataSources.find((source) => source.id === id);
  const local = config?.dataSourceParams;
  return {
    confirmed,
    params: local?.length && (surface === 'topology' || Array.isArray(local))
      ? local
      : catalog?.params,
    filterBindings: config?.filterBindings,
    sourceLabel: catalog?.name || catalog?.rest_api,
    dataSourceId: typeof id === 'number' && Number.isFinite(id)
      ? id
      : surface === 'screen' ? catalog?.id : undefined,
    catalogParams: catalog?.params,
    preferCatalogOptionDeps: prefersCatalogOptionDeps(catalog),
  };
};

type AdjustBindings = (
  bindings: FilterBindings | undefined,
  params: ParamItem[] | undefined,
) => FilterBindings | undefined;

export const createCanvasFilterSync = (
  surface: Exclude<Surface, 'topology'>,
  definitions: UnifiedFilterDefinition[],
  dataSources: DatasourceItem[],
) => {
  const liveIds = new Set(definitions.map((definition) => definition.id));
  // 仪表盘会清除空绑定对象。大屏和报表视空对象与未设置为同一状态。
  const empty = surface === 'dashboard' ? undefined : {};

  return <T extends Source | undefined>(config: T, adjust?: AdjustBindings): T => {
    const rewritten = rewriteParamQueryRefs(config?.dataSourceParams, liveIds);
    const paramsChanged = rewritten !== config?.dataSourceParams;
    const { params, filterBindings: existing } = canvasFilterSource(surface, config, dataSources, false);
    const defaults = buildDefaultFilterBindings(params, definitions, existing);
    const live = defaults && Object.fromEntries(
      Object.entries(defaults).filter(([id]) => liveIds.has(id)),
    );
    const bindings = adjust ? adjust(live, params) : live;
    const filterBindings = preserveUnfollowedFilterBindings(existing, params, bindings);
    if (!paramsChanged && JSON.stringify(existing ?? empty) === JSON.stringify(filterBindings ?? empty)) {
      return config;
    }
    return {
      ...config,
      ...(paramsChanged ? { dataSourceParams: rewritten } : {}),
      filterBindings,
    };
  };
};
