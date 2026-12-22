// 保留原始设备标签。总览按主机求和或取最大值，明细逐设备展示。
const UNIX_REMOTE_PATTERN = 'host_(aix|freebsd|hpux|solaris)_remote';
export const UNIX_REMOTE = `config_type=~"${UNIX_REMOTE_PATTERN}"`;

export const diskUsage = [
  'disk_used_percent{instance_type="os", __$labels__}',
  'host_disk_used_percent_gauge{instance_type="os", __$labels__}',
  'disk_used_percent_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}',
  `disk_used_percent_gauge{instance_type="os", ${UNIX_REMOTE}, __$labels__}`
].join(' or ');

// 远程 Unix 上报的是速率，不能再套 rate。
export function diskByteRate(direction: 'read' | 'write') {
  const field = `diskio_${direction}_bytes`;
  return [
    `rate(${field}{instance_type="os", __$labels__}[__$window__])`,
    `rate(${field}_total_gauge{instance_type="os", config_type!~"${UNIX_REMOTE_PATTERN}", __$labels__}[__$window__])`,
    `rate(${field}_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}[__$window__])`,
    `${field}_gauge{instance_type="os", ${UNIX_REMOTE}, __$labels__}`
  ].join(' or ');
}

export function networkRate(field: string) {
  return [
    `rate(${field}{instance_type="os", __$labels__}[__$window__])`,
    `rate(${field}_gauge{instance_type="os", __$labels__}[__$window__])`,
    `rate(${field}_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}[__$window__])`
  ].join(' or ');
}

export function hostGauge(field: string) {
  return `${field}{instance_type="os", __$labels__} or ${field}_gauge{instance_type="os", __$labels__}`;
}

export function gpuSeries(field: string) {
  return `${field}{instance_type="os", __$labels__}`;
}
