// @vitest-environment jsdom

import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DASHBOARD_RENDER_EVENT, type DashboardRenderSignal } from '../../renderContract';
import type { UnifiedFilterDefinition } from '../../types/dashBoard';
import { prepareDashboardPrintLayout, prepareReportPrintLayout } from '../../utils/prepareDashboardPrintLayout';
import { createCanvasRenderState, useCanvasRenderSignal } from '../useCanvasRenderSignal';

vi.mock('../../utils/prepareDashboardPrintLayout', () => ({
  prepareDashboardPrintLayout: vi.fn(),
  prepareReportPrintLayout: vi.fn(),
}));

const org: UnifiedFilterDefinition = {
  name: '组织', key: 'org', id: 'org__string', type: 'string',
  enabled: true, order: 0, inputConfig: { control: 'organization' },
};
const options = () => ({
  state: { current: createCanvasRenderState() },
  canvasId: 123,
  widgetIds: ['a'],
  titleTemplateTexts: ['$org$'],
  appliedFilterDefinitions: [org],
  renderMode: true,
  recordExportStatus: vi.fn(),
});

describe('canvas print readiness', () => {
  const signals: DashboardRenderSignal[] = [];
  const onSignal = (event: Event) => {
    if (event instanceof CustomEvent) signals.push(event.detail);
  };
  beforeEach(() => {
    signals.length = 0;
    window.addEventListener(DASHBOARD_RENDER_EVENT, onSignal);
  });
  afterEach(() => {
    window.removeEventListener(DASHBOARD_RENDER_EVENT, onSignal);
    vi.clearAllMocks();
  });

  it('accepts settled titles immediately on an empty screen without waiting for another frame', () => {
    const params = { ...options(), widgetIds: [], failedRef: { current: false } };
    const { result } = renderHook(() => useCanvasRenderSignal({
      ...params, kind: 'screen', loading: false,
    }));
    expect(signals).toEqual([]);
    result.current.handleTitleLabelsSettled();
    result.current.handleTitleLabelsSettled();
    expect(signals).toEqual([{ type: 'report-ready', dashboardId: '123', widgets: [] }]);
  });

  it('keeps recording PDF export status after the one-shot dashboard signal', async () => {
    const props = options();
    const hook = renderHook((hold: boolean) => useCanvasRenderSignal({
      ...props, kind: 'dashboard', hold,
    }), { initialProps: true });
    const ready = { widgetId: 'a', status: 'ready' } as const;
    hook.result.current.handleWidgetRenderStatus(ready);
    hook.result.current.handleTitleLabelsSettled();
    expect(prepareDashboardPrintLayout).not.toHaveBeenCalled();
    await act(async () => hook.rerender(false));
    hook.result.current.handleWidgetRenderStatus({ ...ready, status: 'failed' });
    expect(prepareDashboardPrintLayout).toHaveBeenCalledTimes(1);
    expect(signals).toEqual([{ type: 'report-ready', dashboardId: '123', widgets: [ready] }]);
    expect(props.recordExportStatus).toHaveBeenCalledTimes(2);
  });

  it('delays successful report sections for asynchronous title labels', async () => {
    vi.mocked(prepareReportPrintLayout).mockRejectedValueOnce(new Error('missing print root'));
    const { result } = renderHook(() => useCanvasRenderSignal({
      ...options(), kind: 'report', loading: false,
    }));
    const empty = { widgetId: 'a', status: 'empty' } as const;
    result.current.handleWidgetRenderStatus(empty);
    expect(prepareReportPrintLayout).not.toHaveBeenCalled();
    await act(async () => result.current.handleTitleLabelsSettled());
    expect(signals).toEqual([{
      type: 'report-failed', dashboardId: '123', widgets: [empty], error: 'missing print root',
    }]);
  });

  it('reports the first failure without waiting for title labels or print preparation', () => {
    const { result } = renderHook(() => useCanvasRenderSignal({
      ...options(), kind: 'report', loading: true,
    }));
    const failed = { widgetId: 'a', status: 'failed', errorCode: 'auth' } as const;
    result.current.handleWidgetRenderStatus(failed);
    expect(signals).toEqual([{
      type: 'report-failed', dashboardId: '123', widgets: [failed], widgetId: 'a',
      error: 'Widget render failed', errorCode: 'auth',
    }]);
    expect(prepareReportPrintLayout).not.toHaveBeenCalled();
  });
});
