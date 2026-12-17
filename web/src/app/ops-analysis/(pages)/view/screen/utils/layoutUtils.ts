import { v4 as uuidv4 } from "uuid";
import type {
  FilterBindings,
  ScreenWidgetAppearance,
  UnifiedFilterDefinition,
  WidgetConfig,
} from "@/app/ops-analysis/types/dashBoard";
import type {
  DatasourceItem,
  ParamItem,
} from "@/app/ops-analysis/types/dataSource";
import type {
  ScreenItem,
  ScreenViewSets,
  ScreenWidgetChartType,
  ScreenWidgetItem,
} from "@/app/ops-analysis/types/screen";
import { isScreenWidgetItem } from "./screenItems";
import type { DateRangeValue } from "@/app/ops-analysis/types/dateRange";
import {
  bindDiscoveredQueryRefs,
  buildDefaultFilterBindings,
  dataVariableFilterSources,
  discoverFollowedFilterParams,
  getBindableFilterParams,
  preserveUnfollowedFilterBindings,
} from "@/app/ops-analysis/utils/widgetDataTransform";
import { findReusableFilterDefinition } from "@/app/ops-analysis/utils/scanUnifiedFilterParams";
import { datasourceSourceHandle } from "@/app/ops-analysis/utils/filterSourceIdentity";
import { rewriteParamQueryRefs } from "@/app/ops-analysis/utils/optionsQueryParamRefs";
import { readDataVariables } from "@/app/ops-analysis/utils/dataVariable";
import { validateDateRangeValue } from "@/app/ops-analysis/utils/dateRange";
import { getScreenWidgetDefinition } from "../constants/widgets";
import { omitForeignChartTypeFields } from "@/app/ops-analysis/components/widgetConfig/utils/submitConfig";
import {
  isSceneWidgetAllowedOnSurface,
  isSceneWidgetType,
} from "@/app/ops-analysis/types/sceneWidgetCapability";
import {
  ensureRoom3DCanvasFilter,
  mergeRoom3DFilterBinding,
} from "@/app/ops-analysis/utils/room3DScreenFilter";
import {
  ensureApplicationTopologyCanvasFilter,
  withApplicationTopologyFilterBinding,
} from "@/app/ops-analysis/utils/applicationTopologyCanvasFilter";

const DEFAULT_INSERT_X = 48;
const DEFAULT_INSERT_Y = 96;

const clamp = (value: number, min: number, max: number) =>
  Math.min(Math.max(value, min), max);

const getNextZIndex = (items: ScreenItem[]) =>
  items.reduce((max, item) => Math.max(max, item.zIndex || 0), 0) + 1;

const BARE_FRAME_CHART_TYPES = new Set<string>(["room3D", "application3D"]);

export const normalizeScreenWidgetAppearance = (
  appearance?: ScreenWidgetAppearance,
  fallback: ScreenWidgetAppearance["frame"] = "panel",
): Required<Pick<ScreenWidgetAppearance, "frame">> & ScreenWidgetAppearance => {
  const storedFrame = appearance?.frame as string | undefined;
  const frame: ScreenWidgetAppearance["frame"] =
    storedFrame === "bare"
      ? "bare"
      : storedFrame === "panel" || storedFrame === "light"
        ? "panel"
        : fallback;
  return { frame };
};

export const canConfigureScreenWidgetFrame = (
  chartType?: ScreenWidgetChartType | string,
) => Boolean(chartType);

export const getDefaultScreenWidgetAppearance = (
  chartType?: ScreenWidgetChartType | string,
): Required<Pick<ScreenWidgetAppearance, "frame">> => {
  if (chartType && BARE_FRAME_CHART_TYPES.has(chartType)) {
    return { frame: "bare" };
  }
  return { frame: "panel" };
};

export const resolveScreenWidgetAppearance = (
  chartType?: ScreenWidgetChartType | string,
  appearance?: ScreenWidgetAppearance,
): Required<Pick<ScreenWidgetAppearance, "frame">> & ScreenWidgetAppearance =>
  normalizeScreenWidgetAppearance(
    appearance,
    getDefaultScreenWidgetAppearance(chartType).frame,
  );

const resolveScreenWidgetParams = (
  item: ScreenWidgetItem,
  dataSource?: DatasourceItem,
) => {
  const widgetParams = item.valueConfig?.dataSourceParams;
  return Array.isArray(widgetParams) && widgetParams.length > 0
    ? widgetParams
    : dataSource?.params;
};

const resolveScreenItemDataSource = (
  item: ScreenWidgetItem,
  dataSources: DatasourceItem[],
) => {
  const dataSourceId = item.valueConfig?.dataSource;
  const normalizedId =
    typeof dataSourceId === "string" ? parseInt(dataSourceId, 10) : dataSourceId;
  return dataSources.find((source) => source.id === normalizedId);
};

