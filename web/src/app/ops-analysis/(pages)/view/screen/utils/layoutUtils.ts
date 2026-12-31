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
import {
  bindDiscoveredQueryRefs,
  dataVariableFilterSources,
  discoverFollowedFilterParams,
  getBindableFilterParams,
} from "@/app/ops-analysis/utils/widgetDataTransform";
import { buildCanvasFilterDefinitions } from "@/app/ops-analysis/utils/buildCanvasFilterDefinitions";
import { canvasFilterSource, createCanvasFilterSync } from "@/app/ops-analysis/utils/canvasFilterSource";
import { readDataVariables } from "@/app/ops-analysis/utils/dataVariable";
import { createApplication3DWallConfig } from "@/app/ops-analysis/utils/application3DWallConfig";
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

export const buildFiltersFromScreenItems = ({
  viewSets,
  confirmedWidgetId,
  previousDefinitions,
  dataSources,
}: {
  viewSets: ScreenViewSets;
  confirmedWidgetId?: string;
  previousDefinitions: UnifiedFilterDefinition[];
  dataSources: DatasourceItem[];
}): UnifiedFilterDefinition[] => {
  const discoveredParams = discoverFollowedFilterParams(
    [
      ...viewSets.items.flatMap((item) => {
        if (!isScreenWidgetItem(item)) return [];
        return [canvasFilterSource("screen", item.valueConfig, dataSources, item.id === confirmedWidgetId)];
      }),
      ...dataVariableFilterSources(readDataVariables(viewSets.dataVariables), dataSources),
    ],
    previousDefinitions,
  );

  return bindDiscoveredQueryRefs(
    ensureApplicationTopologyCanvasFilter(
      ensureRoom3DCanvasFilter(
        buildCanvasFilterDefinitions(discoveredParams, previousDefinitions),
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
): ScreenViewSets => {
  const sync = createCanvasFilterSync("screen", definitions, dataSources);
  const items = viewSets.items.map((item) => {
    if (!isScreenWidgetItem(item)) return item;
    const valueConfig = sync(item.valueConfig, (bindings, params) => {
      const cleaned = cleanupScreenFilterBindings(bindings, params, definitions);
      return withApplicationTopologyFilterBinding(
        item.chartType,
        item.valueConfig?.sceneWidgetType,
        mergeRoom3DFilterBinding(item, cleaned, definitions),
        definitions,
      );
    });
    return valueConfig === item.valueConfig ? item : { ...item, valueConfig };
  });
  return { ...viewSets, filters: definitions, items };
};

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
      ...(chartType === "application3D"
        ? { application3DWall: createApplication3DWallConfig() }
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
