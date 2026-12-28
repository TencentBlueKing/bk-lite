import type {
  ChartConfig,
  SimpleMetricConfig,
  SummaryCardConfig
} from '../simple-dashboard-core';
import {
  GENERIC_DEVICE_TEMPERATURE_CHART_GUIDE,
  GENERIC_DEVICE_TEMPERATURE_KPI_GUIDE
} from '../device-temperature-guide';

type Reading = Pick<SimpleMetricConfig, 'description' | 'query'>;
type Usage = Reading & { guide: string };

const resources = {
  device_cpu_usage: { title: 'CPU 使用率', color: '#2f6bff', icon: 'thunder' },
  device_memory_usage: { title: '内存使用率', color: '#ff8a1f', icon: 'memory' }
} as const;

function usagePanel(
  name: keyof typeof resources,
  { description, query, guide, footer }: Usage & Pick<SummaryCardConfig, 'footer'>
) {
  const { title, color, icon } = resources[name];
  const unit = 'percent';
  const metric: SimpleMetricConfig = { name, display_name: title, description, unit, query, color };
  const card: SummaryCardConfig = {
    title,
    metric: name,
    unit,
    color,
    icon,
    compare: true,
    compareFavorableDirection: 'down',
    guide: [{ label: title, detail: guide }],
    ...(footer && { footer })
  };
  return { metric, card, series: { metric: name, label: title, color, unit: metric.unit } };
}

// 聚合方式和多品牌回退顺序由各对象的查询决定。
export function buildDeviceResources(options: {
  cpu: Usage;
  memory: Usage & Pick<SummaryCardConfig, 'footer'>;
  guide: string;
}) {
  const cpu = usagePanel('device_cpu_usage', options.cpu);
  const memory = usagePanel('device_memory_usage', options.memory);
  const chart: ChartConfig = {
    title: 'CPU 与内存使用率趋势',
    subtitle: 'CPU、内存',
    metric: cpu.metric.name,
    guide: [{ label: '资源使用率', detail: options.guide }],
    series: [cpu.series, memory.series]
  };
  return {
    metrics: [cpu.metric, memory.metric],
    cards: [cpu.card, memory.card],
    chart
  };
}

export function buildTemperaturePanel({
  query,
  description,
  title = '机箱温度趋势',
  subtitle = '最高温度（℃）'
}: Reading & { title?: string; subtitle?: string }) {
  const name = 'device_temperature_celsius';
  const label = '最高温度';
  const color = '#f5222d';
  const unit = 'celsius';
  const metric: SimpleMetricConfig = { name, display_name: label, description, unit, query, color };
  const card: SummaryCardConfig = {
    title: label,
    metric: name,
    unit,
    color,
    icon: 'health',
    compare: true,
    compareFavorableDirection: 'down',
    guide: GENERIC_DEVICE_TEMPERATURE_KPI_GUIDE
  };
  const chart: ChartConfig = {
    title,
    subtitle,
    metric: name,
    guide: GENERIC_DEVICE_TEMPERATURE_CHART_GUIDE,
    series: [{ metric: name, label, color, unit }]
  };
  return { metric, card, chart };
}

const hardwareStates = {
  device_fan_state: { label: '风扇状态', color: '#13c2c2' },
  device_psu_state: { label: '电源状态', color: '#722ed1' }
};

export function buildHardwareState(
  name: keyof typeof hardwareStates,
  { description, guide }: { description: string; guide: string }
) {
  const { label, color } = hardwareStates[name];
  const unit = 'none';
  const query = `max(${name}{__$labels__}) by (instance_id)`;
  const metric: SimpleMetricConfig = { name, display_name: label, description, unit, query, color };
  const chart: ChartConfig = {
    title: label,
    subtitle: '状态值随时间（1=正常）',
    metric: name,
    guide: [{ label, detail: guide }],
    series: [{ metric: name, label, color, unit }]
  };
  return { metric, chart };
}
