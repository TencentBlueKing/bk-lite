import { dashboardMetrics, display, formulaMetric, palette, rawMetric } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card, chart } = dashboardMetrics([
  rawMetric('docker_n_containers_running', '运行容器数', display('counts', palette.green, 'Docker 主机上当前处于运行状态的容器数量。')),
  rawMetric('docker_n_containers', '总容器数', display('counts', palette.blue, 'Docker 主机上的容器总数量。')),
  rawMetric('docker_n_containers_stopped', '停止容器数', display('counts', palette.orange, 'Docker 主机上当前停止的容器数量。')),
  formulaMetric('docker_stopped_pct', '停止容器占比',
    display('percent', palette.orange, '由停止容器数与总容器数推导出的停止占比（停止 / 总容器），反映容器存活健康度。'),
    'clamp_max(100 * (docker_n_containers_stopped{__$labels__} / clamp_min(docker_n_containers{__$labels__}, 1)), 100)'
  ),
  formulaMetric('docker_container_status_restart_count', '容器重启次数',
    display('counts', palette.orange, '主机下所有容器重启次数合计，用于识别不稳定容器。'),
    'sum(docker_container_status_restart_count{__$labels__}) by (instance_id)'
  ),
  formulaMetric('docker_container_restart_recent', '时段内重启',
    display('counts', palette.red, '当前所选时间范围内，主机下所有容器重启增量合计；区分期间新发生的崩溃循环与历史遗留。速率/增量窗口与时间选择器一致。'),
    'clamp_min(sum(increase(docker_container_status_restart_count{__$labels__}[__$window__])) by (instance_id), 0)'
  ),
  formulaMetric('docker_container_cpu_usage_percent', '容器 CPU 使用率',
    display('percent', palette.blue, '主机下各容器 CPU 使用率的最大值，用于发现算力打满的容器。'),
    'max(docker_container_cpu_usage_percent{__$labels__}) by (instance_id)'
  ),
  formulaMetric('docker_container_mem_usage_percent', '容器内存使用率',
    display('percent', palette.violet, '主机下各容器内存使用率的最大值，用于发现逼近内存上限的容器。'),
    'max(docker_container_mem_usage_percent{__$labels__}) by (instance_id)'
  ),
  formulaMetric('docker_container_mem_usage', '容器内存使用量',
    display('bytes', palette.violet, '主机下各容器内存使用量的最大值。'),
    'max(docker_container_mem_usage{__$labels__}) by (instance_id)'
  ),
  formulaMetric('docker_container_blkio_io_service_bytes_recursive_read_rate', '块设备读取速率',
    display('byteps', palette.teal, '主机下容器块设备读取字节速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_blkio_io_service_bytes_recursive_read{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('docker_container_blkio_io_service_bytes_recursive_write_rate', '块设备写入速率',
    display('byteps', palette.orange, '主机下容器块设备写入字节速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_blkio_io_service_bytes_recursive_write{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('docker_container_net_rx_bytes_rate', '网络接收速率',
    display('byteps', palette.blue, '主机下容器网络接收字节速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_net_rx_bytes{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('docker_container_net_tx_bytes_rate', '网络发送速率',
    display('byteps', palette.green, '主机下容器网络发送字节速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_net_tx_bytes{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('docker_container_net_rx_errors_rate', '网络接收错误速率',
    display('cps', palette.red, '主机下容器网络接收错误速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_net_rx_errors{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('docker_container_net_tx_errors_rate', '网络发送错误速率',
    display('cps', palette.gold, '主机下容器网络发送错误速率合计。计算窗口与时间选择器一致。'),
    'sum(rate(docker_container_net_tx_errors{__$labels__}[__$window__])) by (instance_id)'
  ),
]);

export const DOCKER_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'docker',
  pageTitle: 'Docker 监控仪表盘',
  objectFallbackName: 'Docker',
  instanceType: 'docker',
  collectionStatusQuery: "count({instance_type='docker', collect_type='docker', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'docker'],
  metrics,
  summaryCards: [
    card('docker_n_containers_running', {
      unit: false,
      icon: 'node',
      guide: [{
        label: '运行容器',
        detail: '当前运行中的容器数。请对照脚注停止数与「停止容器占比」「时段内重启」：停止偏多查退出原因，时段内重启非零优先查崩溃循环。'
      }],
      footer: [{ label: '停止容器', metric: 'docker_n_containers_stopped', unit: 'counts' }]
    }),
    card('docker_stopped_pct', {
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '停止容器占总容器的比例，越高说明越多容器处于非运行状态，需排查异常退出原因。',
      footer: [{ label: '停止数', metric: 'docker_n_containers_stopped', unit: 'counts' }]
    }),
    card('docker_container_restart_recent', {
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '当前所选时间范围内，主机下所有容器重启增量合计；非零代表期间发生过重启，优先排查崩溃循环。统计窗口与时间选择器一致。',
      footer: [{ label: '累计重启', metric: 'docker_container_status_restart_count', unit: 'counts' }]
    }),
    card('docker_container_cpu_usage_percent', {
      unit: false,
      icon: 'thunder',
      guide: [{
        label: 'CPU 使用率',
        detail: '主机下各容器 CPU 使用率的最大值；持续接近 100% 表示至少有一个容器算力打满，需扩容或限流。'
      }]
    }),
    card('docker_container_mem_usage_percent', {
      unit: false,
      icon: 'database',
      guide: [{
        label: '内存使用率',
        detail: '主机下各容器内存使用率的最大值；逼近 100% 时至少有一个容器可能触发 OOM。脚注为对应口径下的最大内存使用量。'
      }],
      footer: [{ label: '最大使用量', metric: 'docker_container_mem_usage', unit: 'bytes' }]
    })
  ],
  charts: [
    chart({
      title: '容器资源使用趋势',
      subtitle: 'CPU、内存最大使用率',
      guide: [{
        label: '资源使用',
        detail: '主机下容器 CPU/内存使用率的最大值趋势，用于识别资源压力峰值。'
      }],
      series: [
        series('docker_container_cpu_usage_percent', 'CPU 最大使用率'),
        series('docker_container_mem_usage_percent', '内存最大使用率')
      ]
    }),
    chart({
      title: '网络吞吐趋势',
      subtitle: '接收、发送合计',
      guide: [{
        label: '网络吞吐',
        detail: '主机下容器网络收发字节速率合计。速率计算窗口与时间选择器一致（长窗会更平滑）。与右侧错误对照：吞吐正常但错误持续非零，优先查网卡/策略/对端；两者同时抬升，再看是否流量冲击。'
      }],
      series: [
        series('docker_container_net_rx_bytes_rate', '接收速率'),
        series('docker_container_net_tx_bytes_rate', '发送速率')
      ]
    }),
    chart({
      title: '网络错误速率',
      subtitle: '接收、发送错误合计',
      guide: '主机下容器收/发错误速率合计。健康基线通常接近 0：持续非零先查网卡、网络策略与对端连通性；若左侧吞吐同时异常，再区分拥塞与链路故障。计算窗口与时间选择器一致。',
      series: [
        { metric: 'docker_container_net_rx_errors_rate', label: '接收错误', color: '#ff8a1f', unit: 'cps' },
        series('docker_container_net_tx_errors_rate', '发送错误')
      ]
    }),
    chart({
      title: '块设备吞吐趋势',
      subtitle: '读取、写入合计',
      guide: [{
        label: '块设备吞吐',
        detail: '主机下容器块设备读写字节速率合计，用于观察磁盘 IO 压力。计算窗口与时间选择器一致（长窗会更平滑）。'
      }],
      series: [
        series('docker_container_blkio_io_service_bytes_recursive_read_rate', '读取速率'),
        series('docker_container_blkio_io_service_bytes_recursive_write_rate', '写入速率')
      ]
    }),
  ],
  barPanels: [],
  details: []
};
