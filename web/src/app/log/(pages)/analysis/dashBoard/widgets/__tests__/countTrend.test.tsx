import { cleanup, render } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ApacheTrend from '../apache/apacheTrend';
import ElasticsearchTrend from '../elasticsearch/elasticsearchTrend';
import FileIntegrityTrend from '../fileIntegrity/fileIntegrityTrend';
import KafkaTrend from '../kafka/kafkaTrend';
import MongodbTrend from '../mongodb/mongodbTrend';
import NginxTrend from '../nginx/nginxTrend';
import PostgresqlTrend from '../postgresql/postgresqlTrend';
import RabbitmqTrend from '../rabbitmq/rabbitmqTrend';
import SyslogTrend from '../syslog/syslogTrend';
import WindowsEventTrend from '../windowsEvent/windowsEventTrend';

interface Axis {
  axisLabel: { formatter: (value: number) => string };
}

let option: {
  yAxis: Axis | Axis[];
  series: { name: string; data: number[]; type: string; yAxisIndex?: number }[];
};

vi.mock('echarts-for-react', () => ({
  default: (props: { option: typeof option }) => {
    option = props.option;
    return null;
  }
}));
vi.mock('@/theme', () => ({
  useThemeMode: () => ({ mode: 'light' }),
  useThemeTokens: () => ({ chartPrimary: 'blue', chartWarning: 'orange', chartError: 'red', chartSuccess: 'green' })
}));

afterEach(cleanup);

it.each([
  ['Apache', ApacheTrend, 'error5xx', '5xx 请求数', 'bll', '000', '2k'],
  ['Nginx', NginxTrend, 'error5xx', '5xx 请求数', 'bll', '000', '2k'],
  ['Kafka', KafkaTrend, 'stack_count', '异常堆栈日志数', 'blll', '0111', '2k'],
  ['MongoDB', MongodbTrend, 'slow_count', '慢操作数', 'blll', '0111', '2k'],
  ['PostgreSQL', PostgresqlTrend, 'client_count', '客户端活跃数', 'blll', '0111', '2k'],
  ['Elasticsearch', ElasticsearchTrend, 'slow_count', '慢日志数', 'llll', '0111', '2k'],
  ['RabbitMQ', RabbitmqTrend, 'event_count', '关键事件数', 'blll', '0111', '2K'],
  ['Syslog', SyslogTrend, 'high_count', '高危日志数（条）', 'bl', '01', '2k'],
  ['Windows', WindowsEventTrend, 'login_fail', '登录失败数', 'llll', '0000', '2k'],
  ['文件完整性', FileIntegrityTrend, 'permission_count', '权限变更', 'bbbl', '0001', '1.5k']
] as const)('%s 保留指标顺序、坐标轴和刻度', (_, Trend, field, name, kinds, axes, tick) => {
  const rows = [
    { _time: '2026-01-01T00:02:00Z', [field]: '23' },
    { _time: '2026-01-01T00:00:00Z', [field]: 7 },
    { _time: '2026-01-01T00:01:00Z' }
  ];
  render(<Trend rawData={rows} />);
  expect(rows[0][field]).toBe('23');
  expect(option.series.at(-1)).toMatchObject({ name, data: [7, 0, 23] });
  expect(option.series.map((s) => s.type[0]).join('')).toBe(kinds);
  expect(option.series.map((s) => s.yAxisIndex ?? 0).join('')).toBe(axes);
  expect(Array.isArray(option.yAxis)).toBe(axes.includes('1'));
  const left = Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis;
  expect(left.axisLabel.formatter(1500)).toBe(tick);
});
