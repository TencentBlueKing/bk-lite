'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useExecutionRenderInput } from './useExecutionRenderInput';
import { Spin } from 'antd';

import ScreenCanvas from '@/app/ops-analysis/(pages)/view/screen/components/screenCanvas';
import { normalizeScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { useDataSourceManager } from '@/app/ops-analysis/hooks/useDataSource';
import { emitDashboardRenderSignal } from '@/app/ops-analysis/renderContract';
import { createCanvasRenderState, useCanvasRenderSignal } from '@/app/ops-analysis/hooks/useCanvasRenderSignal';
import type { DashboardExecutionRenderInput } from '@/app/ops-analysis/types/dashboardSubscription';
import type { FilterValue } from '@/app/ops-analysis/types/dashBoard';
import { collectScreenDataSourceIds, collectWidgetManifestDataSourceIds } from '@/app/ops-analysis/utils/canvasResources';
import { collectScreenFilterTemplateTexts, isScreenWidgetItem } from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';

interface ScreenExecutionRenderPageContentProps {
  executionId: number;
  initialRenderInput?: DashboardExecutionRenderInput | null;
}

export const ScreenExecutionRenderPageContent = ({
  executionId,
  initialRenderInput = null,
}: ScreenExecutionRenderPageContentProps) => {
  const { renderInput, failedRef } = useExecutionRenderInput(executionId, initialRenderInput);
  const { loadCanvasDataSources, dataSources } = useDataSourceManager();
  const dataSourceResolver = useCallback(
    (dataSource?: string | number) => {
      if (dataSource == null || dataSource === '') return undefined;
      return dataSources.find(
        (item) => String(item.id) === String(dataSource),
      );
    },
    [dataSources],
  );
  const [dataSourcesReady, setDataSourcesReady] = useState(false);
  const renderState = useRef(createCanvasRenderState());

  const viewSets = useMemo(() => {
    if (!renderInput) return null;
    return normalizeScreenViewSets(renderInput.render_snapshot.view_sets);
  }, [renderInput]);

  const widgetIds = useMemo(
    () =>
      (viewSets?.items || [])
        .filter(isScreenWidgetItem)
        .map((item) => String(item.id)),
    [viewSets],
  );

  const filterValues = useMemo(() => {
    if (!renderInput) return {};
    return renderInput.input_snapshot.filter_values as Record<
      string,
      FilterValue
    >;
  }, [renderInput]);

  const titleTemplateTexts = useMemo(
    () => collectScreenFilterTemplateTexts(viewSets?.items ?? []),
    [viewSets?.items],
  );
  useEffect(() => {
    if (!viewSets || !renderInput) return;
    let cancelled = false;
    setDataSourcesReady(false);
    renderState.current = createCanvasRenderState();
    const dataSourceIds = Array.from(new Set([
      ...collectScreenDataSourceIds(viewSets),
      ...collectWidgetManifestDataSourceIds(
        renderInput.render_snapshot.widget_manifest,
      ),
    ]));
    void loadCanvasDataSources(dataSourceIds)
      .then((loaded) => {
        if (cancelled || loaded === null) return;
        setDataSourcesReady(true);
      })
      .catch(() => {
        if (cancelled || failedRef.current) return;
        failedRef.current = true;
        emitDashboardRenderSignal({
          type: 'report-failed',
          dashboardId: String(executionId),
          widgets: [],
          error: 'Screen datasource load failed',
          errorCode: 'datasource_missing',
        });
      });
    return () => {
      cancelled = true;
    };
  }, [executionId, loadCanvasDataSources, renderInput, viewSets]);

  const { handleWidgetRenderStatus, handleTitleLabelsSettled } = useCanvasRenderSignal({
    kind: 'screen',
    state: renderState,
    canvasId: executionId,
    renderMode: true,
    loading: !dataSourcesReady,
    failedRef,
    widgetIds,
    titleTemplateTexts,
    appliedFilterDefinitions: viewSets?.filters ?? [],
  });

  if (!renderInput || !viewSets || !dataSourcesReady) {
    return <Spin fullscreen />;
  }

  const width = viewSets.viewport?.width || 1920;
  const height = viewSets.viewport?.height || 1080;

  return (
    <div
      className="overflow-hidden bg-slate-950"
      data-dashboard-render-root="true"
      style={{ width, height }}
    >
      <ScreenCanvas
        viewSets={viewSets}
        fullscreen
        forceContain
        refreshVersion={0}
        screenId={
          renderInput.render_snapshot.resource_id ??
          renderInput.render_snapshot.dashboard_id ??
          undefined
        }
        dataSourceResolver={dataSourceResolver}
        onWidgetRenderStatus={handleWidgetRenderStatus}
        onFilterTemplateSettled={handleTitleLabelsSettled}
        filterDefinitions={viewSets.filters ?? []}
        unifiedFilterValues={filterValues}
        filterSearchVersion={0}
        namespaceSearchVersion={0}
      />
    </div>
  );
};
