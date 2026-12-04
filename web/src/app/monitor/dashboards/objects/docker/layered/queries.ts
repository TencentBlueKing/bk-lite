/**
 * Docker 专业盘查询。20 分钟只取当前值和源时间，24 小时只探测有没有系列。
 * 清单和排行另有同指标的范围查询，取选中窗口里最后一个非空点。
 * 趋势里的速率用 __$rate_window__。CPU 趋势不带 topk，条数由前端按窗口峰值截取。
 */
export const DOCKER_PRO_QUERY = {
  runningValue: 'last_over_time(docker_n_containers_running{__$labels__}[20m])',
  runningTime: 'tlast_over_time(docker_n_containers_running{__$labels__}[20m])',
  runningCapability: 'tlast_over_time(docker_n_containers_running{__$labels__}[24h])',
  stoppedValue: 'last_over_time(docker_n_containers_stopped{__$labels__}[20m])',
  stoppedTime: 'tlast_over_time(docker_n_containers_stopped{__$labels__}[20m])',
  stoppedCapability: 'tlast_over_time(docker_n_containers_stopped{__$labels__}[24h])',
  totalValue: 'last_over_time(docker_n_containers{__$labels__}[20m])',
  totalTime: 'tlast_over_time(docker_n_containers{__$labels__}[20m])',
  totalCapability: 'tlast_over_time(docker_n_containers{__$labels__}[24h])',
  cpuValue: 'last_over_time(docker_container_cpu_usage_percent{__$labels__}[20m])',
  cpuTime: 'tlast_over_time(docker_container_cpu_usage_percent{__$labels__}[20m])',
  cpuCapability: 'tlast_over_time(docker_container_cpu_usage_percent{__$labels__}[24h])',
  cpuChart: 'max by (container_name) (docker_container_cpu_usage_percent{__$labels__})',
  memPercentValue: 'last_over_time(docker_container_mem_usage_percent{__$labels__}[20m])',
  memPercentTime: 'tlast_over_time(docker_container_mem_usage_percent{__$labels__}[20m])',
  memPercentCapability: 'tlast_over_time(docker_container_mem_usage_percent{__$labels__}[24h])',
  memPercentChart: 'max by (container_name) (docker_container_mem_usage_percent{__$labels__})',
  memBytesValue: 'last_over_time(docker_container_mem_usage{__$labels__}[20m])',
  memBytesTime: 'tlast_over_time(docker_container_mem_usage{__$labels__}[20m])',
  memBytesCapability: 'tlast_over_time(docker_container_mem_usage{__$labels__}[24h])',
  memBytesChart: 'max by (container_name) (docker_container_mem_usage{__$labels__})',
  restartValue: 'last_over_time(docker_container_status_restart_count{__$labels__}[20m])',
  restartTime: 'tlast_over_time(docker_container_status_restart_count{__$labels__}[20m])',
  restartChart: 'max by (container_name) (docker_container_status_restart_count{__$labels__})',
  runningChart: 'max(docker_n_containers_running{__$labels__})',
  stoppedChart: 'max(docker_n_containers_stopped{__$labels__})',
  netRxChart: 'sum(rate(docker_container_net_rx_bytes{__$labels__}[__$rate_window__]))',
  netTxChart: 'sum(rate(docker_container_net_tx_bytes{__$labels__}[__$rate_window__]))',
  netRxValue: 'sum by (container_name) (rate(docker_container_net_rx_bytes{__$labels__}[__$rate_window__]))',
  netTxValue: 'sum by (container_name) (rate(docker_container_net_tx_bytes{__$labels__}[__$rate_window__]))',
  netRxSeries: 'sum by (container_name) (rate(docker_container_net_rx_bytes{__$labels__}[__$rate_window__]))',
  netTxSeries: 'sum by (container_name) (rate(docker_container_net_tx_bytes{__$labels__}[__$rate_window__]))',
  diskReadValue: 'sum by (container_name) (rate(docker_container_blkio_io_service_bytes_recursive_read{__$labels__}[__$rate_window__]))',
  diskWriteValue: 'sum by (container_name) (rate(docker_container_blkio_io_service_bytes_recursive_write{__$labels__}[__$rate_window__]))',
  diskReadSeries: 'sum by (container_name) (rate(docker_container_blkio_io_service_bytes_recursive_read{__$labels__}[__$rate_window__]))',
  diskWriteSeries: 'sum by (container_name) (rate(docker_container_blkio_io_service_bytes_recursive_write{__$labels__}[__$rate_window__]))',
  statusSeries: 'max by (container_name, container_status) (docker_container_status_container_id{__$labels__})'
} as const;

export type DockerProQueryKey = keyof typeof DOCKER_PRO_QUERY;
