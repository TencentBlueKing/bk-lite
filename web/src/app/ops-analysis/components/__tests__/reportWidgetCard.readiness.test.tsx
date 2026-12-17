// @vitest-environment jsdom

import React, { useEffect } from 'react';
import { cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ReportWidgetCard from '@/app/ops-analysis/components/reportWidgetCard';

const rendererState = vi.hoisted(() => ({
  props: null as null | {
    readinessProbeVersion?: number;
    widgetId: string;
    onRenderStatus?: (result: { widgetId: string; status: string }) => void;
  },
}));

vi.mock('@dnd-kit/sortable', () => ({
  useSortable: () => ({
    attributes: {},
    listeners: {},
    setNodeRef: vi.fn(),
    transform: null,
    transition: undefined,
  }),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/app/ops-analysis/components/widgetDataRenderer', () => ({
  default: function WidgetRendererMock(props: {
    widgetId: string;
    readinessProbeVersion?: number;
    onRenderStatus?: (result: { widgetId: string; status: string }) => void;
  }) {
    rendererState.props = props;
    useEffect(() => {
      props.onRenderStatus?.({ widgetId: props.widgetId, status: 'ready' });
    }, [props.widgetId]);
    return <div data-testid="widget-runtime" />;
  },
}));

const section = {
  id: 'section-1',
  valueConfig: {
    name: '组件一',
    chartType: 'line',
  },
};

afterEach(() => {
  cleanup();
  rendererState.props = null;
});

describe('ReportWidgetCard PDF export readiness', () => {
  it('does not re-emit cached ready status when export probing starts', async () => {
    const onWidgetRenderStatus = vi.fn();
    const baseProps = {
      section: section as never,
      index: 0,
      unifiedFilterValues: {},
      filterDefinitions: [],
      filterSearchVersion: 1,
      editing: false,
      onEdit: vi.fn(),
      onDelete: vi.fn(),
      onWidgetRenderStatus,
    };
    const { rerender } = render(
      <ReportWidgetCard
        {...baseProps}
        eagerRuntime={false}
        readinessProbeVersion={0}
      />,
    );

    await waitFor(() => {
      expect(onWidgetRenderStatus).toHaveBeenCalledTimes(1);
    });
    expect(onWidgetRenderStatus.mock.calls[0][0]).toMatchObject({
      widgetId: section.id,
      status: 'ready',
    });

    rerender(
      <ReportWidgetCard
        {...baseProps}
        eagerRuntime
        pdfExportPreparing
        readinessProbeVersion={1}
      />,
    );

    await waitFor(() => {
      expect(rendererState.props?.readinessProbeVersion).toBe(1);
    });
    expect(onWidgetRenderStatus).toHaveBeenCalledTimes(1);
  });
});
