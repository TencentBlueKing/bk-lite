'use client';

import React, { useMemo } from 'react';
import WidgetWrapper from '@/app/ops-analysis/components/widgetDataRenderer';
import type {
  FilterValue,
  ScreenLayoutMode,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { OpsChartThemeMode } from '@/app/ops-analysis/utils/chartTheme';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { NetworkStatusTopologyConfig } from '@/app/ops-analysis/types/sceneWidget';
import type { ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';
import type { CanvasRuntimeRefreshCause } from '@/app/ops-analysis/utils/canvasRefreshTimer';
import { presentScreenRenderContext } from '../utils/metrics';
import { buildScreenWidgetConfig } from '../utils/widgetConfig';
import ScreenWidgetFrame from './screenWidgetFrame';
import { WidgetViewportProvider } from '@/app/ops-analysis/components/widget-viewport';
import { InteractionMenuScaleProvider } from '@/app/ops-analysis/context/interactionMenuScale';

export interface ScreenWidgetDataProps {
  refreshVersion: number;
  refreshCause?: CanvasRuntimeRefreshCause;
  screenId?: string | number;
  filterDefinitions?: UnifiedFilterDefinition[];
  unifiedFilterValues?: Record<string, FilterValue>;
  filterSearchVersion?: number;
  namespaceSearchVersion?: number;
  builtinNamespaceId?: number;
  dataSourceResolver: (
    dataSource?: string | number,
  ) => DatasourceItem | undefined;
}

interface ScreenWidgetRendererProps extends ScreenWidgetDataProps {
  item: ScreenWidgetItem;
  selected?: boolean;
  editMode?: boolean;
  fitScale: number;
  scaleX: number;
  scaleY: number;
  screenDensity: number;
  screenUiScale: number;
  layoutMode?: ScreenLayoutMode;
  chartThemeMode: OpsChartThemeMode;
  onRenderStatus?: (result: DashboardWidgetRenderResult) => void;
  layoutEditable?: boolean;
  onTopologyLayoutChange?: (next: NetworkStatusTopologyConfig) => void;
}

const ScreenWidgetRenderer: React.FC<ScreenWidgetRendererProps> = ({
  item,
  selected = false,
  editMode = false,
  refreshVersion,
  refreshCause = 'manual',
  screenId,
  fitScale,
  scaleX,
  scaleY,
  screenDensity,
  screenUiScale,
  layoutMode = 'designTransform',
  chartThemeMode,
  filterDefinitions,
  unifiedFilterValues,
  filterSearchVersion = 0,
  namespaceSearchVersion = 0,
  builtinNamespaceId,
  dataSourceResolver,
  onRenderStatus,
  layoutEditable,
  onTopologyLayoutChange,
}) => {
  const widgetConfig = useMemo(
    () => buildScreenWidgetConfig(item, chartThemeMode),
    [chartThemeMode, item],
  );
  const presented = useMemo(
    () => presentScreenRenderContext({
      layoutMode,
      fitScale,
      scaleX,
      scaleY,
      screenDensity,
      transformUiScale: screenUiScale,
    }),
    [fitScale, layoutMode, scaleX, scaleY, screenDensity, screenUiScale],
  );
  const screenRenderContext = presented.context;
  const dataSource = dataSourceResolver(widgetConfig.dataSource);

  return (
    <InteractionMenuScaleProvider context={screenRenderContext}>
      <WidgetViewportProvider scale={presented.widgetViewportScale}>
        <ScreenWidgetFrame
          item={item}
          selected={selected}
          editMode={editMode}
          screenDensity={screenDensity}
          screenUiScale={screenRenderContext.screenUiScale}
        >
          <WidgetWrapper
            dashboardId={screenId}
            widgetId={item.id}
            surface="screen"
            chartType={item.chartType}
            config={widgetConfig}
            dataSource={dataSource}
            screenRenderContext={screenRenderContext}
            filterSearchVersion={filterSearchVersion}
            namespaceSearchVersion={namespaceSearchVersion}
            reloadVersion={`screen:${refreshVersion}`}
            refreshCause={refreshCause}
            unifiedFilterValues={unifiedFilterValues}
            filterDefinitions={filterDefinitions}
            builtinNamespaceId={builtinNamespaceId}
            onRenderStatus={onRenderStatus}
            layoutEditable={layoutEditable}
            onTopologyLayoutChange={onTopologyLayoutChange}
          />
        </ScreenWidgetFrame>
      </WidgetViewportProvider>
    </InteractionMenuScaleProvider>
  );
};

export default ScreenWidgetRenderer;
