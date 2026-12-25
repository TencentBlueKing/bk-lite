import React from 'react';
import { IntlProvider } from 'react-intl';
import { act, cleanup, render as renderComponent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const chartSpy = vi.hoisted(() => ({
  mounts: 0,
  optionDeliveries: 0,
  lastOption: null as unknown,
  onEvents: null as { finished?: () => void } | null,
}));

const render = (element: React.ReactElement) => renderComponent(element, {
  wrapper: ({ children }) => <IntlProvider locale="zh-CN">{children}</IntlProvider>,
});

vi.mock('@/app/ops-analysis/components/widget-viewport', () => ({
  toCanvasPixels: (value: number) => value,
  useWidgetViewport: () => ({ scale: 1 }),
}));

vi.mock('echarts-for-react', () => {
  const MockEcharts = React.forwardRef(
    (
      {
        option,
        onEvents,
      }: {
        option: unknown;
        onEvents?: { finished?: () => void };
      },
      _ref: React.ForwardedRef<unknown>,
    ) => {
      React.useEffect(() => {
        chartSpy.mounts += 1;
        chartSpy.onEvents = onEvents ?? null;
      }, [onEvents]);

      React.useEffect(() => {
        chartSpy.optionDeliveries += 1;
        chartSpy.lastOption = option;
      }, [option]);

      return <div data-testid="echarts" />;
    },
  );
  MockEcharts.displayName = 'MockEcharts';
  return { default: MockEcharts };
});

import OpsAnalysisPie from '@/app/ops-analysis/components/ops-analysis-widgets/pie';
import ComPie from '@/app/ops-analysis/components/widgets/comPie';

const pieData = [
  { name: '未分派', value: 12 },
  { name: '待响应', value: 8 },
];

const resetSpy = () => {
  chartSpy.mounts = 0;
  chartSpy.optionDeliveries = 0;
  chartSpy.lastOption = null;
  chartSpy.onEvents = null;
};

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

describe('pie load-time option delivery', () => {
  afterEach(() => {
    cleanup();
    resetSpy();
  });

  it('delivers option once after ComPie leaves loading', async () => {
    const view = render(<ComPie rawData={pieData} loading />);
    expect(chartSpy.mounts).toBe(0);

    view.rerender(<ComPie rawData={pieData} loading={false} />);
    await flush();
    view.rerender(<ComPie rawData={pieData} loading={false} />);
    await flush();

    expect({
      mounts: chartSpy.mounts,
      optionDeliveries: chartSpy.optionDeliveries,
    }).toEqual({
      mounts: 1,
      optionDeliveries: 1,
    });
  });

  it('delivers option once after OpsAnalysisPie leaves loading', async () => {
    const view = render(<OpsAnalysisPie rawData={pieData} loading />);
    expect(chartSpy.mounts).toBe(0);

    view.rerender(<OpsAnalysisPie rawData={pieData} loading={false} />);
    await flush();
    view.rerender(<OpsAnalysisPie rawData={pieData} loading={false} />);
    await flush();

    expect({
      mounts: chartSpy.mounts,
      optionDeliveries: chartSpy.optionDeliveries,
    }).toEqual({
      mounts: 1,
      optionDeliveries: 1,
    });
  });

  it('does not mark ComPie ready until the pie animation finished event', async () => {
    const onReady = vi.fn();
    render(<ComPie rawData={pieData} loading={false} onReady={onReady} />);
    await flush();

    expect(onReady).not.toHaveBeenCalled();

    act(() => {
      chartSpy.onEvents?.finished?.();
    });

    expect(onReady).toHaveBeenCalledTimes(1);
    expect(onReady).toHaveBeenCalledWith(true);
  });

  it('does not mark OpsAnalysisPie ready until the pie animation finished event', async () => {
    const onReady = vi.fn();
    render(<OpsAnalysisPie rawData={pieData} loading={false} onReady={onReady} />);
    await flush();

    expect(onReady).not.toHaveBeenCalled();

    act(() => {
      chartSpy.onEvents?.finished?.();
    });

    expect(onReady).toHaveBeenCalledTimes(1);
    expect(onReady).toHaveBeenCalledWith(true);
  });

  it('draws a truncated category pie without a page-share notice', async () => {
    render(
      <ComPie
        rawData={[
          { name: '主机', value: 8 },
          { name: '网络', value: 2 },
        ]}
        loading={false}
      />,
    );
    await flush();
    expect(screen.queryByText(/piePageShare|当前页占比/)).toBeNull();
    expect(screen.getByTestId('echarts')).toBeTruthy();
  });
});
