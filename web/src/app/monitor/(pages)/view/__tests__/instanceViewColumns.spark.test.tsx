import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { MetricItem, ObjectItem, TableDataItem } from '@/app/monitor/types';
import {
  buildDisplayFieldColumns,
  buildInstanceViewColumns,
  displayFieldKey,
  instanceListIncludesSpark
} from '../instanceViewColumns';

vi.mock('@/app/monitor/dashboards/shared/widgets/mini-trend-chart', () => ({
  MiniTrendChart: ({
    data
  }: {
    data: Array<{ time: number; value1?: number }>;
  }) => <div data-testid="mini-trend-chart">{data.map((point) => point.value1).join(',')}</div>
}));

const metrics = [
  {
    id: 1,
    name: 'http_response_result_code',
    monitor_plugin_name: 'Website',
    data_type: 'Enum',
    unit: '[{"id":0,"name":"成功"}]',
    dimensions: []
  },
  {
    id: 2,
    name: 'http_node_success_rate',
    monitor_plugin_name: 'Website',
    data_type: 'Number',
    unit: 'percent',
    dimensions: []
  },
  {
    id: 3,
    name: 'http_response_response_time',
    monitor_plugin_name: 'Website',
    data_type: 'Number',
    unit: 'ms',
    dimensions: []
  },
  {
    id: 4,
    name: 'http_response_http_response_code',
    monitor_plugin_name: 'Website',
    data_type: 'Number',
    unit: 'none',
    dimensions: []
  },
  {
    id: 5,
    name: 'cpu_usage',
    monitor_plugin_name: 'Host',
    data_type: 'Number',
    unit: 'percent',
    dimensions: []
  }
] as unknown as MetricItem[];

const websiteFields = [
  {
    name: '拨测结果',
    sort_order: 0,
    metrics: [{ plugin: 'Website', metric: 'http_response_result_code' }]
  },
  {
    name: '单点成功率',
    sort_order: 1,
    metrics: [{ plugin: 'Website', metric: 'http_node_success_rate' }]
  },
  {
    name: 'HTTP 响应时间',
    sort_order: 2,
    metrics: [{ plugin: 'Website', metric: 'http_response_response_time' }]
  },
  {
    name: 'HTTP 响应状态码',
    sort_order: 3,
    metrics: [{ plugin: 'Website', metric: 'http_response_http_response_code' }]
  }
];

const hostFields = [
  {
    name: 'CPU',
    sort_order: 0,
    metrics: [{ plugin: 'Host', metric: 'cpu_usage' }]
  }
];

const record: TableDataItem = {
  instance_id: 'site',
  [displayFieldKey('Website', 'http_response_result_code')]: {
    value: '0',
    unit: ''
  },
  [displayFieldKey('Website', 'http_node_success_rate')]: {
    value: '100',
    unit: '%',
    spark: [
      { time: 1, value: 90 },
      { time: 2, value: 100 }
    ]
  },
  [displayFieldKey('Website', 'http_response_response_time')]: {
    value: '53.49',
    unit: 'ms',
    spark: [
      { time: 1, value: 40 },
      { time: 2, value: 53.49 }
    ]
  },
  [displayFieldKey('Website', 'http_response_http_response_code')]: {
    value: '200',
    unit: '',
    spark: []
  },
  [displayFieldKey('Host', 'cpu_usage')]: {
    value: '80',
    unit: '%',
    spark: [
      { time: 1, value: 70 },
      { time: 2, value: 80 }
    ]
  }
};

const formatCell = (
  _metric: unknown,
  value: string | number | undefined,
  unit?: string
) => {
  if (value == null || value === '') return '--';
  if (!unit || unit === 'none') return String(value);
  return `${value} ${unit}`;
};

const renderColumn = (
  title: string,
  fields: typeof websiteFields,
  includeSpark?: boolean
) => {
  const columns = buildDisplayFieldColumns({
    displayFields: fields,
    metrics,
    getEnumValueUnit: formatCell,
    includeDimensionTooltip: false,
    includeSpark
  });
  const column = columns.find((item) => item.title === title);
  expect(column).toBeTruthy();
  render(<>{column?.render?.(undefined, record, 0)}</>);
  return columns;
};

