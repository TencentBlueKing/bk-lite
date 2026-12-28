import { act, cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Bar from '../comBar';
import Line from '../comLine';
import BarLine from '../comBarLine';
import Pie from '../comPie';
import Heatmap from '../comHeatmap';
import Scatter from '../comScatter';
import Sankey from '../comSankey';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/app/log/utils/common', () => ({ formatNumericValue: String }));
vi.mock('@/theme', () => ({
  useThemeMode: () => ({ mode: 'light' }),
  useThemeTokens: () => ({ chartPrimary: 'blue' })
}));
vi.mock('antd', () => ({ Spin: () => <span>loading</span> }));
vi.mock('@/components/chart-empty-state', () => ({ default: () => <span>empty</span> }));
vi.mock('../../components/chartLegend', () => ({ default: () => <span>legend</span> }));
vi.mock('echarts-for-react', () => ({
  default: ({ option }: { option: object }) => {
    rendered = option;
    return <span>chart</span>;
  }
}));

let rendered: object;
let resize: (entries: { contentRect: { width: number } }[]) => void;
const disconnect = vi.fn();
beforeEach(() => {
  disconnect.mockClear();
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: typeof resize) { resize = callback; }
    observe() {}
    disconnect = disconnect;
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const groups = ['alpha', 'beta'].map(namespace_id => ({
  namespace_id, data: [{ name: 1000, value: '3' }, { name: 2000, value: '7' }]
}));
const slices = [{ name: 'a', value: 1 }, { name: 'b', value: 2 }];
const cases = [
  { Chart: Bar, rawData: groups, width: 368 },
  { Chart: Line, rawData: groups, width: 368 },
  { Chart: BarLine, rawData: groups, width: 368 },
  { Chart: Pie, rawData: slices, width: 318 },
  { Chart: Heatmap, rawData: [{ _time: '2026-01-01', container_name: 'web', errcount: 1 }] },
  { Chart: Scatter, rawData: [{ x: 1, y: 2 }] },
  { Chart: Sankey, rawData: [{ 'source.ip': 'a', 'destination.ip': 'b', flow_bytes: 5 }] }
];

it.each(cases)('reports readiness and releases the legend observer for $Chart.name', ({ Chart, rawData, width }) => {
  const onReady = vi.fn();
  const { container, rerender } = render(<Chart loading rawData={rawData} onReady={onReady} />);
  expect(container.textContent).toBe('loading');
  expect(onReady).not.toHaveBeenCalled();
  rerender(<Chart rawData={rawData} onReady={onReady} />);
  expect(onReady).toHaveBeenLastCalledWith(true);
  expect(container.textContent).toContain('chart');
  if (width) {
    expect(container.textContent).toContain('legend');
    act(() => resize([{ contentRect: { width: width - 1 } }]));
    expect(container.textContent).toBe('chart');
    act(() => resize([{ contentRect: { width } }]));
    expect(container.textContent).toContain('legend');
  }
  rerender(<Chart rawData={[]} onReady={onReady} />);
  expect(onReady).toHaveBeenLastCalledWith(false);
  expect(container.textContent).toBe('empty');
  if (width) expect(disconnect).toHaveBeenCalledTimes(1);
});

it('preserves the pie to bar transition and the independent legend cutoff', () => {
  const { container, rerender } = render(<Pie rawData={slices} />);
  expect(container.textContent).toContain('legend');
  rerender(<Pie rawData={[...slices, ...slices, ...slices]} />);
  expect(container.textContent).toBe('chart');
  expect(rendered).toMatchObject({ series: [{ type: 'bar' }] });
});

it('keeps category and value formatting when a bar chart changes orientation', () => {
  const { rerender } = render(<Bar rawData={groups} />);
  interface Axis { axisLabel: { formatter: (value: string | number) => string } }
  const axes = () => rendered as { xAxis: Axis; yAxis: Axis };
  const label = 'abcdefghijklmnop';
  expect(axes().xAxis.axisLabel.formatter(label)).toBe(label);
  expect(axes().yAxis.axisLabel.formatter(1000)).toBe('1.0k');
  rerender(<Bar rawData={groups} config={{ direction: 'horizontal' }} />);
  expect(axes().xAxis.axisLabel.formatter(999)).toBe('999');
  expect(axes().yAxis.axisLabel.formatter(label)).toBe('abcdefghijkl...');
});

it('keeps the distinct series name and null handling in line and bar tooltips', () => {
  const { rerender } = render(<Line rawData={groups} />);
  const points = [{ axisValueLabel: 'time', color: 'red', seriesName: '', value: null }];
  const tooltip = () => (rendered as { tooltip: { formatter: (data: typeof points) => string } }).tooltip;
  expect(tooltip().formatter(points)).toContain('<span>告警数: --</span>');
  rerender(<Bar rawData={groups} />);
  expect(tooltip().formatter(points)).toContain('<span>: null</span>');
});