export const buildFiltersFromScreenItems = ({
  viewSets,
  previousDefinitions,
  dataSources,
}: {
  viewSets: ScreenViewSets;
  previousDefinitions: UnifiedFilterDefinition[];
  dataSources: DatasourceItem[];
}): UnifiedFilterDefinition[] => {
  const discoveredParams = discoverFollowedFilterParams(
    [
      ...viewSets.items.flatMap((item) => {
        if (!isScreenWidgetItem(item)) return [];
        const dataSource = resolveScreenItemDataSource(item, dataSources);
        const rawId = item.valueConfig?.dataSource;
        const normalizedId = typeof rawId === "string" ? parseInt(rawId, 10) : rawId;
        const dataSourceId = typeof normalizedId === "number" && Number.isFinite(normalizedId)
          ? normalizedId
          : dataSource?.id;
        return [{
          params: resolveScreenWidgetParams(item, dataSource),
          filterBindings: item.valueConfig?.filterBindings,
          sourceLabel: dataSource?.name || dataSource?.rest_api,
          dataSourceId,
          sourceHandle: datasourceSourceHandle(dataSource ?? {}),
          catalogParams: dataSource?.params,
        }];
      }),
      ...dataVariableFilterSources(readDataVariables(viewSets.dataVariables), dataSources),
    ],
    previousDefinitions,
  );

  const maxExistingOrder = previousDefinitions.reduce(
    (maxOrder, definition) => Math.max(maxOrder, definition.order ?? -1),
    -1,
  );
  let nextOrder = maxExistingOrder + 1;

  const discovered = Array.from(discoveredParams.entries())
    .map(([id, param]) => {
      const existing = findReusableFilterDefinition(previousDefinitions, {
        id,
        key: param.name,
        type: param.type,
        inputConfig: param.inputConfig,
        inputMode: param.inputMode,
      });

      let defaultValue: UnifiedFilterDefinition["defaultValue"] = null;
      if (existing?.defaultValue !== undefined) {
        defaultValue = existing.defaultValue;
      } else if (param.value !== undefined && param.value !== null) {
        defaultValue =
          param.type === "timeRange" && typeof param.value === "number"
            ? { selectValue: param.value }
            : (param.value as UnifiedFilterDefinition["defaultValue"]);
      }

      if (param.type === "dateRange") {
        defaultValue = validateDateRangeValue(defaultValue).valid
          && defaultValue !== null
          ? { ...(defaultValue as DateRangeValue) }
          : null;
      }

      return {
        id,
        key: param.name,
        name: existing?.name || param.suggestedName || param.alias_name || param.name,
        type: param.type,
        defaultValue,
        order: existing?.order ?? nextOrder++,
        enabled: existing?.enabled ?? true,
        inputMode: existing?.inputMode,
        options: existing?.options,
        inputConfig: existing?.inputConfig ?? param.inputConfig,
      };
    })
    .sort((a, b) => {
      const orderDiff = (a.order ?? 0) - (b.order ?? 0);
      if (orderDiff !== 0) return orderDiff;
      return a.id.localeCompare(b.id);
    });

  return bindDiscoveredQueryRefs(
    ensureApplicationTopologyCanvasFilter(
      ensureRoom3DCanvasFilter(
        discovered,
        viewSets.items,
        previousDefinitions,
      ),
      viewSets.items as Parameters<typeof ensureApplicationTopologyCanvasFilter>[1],
      previousDefinitions,
    ),
    discoveredParams,
  );
};

const cleanupScreenFilterBindings = (
  bindings: FilterBindings | undefined,
  params: ParamItem[] | undefined,
  definitions: UnifiedFilterDefinition[],
) => {
  if (!bindings) return undefined;
  const bindableParams = getBindableFilterParams(params);
  const validIds = new Set(
    definitions
      .filter((definition) =>
        bindableParams.some(
          (param) =>
            param.name === definition.key && param.type === definition.type,
        ),
      )
      .map((definition) => definition.id),
  );
  const cleaned = Object.entries(bindings).reduce<FilterBindings>(
    (acc, [filterId, enabled]) => {
      if (validIds.has(filterId)) {
        acc[filterId] = enabled;
      }
      return acc;
    },
    {},
  );
  return Object.keys(cleaned).length ? cleaned : undefined;
};

