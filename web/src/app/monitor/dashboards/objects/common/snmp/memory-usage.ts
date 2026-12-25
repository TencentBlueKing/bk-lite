// 只共享计算式。设备支持的计数器和 PromQL or 的匹配优先级由各自配置指定。
export const memoryUsage = {
  devicePeak:
    'max(device_memory_usage{__$labels__}) by (instance_id)',
  deviceAverage:
    'avg(device_memory_usage{__$labels__}) by (instance_id)',
  usedOverUsedAndFree:
    '(sum(device_memory_used{__$labels__}) by (instance_id) / (sum(device_memory_used{__$labels__}) by (instance_id) + sum(device_memory_free{__$labels__}) by (instance_id)) * 100)',
  usedOverTotal:
    '(sum(device_memory_used{__$labels__}) by (instance_id) / sum(device_memory_total{__$labels__}) by (instance_id) * 100)',
  totalMinusFree:
    '((sum(device_memory_total{__$labels__}) by (instance_id) - sum(device_memory_free{__$labels__}) by (instance_id)) / sum(device_memory_total{__$labels__}) by (instance_id) * 100)',
  snmpPeak:
    'max(snmp_device_memory_usage{__$labels__}) by (instance_id)',
  snmpAverage:
    'avg(snmp_device_memory_usage{__$labels__}) by (instance_id)',
  snmpUsedOverTotal:
    '(sum(snmp_device_memory_used{__$labels__}) by (instance_id) / sum(snmp_device_memory_total{__$labels__}) by (instance_id) * 100)',
  snmpTotalMinusFree:
    '((sum(snmp_device_memory_total{__$labels__}) by (instance_id) - sum(snmp_device_memory_free{__$labels__}) by (instance_id)) / sum(snmp_device_memory_total{__$labels__}) by (instance_id) * 100)'
} as const;
