import { cleanup, render } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { DockerAreaChart, DockerDualLine } from '../docker';
import { MysqlInstanceBar } from '../mysql';
import { RedisInstanceBar, RedisNodeCompareBar, RedisTrendLine } from '../redis';

interface ChartOption {
  series: { name: string; data: number[]; symbol: string; yAxisIndex?: number }[];
  legend: { show?: boolean };
  grid: { top: number; right: number };
  yAxis: object | object[];
}

let option: ChartOption;
vi.mock('@/theme', () => ({
  useThemeMode: () => ({ mode: 'light' }),
  useThemeTokens: () => ({ chartPrimary: 'blue' })
}));
vi.mock('echarts-for-react', () => ({
  default: (props: { option: ChartOption }) => {
    option = props.option;
    return null;
  }
}));

afterEach(cleanup);

it('同一组数据按实例图类型选择默认字段，保留反序和自定义映射', () => {
  const rows = [
    { node_ip: 'A', log_count: '12', slow_count: 1 },
    { node_ip: 'B', log_count: 3, slow_count: 'invalid' }
  ];
  const { rerender } = render(<MysqlInstanceBar rawData={rows} />);
  expect(option.series[0].data).toEqual([0, 1]);
  rerender(<RedisInstanceBar rawData={rows} />);
  expect(option.series[0].data).toEqual([3, 12]);
  rerender(<RedisInstanceBar rawData={rows} config={{ displayMaps: { key: 'node_ip', value: 'slow_count' } }} />);
  expect(option.series[0].data).toEqual([0, 1]);
  expect(rows[0].node_ip).toBe('A');
});

it('Redis 只有出现正错误数时才展示右轴和图例', () => {
  const { rerender } = render(<RedisTrendLine rawData={[{ total_count: 5, err_count: 0 }]} />);
  expect(option.legend.show).toBe(false);
  expect(option.yAxis).toHaveLength(1);
  expect(option.grid).toMatchObject({ top: 16, right: 16 });
  rerender(<RedisTrendLine rawData={[{ total_count: 5, err_count: 2 }]} />);
  expect(option.legend.show).toBe(true);
  expect(option.series[1]).toMatchObject({ data: [2], yAxisIndex: 1 });
  expect(option.grid).toMatchObject({ top: 36, right: 52 });
});

it('Docker 的第二字段即使全为零也保留，面积图共享轴，双线图各有一条轴', () => {
  const props = {
    config: { displayMaps: { barField: 'count', lineField: 'failed' } },
    rawData: [{ count: '7', failed: 0 }]
  };
  const { rerender } = render(<DockerAreaChart {...props} />);
  expect(Array.isArray(option.yAxis)).toBe(false);
  expect(option.series[1]).toMatchObject({ name: 'failed', symbol: 'circle', data: [0] });
  rerender(<DockerDualLine {...props} />);
  expect(option.yAxis).toHaveLength(2);
  expect(option.series[1]).toMatchObject({ name: 'failed', symbol: 'none', yAxisIndex: 1, data: [0] });
});

it('Redis 节点对比始终取日志量和错误数，并保留带单位数值的解析方式', () => {
  const rows = [
    { node_ip: 'A', log_count: '4.5k', err_count: 0 },
    { node_ip: 'B', log_count: null, err_count: 'n/a' }
  ];
  render(<RedisNodeCompareBar rawData={rows} />);
  expect(option.series).toMatchObject([
    { name: '日志量', data: [0, 4.5] },
    { name: '错误数', data: [0, 0] }
  ]);
});
