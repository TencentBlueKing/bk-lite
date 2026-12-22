import type { GuideItem } from '../../shared/types';
import { procstatReading, type ProcstatMetric } from '../common/procstat';
import { UNIX_REMOTE, diskByteRate, diskUsage, gpuSeries, hostGauge, networkRate } from './metric-sources';

/** Host 磁盘挂载点 TopN，单机盘「磁盘与进程」区沿用。 */
export const HOST_DISK_TOP_N = 8;

export interface HostTopQuery {
  key: string;
  title: string;
  unit: string;
  color: string;
  query: string;
  labelKeys: string[];
  guide: GuideItem[];
}

export const HOST_TOP_QUERIES: HostTopQuery[] = [
  {
    key: 'disk',
    title: '磁盘使用率 Top',
    unit: 'percent',
    color: '#F59E0B',
    labelKeys: ['path', 'device'],
    query: `topk(${HOST_DISK_TOP_N}, max by (path, device) (${diskUsage}))`,
    guide: [{ label: '磁盘排行', detail: '按挂载点/设备使用率最高排序，定位最满分区。' }]
  }
];

export interface HostEntityMetricQuery {
  key: string;
  unit: 'percent' | 'byteps' | 'cps' | 'ms' | 'celsius' | 'watts' | 'mebibytes' | 'bytes' | 'counts' | 'none';
  /** 行身份与展示优先使用的标签，不发明 inventory 之外的指标名。 */
  labelKeys: string[];
  query: string;
}

const WIN_LOGICAL_DISK = 'instance=~"[A-Z]:"';

/** Busy percent stays inside 0–100. unless stays outside the cap. /10 is unchanged. */
const clampPercent = (expr: string) => `clamp_max(clamp_min(${expr}, 0), 100)`;

/**
 * 磁盘繁忙度。对齐 Telegraf host/os：Linux 用 rate(diskio_io_time)/10，
 * Windows 空闲时间优先，并用 unless 丢掉 io_time 零值。
 * 队列长度（avgqu-sz / iops_in_progress）采集侧未登记，专业盘不造假序列。
 */
const diskIoUtilEntityQuery = () => {
  const windowsIdle = `win_logicaldisk_idle_percent{instance_type="os", ${WIN_LOGICAL_DISK}, __$labels__}`;
  const windows = `label_replace(clamp_max(clamp_min(100 - ${windowsIdle}, 0), 100), "name", "$1", "instance", "(.*)")`;
  const idleNamed = `label_replace(${windowsIdle}, "name", "$1", "instance", "(.*)")`;
  const telegraf = clampPercent(`(rate(diskio_io_time{instance_type="os", __$labels__}[__$window__]) / 10)`);
  return [
    windows,
    `(${telegraf} unless on(instance_id, name) ${idleNamed})`,
    clampPercent(`(rate(diskio_io_time_ms_gauge{instance_type="os", __$labels__}[__$window__]) / 10)`),
    clampPercent(`diskio_io_util{instance_type="os", __$labels__}`),
    clampPercent(`diskio_io_util_gauge{instance_type="os", __$labels__}`),
    clampPercent(`diskio_io_util_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}`),
    clampPercent(`disk_tm_act_gauge{instance_type="os", ${UNIX_REMOTE}, __$labels__}`)
  ].join(' or ');
};

/** 读/写 IOPS：Telegraf 计数、远程累计和 Windows 计数都折成每秒，不造 0。 */
const diskIopsEntityQuery = (kind: 'reads' | 'writes') => [
  `rate(diskio_${kind}{instance_type="os", __$labels__}[__$window__])`,
  `rate(diskio_${kind}_total_gauge{instance_type="os", __$labels__}[__$window__])`,
  `rate(diskio_${kind}_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}[__$window__])`
].join(' or ');

/** 已是毫秒的直出值优先；没有时再用 Telegraf / 远程累计时间除以次数。 */
const diskLatencyEntityQuery = (kind: 'read' | 'write') => {
  const windows = `label_replace(win_logicaldisk_${kind}_latency_ms{instance_type="os", ${WIN_LOGICAL_DISK}, __$labels__}, "name", "$1", "instance", "(.*)")`;
  const telegraf = `(rate(diskio_${kind}_time{instance_type="os", __$labels__}[__$window__]) / rate(diskio_${kind}s{instance_type="os", __$labels__}[__$window__]))`;
  const remote = `(rate(diskio_${kind}_time_ms_gauge{instance_type="os", __$labels__}[__$window__]) / rate(diskio_${kind}s_total_gauge{instance_type="os", __$labels__}[__$window__]))`;
  return [
    `disk_${kind}_latency{instance_type="os", __$labels__}`,
    `disk_${kind}_latency_gauge{instance_type="os", __$labels__}`,
    `disk_${kind}_latency_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__}`,
    windows,
    `(${telegraf} unless on(instance_id, name) ${windows})`,
    remote
  ].join(' or ');
};

