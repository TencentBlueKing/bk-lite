import { tableColumn } from '@/components/custom-table/tableColumn';
import { useTranslation } from '@/utils/i18n';
import { logMetricCard, logPanel, logTable } from './logPanel';
import { formatNumericValue } from '@/app/log/utils/common';

const FLOW_SEARCH_QUERY = 'collect_type:"flows"';
const FLOW_STATS_PREFIX = `${FLOW_SEARCH_QUERY} | stats by `;

export const usePacketbeatDashboard = () => {
  const { t } = useTranslation();

  return {
    name: t('log.analysis.packetbeat.dashboardName'),
    desc: '',
    id: '1',
    category: 'network',
    categoryName: t('log.analysis.category.network'),
    collectTypeName: 'flows',
    filters: {},
    other: {},
    view_sets: [
      logMetricCard('flowKpiCard', 0, {
        name: t('log.analysis.packetbeat.totalTrafficVolume'),
        description: '统计网络总流量，并与上一周期对比。',
        metricLabel: t('log.analysis.packetbeat.totalTrafficVolume'),
        field: 'networkbytes',
        searchQuery: FLOW_SEARCH_QUERY,
        query: `${FLOW_STATS_PREFIX}(_time:\${_time}) sum(network.bytes) as networkbytes | math networkbytes / 1024 / 1024 as networkbytes`
      }),
      logMetricCard('flowKpiCard', 3, {
        name: t('log.analysis.packetbeat.totalPacketVolume'),
        description: '统计网络总包数，并与上一周期对比。',
        color: '#155AEF',
        metricLabel: t('log.analysis.packetbeat.totalPacketVolume'),
        field: 'networkpackets',
        searchQuery: FLOW_SEARCH_QUERY,
        query: `${FLOW_STATS_PREFIX}(_time:\${_time}) sum(network.packets) as networkpackets`
      }),
      logMetricCard('flowKpiCard', 6, {
        name: t('log.analysis.packetbeat.flowRecordCount'),
        description: '统计流记录总数，并与上一周期对比。',
        color: '#15B77E',
        metricLabel: t('log.analysis.packetbeat.flowRecordCount'),
        field: 'flowcount',
        searchQuery: FLOW_SEARCH_QUERY,
        query: `${FLOW_STATS_PREFIX}(_time:\${_time}) count() as flowcount`
      }),
      logMetricCard('flowKpiCard', 9, {
        name: t('log.analysis.packetbeat.longLivedFlows'),
        description: '统计长时连接数，并与上一周期对比。',
        color: '#f5222d',
        metricLabel: t('log.analysis.packetbeat.longLivedFlows'),
        field: 'long_flows',
        searchQuery: `${FLOW_SEARCH_QUERY} event.duration:>60000000000`,
        query: `${FLOW_STATS_PREFIX}(_time:\${_time}) count() if (event.duration:>60000000000) as long_flows`
      }),
      logPanel(
        { h: 3, w: 8, x: 0, y: 2 },
        { name: '协议流量趋势图', moved: false, static: false },
        {
          chartType: 'flowTrend',
          displayMaps: {
            type: 'multiple',
            key: 'network.transport',
            value: 'networkbytes',
            tooltipField: 'network.transport'
          }
        },
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(_time:\${_time},network.transport) sum(network.bytes) as networkbytes | math networkbytes / 1024 / 1024 as networkbytes`
        }
      ),
      logPanel(
        { h: 3, w: 4, x: 8, y: 2 },
        { name: t('log.analysis.packetbeat.transportDistribution'), moved: false, static: false },
        {
          chartType: 'flowDonut',
          displayMaps: {
            type: 'single',
            key: 'network.transport',
            value: 'flowcount',
            tooltipField: 'network.transport'
          }
        },
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(network.transport) count() as flowcount | sort by (flowcount desc)`
        }
      ),
      logPanel(
        { h: 4, w: 3, x: 0, y: 5 },
        { name: '源 IP 流量 Top 10', moved: false, static: false },
        {
          chartType: 'flowBar',
          barColor: '#155AEF',
          displayMaps: { type: 'single', key: 'source.ip', value: 'src_bytes', tooltipField: 'source.ip' }
        },
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(source.ip) sum(network.bytes) as src_bytes | math src_bytes / 1024 / 1024 as src_bytes | sort by (src_bytes desc) | limit 10`
        }
      ),
      logPanel(
        { h: 4, w: 3, x: 3, y: 5 },
        { name: '目标端口流量 Top 10', moved: false, static: false },
        {
          chartType: 'flowBar',
          barColor: '#15B77E',
          displayMaps: {
            type: 'single',
            key: 'destination.port',
            value: 'dst_bytes',
            tooltipField: 'destination.port'
          }
        },
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(destination.port) sum(network.bytes) as dst_bytes | math dst_bytes / 1024 / 1024 as dst_bytes | sort by (dst_bytes desc) | limit 10`
        }
      ),
      logPanel(
        { h: 4, w: 6, x: 6, y: 5 },
        {
          name: t('log.analysis.packetbeat.highTrafficSankey'),
          moved: false,
          static: false,
          description:
          '展示高流量五元组关系，帮助定位源、目标、协议与端口之间的流量链路。'
        },
        {
          chartType: 'flowSankey',
          displayMaps: {
            sourceField: 'source.ip',
            targetField: 'destination.ip',
            valueField: 'flow_bytes',
            middleField: 'network.transport',
            tooltipFields: {
              flow_bytes: t('log.analysis.packetbeat.networkTrafficMB'),
              'source.ip': t('log.analysis.packetbeat.sourceIP'),
              'destination.ip': t('log.analysis.packetbeat.destinationIP'),
              'network.transport': t('log.analysis.packetbeat.transport'),
              'source.port': t('log.analysis.packetbeat.sourcePort'),
              'destination.port': t('log.analysis.packetbeat.destinationPort')
            }
          }
        },
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(source.ip,destination.ip,network.transport,source.port,destination.port) sum(network.bytes) as flow_bytes | math flow_bytes / 1024 / 1024 as flow_bytes | sort by (flow_bytes desc) | limit 20`
        }
      ),
      logPanel(
        { h: 4, w: 12, x: 0, y: 9 },
        { name: t('log.analysis.packetbeat.topFlowSessions'), moved: false, static: false },
        logTable('flowTable', [
          tableColumn('source.ip', t('log.analysis.packetbeat.sourceIP')),
          tableColumn('destination.ip', t('log.analysis.packetbeat.destinationIP')),
          tableColumn('network.transport', t('log.analysis.packetbeat.transport')),
          tableColumn('destination.port', t('log.analysis.packetbeat.destinationPort')),
          tableColumn('flow_bytes', t('log.analysis.packetbeat.networkTrafficMB'), {
            render: (val: string) => formatNumericValue(val)
          }),
          tableColumn('duration_sec', t('log.analysis.packetbeat.flowDurationSec'), {
            render: (val: string) => formatNumericValue(val)
          })
        ], { showIndex: true }),
        {
          searchQuery: FLOW_SEARCH_QUERY,
          query:
            `${FLOW_STATS_PREFIX}(source.ip,destination.ip,network.transport,destination.port) sum(network.bytes) as flow_bytes, max(event.duration) as duration_ns | math flow_bytes / 1024 / 1024 as flow_bytes | math duration_ns / 1000000000 as duration_sec | sort by (flow_bytes desc) | limit 20`
        }
      )
    ]
  };
};
