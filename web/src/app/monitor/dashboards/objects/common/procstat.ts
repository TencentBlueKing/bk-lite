const counters = {
  process_cpu_usage: { field: 'cpu_usage', unit: 'percent' },
  process_mem_usage: { field: 'memory_usage', unit: 'percent' },
  process_memory_rss: { field: 'memory_rss', unit: 'bytes' },
  process_num_threads: { field: 'num_threads', unit: 'counts' },
  process_num_fds: { field: 'num_fds', unit: 'counts' }
} as const;

export type ProcstatMetric = keyof typeof counters | 'process_alive';

// 主机表格区分同名进程的匹配规则，独立进程仪表盘只按进程名聚合。
export function procstatReading(name: ProcstatMetric, group: 'process' | 'pattern') {
  const labels = group === 'pattern' ? 'instance_id, process_name, pattern' : 'instance_id, process_name';
  if (name === 'process_alive') {
    const success = 'instance_type="process", result="success", __$labels__';
    return {
      unit: 'none' as const,
      query: `clamp_max(sum((procstat_lookup_pid_count{${success}} or procstat_lookup_pid_count_value{${success}})) by (${labels}), 1)`
    };
  }

  const { field, unit } = counters[name];
  const series = `procstat_${field}`;
  const query = [
    `(max(${series}_value{instance_type="process", config_type="process", __$labels__}) by (${labels}))`,
    `(max(${series}_value{instance_type="process", config_type="windows_wmi", __$labels__}) by (${labels}))`,
    `(sum(${series}{instance_type="process", __$labels__}) by (${labels}))`
  ].join(' or ');
  return { unit, query };
}