export const syncScreenFilterBindings = (
  viewSets: ScreenViewSets,
  definitions: UnifiedFilterDefinition[],
  dataSources: DatasourceItem[],
): ScreenViewSets => ({
  ...viewSets,
  filters: definitions,
  items: viewSets.items.map((item) => {
    if (!isScreenWidgetItem(item)) return item;
    const liveIds = new Set(definitions.map((definition) => definition.id));
    const rewrittenParams = rewriteParamQueryRefs(item.valueConfig?.dataSourceParams, liveIds);
    const paramsChanged = rewrittenParams !== item.valueConfig?.dataSourceParams;
    const dataSource = resolveScreenItemDataSource(item, dataSources);
    const params = resolveScreenWidgetParams(item, dataSource);
    const nextBindings = preserveUnfollowedFilterBindings(
      item.valueConfig?.filterBindings,
      params,
      withApplicationTopologyFilterBinding(
        item.chartType,
        item.valueConfig?.sceneWidgetType,
        mergeRoom3DFilterBinding(
          item,
          cleanupScreenFilterBindings(
            buildDefaultFilterBindings(
              params,
              definitions,
              item.valueConfig?.filterBindings,
              datasourceSourceHandle(dataSource ?? {}),
            ),
            params,
            definitions,
          ),
          definitions,
        ),
        definitions,
      ),
    );

    if (
      !paramsChanged
      && JSON.stringify(nextBindings ?? {}) ===
      JSON.stringify(item.valueConfig?.filterBindings ?? {})
    ) {
      return item;
    }

    return {
      ...item,
      valueConfig: {
        ...item.valueConfig,
        ...(paramsChanged ? { dataSourceParams: rewrittenParams } : {}),
        filterBindings: nextBindings,
      },
    };
  }),
});

export const createScreenWidgetItem = (
  chartType: ScreenWidgetChartType,
  existingItems: ScreenItem[],
): ScreenWidgetItem => {
  const definition = getScreenWidgetDefinition(chartType);
  if (!definition) {
    throw new Error(`Unsupported screen widget type: ${chartType}`);
  }

  return {
    id: uuidv4(),
    kind: "widget",
    type: "widget",
    chartType,
    title: "",
    x: DEFAULT_INSERT_X,
    y: DEFAULT_INSERT_Y,
    w: definition.defaultWidth,
    h: definition.defaultHeight,
    zIndex: getNextZIndex(existingItems),
    valueConfig: {
      chartType,
      appearance: getDefaultScreenWidgetAppearance(chartType),
      ...(isSceneWidgetType(chartType)
        ? { sceneWidgetType: chartType }
        : {}),
    },
  };
};

export const isScreenWidgetChartType = (
  chartType?: string,
): chartType is ScreenWidgetChartType =>
  Boolean(
    chartType && getScreenWidgetDefinition(chartType as ScreenWidgetChartType),
  );

export const addConfiguredScreenWidget = (
  viewSets: ScreenViewSets,
  values: WidgetConfig,
): ScreenViewSets => {
  const chartType = values.sceneWidgetType || values.chartType;

  if (
    !isScreenWidgetChartType(chartType) ||
    (values.sceneWidgetType &&
      !isSceneWidgetAllowedOnSurface(values.sceneWidgetType, "screen"))
  ) {
    throw new Error(`Unsupported screen widget type: ${chartType || "empty"}`);
  }

  const item = createScreenWidgetItem(chartType, viewSets.items);
  return {
    ...viewSets,
    items: [
      ...viewSets.items,
      {
        ...item,
        title: values.name || item.title,
        valueConfig: omitForeignChartTypeFields(
          {
            ...item.valueConfig,
            ...values,
            chartType,
            appearance: resolveScreenWidgetAppearance(
              chartType,
              values.appearance,
            ),
            ...(isSceneWidgetType(chartType)
              ? { sceneWidgetType: chartType }
              : {}),
          },
          chartType,
        ),
      },
    ],
  };
};

export const moveScreenItem = (
  viewSets: ScreenViewSets,
  itemId: string,
  position: { x: number; y: number },
): ScreenViewSets => ({
  ...viewSets,
  items: viewSets.items.map((item) =>
    item.id === itemId
      ? {
        ...item,
        x: clamp(position.x, 0, viewSets.viewport.width - item.w),
        y: clamp(position.y, 0, viewSets.viewport.height - item.h),
      }
      : item,
  ),
});

export const resizeScreenItem = (
  viewSets: ScreenViewSets,
  itemId: string,
  size: { w: number; h: number },
): ScreenViewSets => ({
  ...viewSets,
  items: viewSets.items.map((item) =>
    item.id === itemId
      ? {
        ...item,
        w: clamp(size.w, 1, viewSets.viewport.width - item.x),
        h: clamp(size.h, 1, viewSets.viewport.height - item.y),
      }
      : item,
  ),
});

export const updateScreenItemConfig = (
  viewSets: ScreenViewSets,
  itemId: string,
  nextItem: ScreenItem,
): ScreenViewSets => ({
  ...viewSets,
  items: viewSets.items.map((item) => (item.id === itemId ? nextItem : item)),
});

export const deleteScreenItem = (
  viewSets: ScreenViewSets,
  itemId: string,
): ScreenViewSets => ({
  ...viewSets,
  items: viewSets.items.filter((item) => item.id !== itemId),
});