describe('instance list spark', () => {
  afterEach(() => {
    cleanup();
  });

  it('requests spark only for the website instance list', () => {
    expect(instanceListIncludesSpark('Website')).toBe(true);
    expect(instanceListIncludesSpark('Host')).toBe(false);
    expect(instanceListIncludesSpark(undefined)).toBe(false);
    expect(instanceListIncludesSpark('website')).toBe(false);
  });

  it('keeps the progress bar when spark is not requested', () => {
    renderColumn('单点成功率', websiteFields);
    expect(screen.getByRole('progressbar')).toBeTruthy();
    expect(screen.queryByTestId('instance-metric-spark')).toBeNull();
  });

  it('keeps other objects on the progress bar even if spark data is present', () => {
    renderColumn('CPU', hostFields);
    expect(screen.getByRole('progressbar')).toBeTruthy();
    expect(screen.queryByTestId('instance-metric-spark')).toBeNull();
  });

  it('draws spark beside the current value and drops the success-rate bar', () => {
    const columns = renderColumn('单点成功率', websiteFields, true);
    expect(columns.map((column) => column.title)).toEqual([
      '拨测结果',
      '单点成功率',
      'HTTP 响应时间',
      'HTTP 响应状态码'
    ]);
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByText('100.00%')).toBeTruthy();
    expect(screen.getByTestId('mini-trend-chart').textContent).toBe('90,100');
  });

  it('draws the response-time spark without replacing the instant value', () => {
    renderColumn('HTTP 响应时间', websiteFields, true);
    expect(screen.getByText('53.49 ms')).toBeTruthy();
    expect(screen.getByTestId('mini-trend-chart').textContent).toBe('40,53.49');
  });

  it('leaves the status code as the current value when there are no points', () => {
    renderColumn('HTTP 响应状态码', websiteFields, true);
    expect(screen.getByText('200')).toBeTruthy();
    expect(screen.queryByTestId('instance-metric-spark')).toBeNull();
    expect(screen.queryByTestId('mini-trend-chart')).toBeNull();
  });

  it('does not draw a spark on the probe result', () => {
    const probed = {
      ...record,
      [displayFieldKey('Website', 'http_response_result_code')]: {
        value: '0',
        unit: '',
        spark: [
          { time: 1, value: 0 },
          { time: 2, value: 1 }
        ]
      }
    };
    const columns = buildDisplayFieldColumns({
      displayFields: websiteFields,
      metrics,
      getEnumValueUnit: (_metric, value) => String(value ?? '--'),
      includeDimensionTooltip: false,
      includeSpark: true
    });
    const column = columns.find((item) => item.title === '拨测结果');
    render(<>{column?.render?.(undefined, probed, 0)}</>);
    expect(screen.getByText('0')).toBeTruthy();
    expect(screen.queryByTestId('instance-metric-spark')).toBeNull();
  });

  it('does not invent a flat line when spark points are missing', () => {
    const bare = {
      ...record,
      [displayFieldKey('Website', 'http_response_response_time')]: {
        value: '53.49',
        unit: 'ms'
      }
    };
    const columns = buildDisplayFieldColumns({
      displayFields: websiteFields,
      metrics,
      getEnumValueUnit: formatCell,
      includeDimensionTooltip: false,
      includeSpark: true
    });
    const column = columns.find((item) => item.title === 'HTTP 响应时间');
    render(<>{column?.render?.(undefined, bare, 0)}</>);
    expect(screen.getByText('53.49 ms')).toBeTruthy();
    expect(screen.queryByTestId('mini-trend-chart')).toBeNull();
  });

  it('keeps the instance column builder from drawing spark unless asked', () => {
    const target = {
      id: 1,
      name: 'Website',
      type: 'Web',
      description: '',
      display_name: '网站',
      level: 'base',
      display_fields: websiteFields
    } as ObjectItem;
    const plain = buildInstanceViewColumns({
      objects: [target],
      targetObject: target,
      t: (key) => key,
      convertToLocalizedTime: (value) => value,
      metrics,
      getEnumValueUnit: (_metric, value) => String(value ?? '--'),
      includeDimensionTooltip: false
    });
    const sparked = buildInstanceViewColumns({
      objects: [target],
      targetObject: target,
      t: (key) => key,
      convertToLocalizedTime: (value) => value,
      metrics,
      getEnumValueUnit: () => '100.00%',
      includeDimensionTooltip: false,
      includeSpark: true
    });
    const titles = (columns: { title?: unknown }[]) =>
      columns.map((column) => String(column.title));
    expect(titles(sparked).filter((title) => websiteFields.some((field) => field.name === title))).toEqual(
      titles(plain).filter((title) => websiteFields.some((field) => field.name === title))
    );
    const plainRate = plain.find((column) => column.title === '单点成功率');
    render(<>{plainRate?.render?.(undefined, record, 0)}</>);
    expect(screen.getByRole('progressbar')).toBeTruthy();
    cleanup();
    const sparkRate = sparked.find((column) => column.title === '单点成功率');
    render(<>{sparkRate?.render?.(undefined, record, 0)}</>);
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByTestId('mini-trend-chart')).toBeTruthy();
  });
});
