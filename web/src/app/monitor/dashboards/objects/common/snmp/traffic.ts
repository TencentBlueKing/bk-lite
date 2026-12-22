import type {
  ChartConfig,
  SimpleDashboardConfig,
  SimpleMetricConfig,
  SummaryCardConfig
} from '../simple-dashboard-core';

interface TrafficDescriptions {
  uptime?: string;
  incoming?: string;
  outgoing?: string;
}

// IF-MIB 接口与运行时长可单独排版，各对象拥有独立的指标和卡片。
export function buildDeviceTraffic(
  descriptions: TrafficDescriptions & { incomingGuide?: string; chartGuide?: string } = {}
) {
  const uptime: SimpleMetricConfig = {
    name: 'snmp_uptime',
    display_name: '运行时长',
    description: descriptions.uptime ?? '设备自上次重启以来的持续运行时间，反映设备稳定性。',
    unit: 's',
    query: 'sum(snmp_uptime{__$labels__} / 100) by (instance_id)',
    color: '#597ef7'
  };
  const incoming: SimpleMetricConfig = {
    name: 'device_total_incoming_traffic',
    display_name: '入向总流量',
    description: descriptions.incoming ?? '设备所有接口入向流量速率之和（字节/秒）。',
    unit: 'byteps',
    query:
      '(sum(rate(interface_ifHCInOctets{__$labels__}[__$window__])) by (instance_id)) or (sum(rate(interface_ifInOctets{__$labels__}[__$window__])) by (instance_id))',
    color: '#27c274'
  };
  const outgoing: SimpleMetricConfig = {
    name: 'device_total_outgoing_traffic',
    display_name: '出向总流量',
    description: descriptions.outgoing ?? '设备所有接口出向流量速率之和（字节/秒）。',
    unit: 'byteps',
    query:
      '(sum(rate(interface_ifHCOutOctets{__$labels__}[__$window__])) by (instance_id)) or (sum(rate(interface_ifOutOctets{__$labels__}[__$window__])) by (instance_id))',
    color: '#2f6bff'
  };
  const uptimeCard: SummaryCardConfig = {
    title: '运行时长',
    metric: 'snmp_uptime',
    unit: 's',
    formatter: 'duration',
    isUptimeCard: true,
    icon: 'clock',
    color: '#597ef7',
    guide: [{ label: '运行时长', detail: '设备自上次重启后的持续运行时间；期间发生重启会重新计时。' }],
    footer: [{ label: '启动', metric: 'snmp_uptime', formatter: 'startedAt' }]
  };
  const incomingCard: SummaryCardConfig = {
    title: '入向总流量',
    metric: 'device_total_incoming_traffic',
    unit: 'byteps',
    color: '#27c274',
    icon: 'api',
    guide: [{
      label: '入向总流量',
      detail: descriptions.incomingGuide ?? '全部接口入向字节速率；突增优先查广播风暴、异常主机与上联拥塞。'
    }],
    footer: [{ label: '出向', metric: 'device_total_outgoing_traffic', unit: 'byteps' }]
  };
  const outgoingCard: SummaryCardConfig = {
    title: '出向总流量',
    metric: 'device_total_outgoing_traffic',
    unit: 'byteps',
    color: '#2f6bff',
    icon: 'api',
    guide: [{ label: '出向总流量', detail: '全部接口出向字节速率；与入向长期严重不对称时排查路由环路或镜像口。' }]
  };
  const chart: ChartConfig = {
    title: '设备收发流量趋势',
    subtitle: '入向、出向',
    metric: 'device_total_incoming_traffic',
    guide: [{
      label: '收发流量',
      detail: descriptions.chartGuide ?? '对比入/出向总流量；突增查风暴与上联，持续高水位结合接口错误计数排查。'
    }],
    series: [
      { metric: 'device_total_incoming_traffic', label: '入向', color: '#27c274', unit: 'byteps' },
      { metric: 'device_total_outgoing_traffic', label: '出向', color: '#2f6bff', unit: 'byteps' }
    ]
  };

  return { uptime, rates: [incoming, outgoing], uptimeCard, incomingCard, outgoingCard, chart };
}

export function buildTrafficPanels(descriptions: TrafficDescriptions = {}): Pick<
  SimpleDashboardConfig,
  'metaItems' | 'metrics' | 'summaryCards' | 'charts' | 'ringPanels' | 'statusPanels' | 'details'
> {
  const traffic = buildDeviceTraffic({
    uptime: descriptions.uptime,
    incoming: descriptions.incoming ?? '设备所有接口入向流量速率之和（字节/秒），取自 64 位 ifHCInOctets。',
    outgoing: descriptions.outgoing ?? '设备所有接口出向流量速率之和（字节/秒），取自 64 位 ifHCOutOctets。'
  });
  return {
    metaItems: ['Telegraf', 'snmp'],
    metrics: [traffic.uptime, ...traffic.rates],
    summaryCards: [traffic.uptimeCard, traffic.incomingCard, traffic.outgoingCard],
    charts: [traffic.chart],
    ringPanels: [],
    statusPanels: [],
    details: []
  };
}
