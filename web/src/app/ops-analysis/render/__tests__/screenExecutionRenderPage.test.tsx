import { cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { DASHBOARD_RENDER_EVENT } from '@/app/ops-analysis/renderContract';
import { ScreenExecutionRenderPageContent } from '@/app/ops-analysis/render/execution/[executionId]/screenExecutionRenderPage';
import { prepareScreenPrintLayout } from '@/app/ops-analysis/utils/prepareDashboardPrintLayout';

const loadCanvasDataSources = vi.fn();
const getExecutionRenderInput = vi.fn();

vi.mock('@/app/ops-analysis/api/dashboardSubscription', () => ({
  useDashboardSubscriptionApi: () => ({
    getExecutionRenderInput,
  }),
}));

vi.mock('@/app/ops-analysis/hooks/useDataSource', () => ({
  useDataSourceManager: () => ({
    loadCanvasDataSources,
    dataSources: [{ id: 9, name: 'ds' }],
  }),
}));

vi.mock('@/app/ops-analysis/utils/prepareDashboardPrintLayout', () => ({
  prepareDashboardPrintLayout: vi.fn(),
  prepareReportPrintLayout: vi.fn(),
  prepareScreenPrintLayout: vi.fn(),
}));

const widgetStatusHandlers: Array<(result: unknown) => void> = [];
const canvasProps: Array<Record<string, unknown>> = [];

vi.mock(
  '@/app/ops-analysis/(pages)/view/screen/components/screenCanvas',
  () => ({
    default: (props: {
      onWidgetRenderStatus?: (result: unknown) => void;
      viewSets: { items?: Array<{ id: string }> };
    }) => {
      canvasProps.push(props as unknown as Record<string, unknown>);
      if (props.onWidgetRenderStatus) {
        widgetStatusHandlers.push(props.onWidgetRenderStatus);
      }
      return <div data-testid="screen-canvas" />;
    },
  }),
);

const baseRenderInput = {
  execution_id: 11,
  input_snapshot: {
    filter_values: {},
  },
  render_snapshot: {
    resource_type: 'screen',
    resource_id: 42,
    dashboard_id: null,
    filters: [],
    view_sets: {
      viewport: { width: 800, height: 600 },
      items: [{
        id: 'w1', type: 'widget', chartType: 'line', valueConfig: { chartType: 'line' },
        x: 0, y: 0, w: 100, h: 100,
      }],
    },
    widget_manifest: [
      { widget_id: 'w1', widget_type: 'line', datasource_id: 9 },
      { widget_id: 'w1', widget_type: 'line', datasource_id: 42 },
    ],
  },
};

describe('ScreenExecutionRenderPageContent ready contract', () => {
  beforeEach(() => {
    widgetStatusHandlers.length = 0;
    canvasProps.length = 0;
    loadCanvasDataSources.mockReset();
    getExecutionRenderInput.mockReset();
    vi.mocked(prepareScreenPrintLayout).mockReset();
    loadCanvasDataSources.mockResolvedValue(undefined);
    getExecutionRenderInput.mockResolvedValue(baseRenderInput);
  });

  afterEach(() => {
    cleanup();
  });

  it('does not emit report-ready before widget terminal status', async () => {
    const signals: string[] = [];
    const onSignal = (event: Event) => {
      signals.push((event as CustomEvent).detail.type);
    };
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    render(
      <ScreenExecutionRenderPageContent
        executionId={11}
        initialRenderInput={baseRenderInput as never}
      />,
    );

    await waitFor(() => {
      expect(loadCanvasDataSources).toHaveBeenCalled();
      expect(widgetStatusHandlers.length).toBeGreaterThan(0);
    });
    expect(loadCanvasDataSources.mock.calls[0]?.[0]).toEqual(
      expect.arrayContaining([9, 42]),
    );
    expect(getExecutionRenderInput).not.toHaveBeenCalled();
    expect(signals).toEqual([]);

    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('emits report-ready after all widgets reach terminal status', async () => {
    const signals: Array<{ type: string; widgets: unknown[] }> = [];
    const onSignal = (event: Event) => {
      signals.push((event as CustomEvent).detail);
    };
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    render(
      <ScreenExecutionRenderPageContent
        executionId={11}
        initialRenderInput={baseRenderInput as never}
      />,
    );

    await waitFor(() => {
      expect(widgetStatusHandlers.length).toBeGreaterThan(0);
    });
    widgetStatusHandlers[0]({ widgetId: 'w1', status: 'ready' });

    await waitFor(() => {
      expect(signals).toEqual([{
        type: 'report-ready', dashboardId: '11', widgets: [{ widgetId: 'w1', status: 'ready' }],
      }]);
      expect(prepareScreenPrintLayout).toHaveBeenCalledTimes(1);
    });
    expect(
      document.querySelector('[data-dashboard-render-root="true"]'),
    ).not.toBeNull();

    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('does not mark the screen ready or failed when the datasource lookup is cancelled', async () => {
    loadCanvasDataSources.mockResolvedValue(null);
    const signals: string[] = [];
    const onSignal = (event: Event) => {
      signals.push((event as CustomEvent).detail.type);
    };
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    render(
      <ScreenExecutionRenderPageContent
        executionId={11}
        initialRenderInput={baseRenderInput as never}
      />,
    );

    await waitFor(() => {
      expect(loadCanvasDataSources).toHaveBeenCalled();
    });
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(signals).toEqual([]);
    expect(canvasProps).toHaveLength(0);
    expect(document.querySelector('[data-dashboard-render-root="true"]')).toBeNull();

    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('reports datasource load failure without mounting the canvas', async () => {
    loadCanvasDataSources.mockRejectedValue(new Error('unavailable'));
    const signals: Array<{ type: string; errorCode?: string }> = [];
    const onSignal = (event: Event) => signals.push((event as CustomEvent).detail);
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    render(<ScreenExecutionRenderPageContent executionId={11} initialRenderInput={baseRenderInput as never} />);
    await waitFor(() => expect(signals).toEqual([
      expect.objectContaining({ type: 'report-failed', errorCode: 'datasource_missing' }),
    ]));
    expect(canvasProps).toHaveLength(0);
    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('ignores datasource completion after unmount', async () => {
    let resolveLoad: (value: undefined) => void = () => {};
    loadCanvasDataSources.mockReturnValue(new Promise<undefined>((resolve) => {
      resolveLoad = resolve;
    }));
    const signals: unknown[] = [];
    const onSignal = (event: Event) => signals.push((event as CustomEvent).detail);
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    const mounted = render(
      <ScreenExecutionRenderPageContent executionId={11} initialRenderInput={baseRenderInput as never} />,
    );
    await waitFor(() => expect(loadCanvasDataSources).toHaveBeenCalled());
    mounted.unmount();
    resolveLoad(undefined);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(signals).toEqual([]);
    expect(canvasProps).toHaveLength(0);
    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('passes the subscription room snapshot into the screen canvas', async () => {
    const roomId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
    const renderInput = {
      ...baseRenderInput,
      input_snapshot: {
        filter_values: { 'server_room_id__string': roomId },
      },
      render_snapshot: {
        ...baseRenderInput.render_snapshot,
        filters: [],
        view_sets: {
          viewport: { width: 800, height: 600 },
          items: [
            {
              id: 'room',
              type: 'widget',
              chartType: 'room3D',
              x: 0,
              y: 0,
              w: 100,
              h: 100,
              valueConfig: { chartType: 'room3D', sceneWidgetType: 'room3D' },
            },
          ],
          filters: [
            {
              id: 'server_room_id__string',
              key: 'server_room_id',
              name: '机房',
              type: 'string',
              defaultValue: null,
              order: 0,
              enabled: true,
            },
          ],
        },
      },
    };

    render(
      <ScreenExecutionRenderPageContent
        executionId={11}
        initialRenderInput={renderInput as never}
      />,
    );

    await waitFor(() => {
      expect(canvasProps.length).toBeGreaterThan(0);
    });
    const props = canvasProps.at(-1) as {
      unifiedFilterValues?: Record<string, string>;
      filterDefinitions?: Array<{ id: string }>;
    };
    expect(props.unifiedFilterValues).toEqual({
      'server_room_id__string': roomId,
    });
    expect(props.filterDefinitions?.map((item) => item.id)).toContain(
      'server_room_id__string',
    );
  });

  it('loads a missing snapshot and reports an input failure before loading data sources', async () => {
    getExecutionRenderInput.mockRejectedValueOnce(new Error('unavailable'));
    const signals: unknown[] = [];
    const onSignal = (event: Event) => signals.push((event as CustomEvent).detail);
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);
    try {
      render(<ScreenExecutionRenderPageContent executionId={11} />);
      await waitFor(() => expect(signals).toEqual([{
        type: 'report-failed', dashboardId: '11', widgets: [], error: 'Render input load failed',
      }]));
      expect(getExecutionRenderInput).toHaveBeenCalledWith(11);
      expect(loadCanvasDataSources).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
    }
  });

  it('emits once after two frames for an empty canvas without print preparation', async () => {
    const signals: Array<{ type: string; widgets: unknown[] }> = [];
    const onSignal = (event: Event) => signals.push((event as CustomEvent).detail);
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);
    const emptyInput = {
      ...baseRenderInput,
      render_snapshot: {
        ...baseRenderInput.render_snapshot,
        view_sets: { viewport: { width: 800, height: 600 }, items: [] },
        widget_manifest: [],
      },
    };

    render(<ScreenExecutionRenderPageContent executionId={11} initialRenderInput={emptyInput as never} />);
    await waitFor(() => expect(signals).toEqual([
      { type: 'report-ready', dashboardId: '11', widgets: [] },
    ]));
    expect(document.querySelector('[data-dashboard-render-root="true"]')).not.toBeNull();
    expect(prepareScreenPrintLayout).not.toHaveBeenCalled();
    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });

  it('reports print preparation failure once after widgets finish', async () => {
    vi.mocked(prepareScreenPrintLayout).mockRejectedValue(new Error('print layout failed'));
    const signals: Array<{ type: string; error?: string }> = [];
    const onSignal = (event: Event) => signals.push((event as CustomEvent).detail);
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);

    render(<ScreenExecutionRenderPageContent executionId={11} initialRenderInput={baseRenderInput as never} />);
    await waitFor(() => expect(widgetStatusHandlers.length).toBeGreaterThan(0));
    widgetStatusHandlers[0]({ widgetId: 'w1', status: 'ready' });
    await waitFor(() => expect(signals).toEqual([
      expect.objectContaining({ type: 'report-failed', error: 'print layout failed' }),
    ]));
    widgetStatusHandlers[0]({ widgetId: 'w1', status: 'ready' });
    expect(signals).toHaveLength(1);
    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });
});