/** 磁盘表：保留 path/device/name，禁止 sum 成一条主机合计。 */
export const HOST_DISK_ENTITY_QUERIES: HostEntityMetricQuery[] = [
  {
    key: 'disk_used_percent',
    unit: 'percent',
    labelKeys: ['path', 'mount', 'device', 'fstype'],
    query: diskUsage
  },
  {
    key: 'disk_total',
    unit: 'bytes',
    labelKeys: ['path', 'mount', 'device', 'fstype'],
    query: `disk_total{instance_type="os", __$labels__} or host_disk_total_bytes{instance_type="os", __$labels__} or disk_total_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__} or disk_total_gauge{instance_type="os", ${UNIX_REMOTE}, __$labels__}`
  },
  {
    key: 'disk_free',
    unit: 'bytes',
    labelKeys: ['path', 'mount', 'device', 'fstype'],
    query: `disk_free{instance_type="os", __$labels__} or host_disk_free_bytes{instance_type="os", __$labels__} or disk_free_gauge_value{instance_type="os", config_type="windows_wmi", __$labels__} or disk_free_gauge{instance_type="os", ${UNIX_REMOTE}, __$labels__}`
  },
  {
    key: 'disk_inodes_used_percent',
    unit: 'percent',
    labelKeys: ['path', 'mount', 'device', 'fstype'],
    query: hostGauge('disk_inodes_used_percent')
  },
  {
    key: 'diskio_io_util',
    unit: 'percent',
    labelKeys: ['name', 'device'],
    query: diskIoUtilEntityQuery()
  },
  {
    key: 'diskio_read_bytes_rate',
    unit: 'byteps',
    labelKeys: ['name', 'device'],
    query: diskByteRate('read')
  },
  {
    key: 'diskio_write_bytes_rate',
    unit: 'byteps',
    labelKeys: ['name', 'device'],
    query: diskByteRate('write')
  },
  {
    key: 'diskio_reads_rate',
    unit: 'cps',
    labelKeys: ['name', 'device'],
    query: diskIopsEntityQuery('reads')
  },
  {
    key: 'diskio_writes_rate',
    unit: 'cps',
    labelKeys: ['name', 'device'],
    query: diskIopsEntityQuery('writes')
  },
  {
    key: 'disk_read_latency',
    unit: 'ms',
    labelKeys: ['name', 'device'],
    query: diskLatencyEntityQuery('read')
  },
  {
    key: 'disk_write_latency',
    unit: 'ms',
    labelKeys: ['name', 'device'],
    query: diskLatencyEntityQuery('write')
  }
];

/** 网卡表：按 interface 保留明细。调用方不得把无 interface 的合计序列画成单网卡。 */
export const HOST_NET_ENTITY_QUERIES: HostEntityMetricQuery[] = [
  networkEntity('net_bytes_recv', 'byteps'),
  networkEntity('net_bytes_sent', 'byteps'),
  networkEntity('net_err_in', 'cps'),
  networkEntity('net_err_out', 'cps'),
  networkEntity('net_drop_in', 'cps'),
  networkEntity('net_drop_out', 'cps'),
  networkEntity('net_packets_recv', 'cps'),
  networkEntity('net_packets_sent', 'cps')
];

function networkEntity(field: string, unit: 'byteps' | 'cps'): HostEntityMetricQuery {
  return { key: `${field}_rate`, unit, labelKeys: ['interface'], query: networkRate(field) };
}

/** GPU：按 index 保留多卡，禁止 max 折成一台。 */
export const HOST_GPU_ENTITY_QUERIES: HostEntityMetricQuery[] = [
  gpuEntity('nvidia_smi_utilization_gpu', 'percent'),
  gpuEntity('nvidia_smi_memory_used', 'mebibytes'),
  gpuEntity('nvidia_smi_memory_total', 'mebibytes'),
  gpuEntity('nvidia_smi_temperature_gpu', 'celsius')
];

function gpuEntity(key: string, unit: HostEntityMetricQuery['unit']): HostEntityMetricQuery {
  return { key, unit, labelKeys: ['index', 'name', 'uuid'], query: gpuSeries(key) };
}

export const HOST_PROCESS_ENTITY_QUERIES: HostEntityMetricQuery[] = [
  processEntity('process_cpu_usage'),
  processEntity('process_mem_usage'),
  processEntity('process_memory_rss'),
  processEntity('process_num_threads'),
  processEntity('process_num_fds'),
  processEntity('process_alive')
];

function processEntity(key: ProcstatMetric): HostEntityMetricQuery {
  const { unit, query } = procstatReading(key, 'pattern');
  return { key, unit, labelKeys: ['process_name', 'pattern'], query };
}

const pickEntityQueries = (
  queries: readonly HostEntityMetricQuery[],
  keys: readonly string[]
): HostEntityMetricQuery[] => {
  const wanted = new Set(keys);
  return queries.filter((query) => wanted.has(query.key));
};

/** 概览快捷卡 + 磁盘总使用率趋势。IO / inode / 延迟进磁盘页再拉。 */
export const HOST_DISK_OVERVIEW_ENTITY_KEYS = [
  'disk_used_percent',
  'disk_total',
  'disk_free'
] as const;

/** 概览最忙网卡与吞吐捷径。错误、丢包、包量进网络页再拉。 */
export const HOST_NET_OVERVIEW_ENTITY_KEYS = [
  'net_bytes_recv_rate',
  'net_bytes_sent_rate'
] as const;

/**
 * 概览 CPU 最高进程捷径，加上进程页签危度要用的内存。
 * RSS、线程、句柄、存活进进程页再拉。
 */
export const HOST_PROCESS_OVERVIEW_ENTITY_KEYS = [
  'process_cpu_usage',
  'process_mem_usage'
] as const;

export const HOST_DISK_OVERVIEW_ENTITY_QUERIES = pickEntityQueries(
  HOST_DISK_ENTITY_QUERIES,
  HOST_DISK_OVERVIEW_ENTITY_KEYS
);

export const HOST_NET_OVERVIEW_ENTITY_QUERIES = pickEntityQueries(
  HOST_NET_ENTITY_QUERIES,
  HOST_NET_OVERVIEW_ENTITY_KEYS
);

export const HOST_PROCESS_OVERVIEW_ENTITY_QUERIES = pickEntityQueries(
  HOST_PROCESS_ENTITY_QUERIES,
  HOST_PROCESS_OVERVIEW_ENTITY_KEYS
);
