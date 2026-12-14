export interface InterfaceBoardRow {
  if_index: string;
  if_descr: string;
  bandwidth_bps: number | null;
  oper_status: number | null;
  in_rate: number | null;
  out_rate: number | null;
  in_errors: number | null;
  out_errors: number | null;
  in_discards: number | null;
  out_discards: number | null;
  active_alert_count: number;
}

export const OPER_STATUS_OPTIONS = [
  { value: 1, label: 'Up' },
  { value: 2, label: 'Down' },
  { value: 3, label: 'Testing' },
  { value: 4, label: 'Unknown' },
  { value: 5, label: 'Dormant' },
  { value: 6, label: 'NotPresent' },
  { value: 7, label: 'LowerLayerDown' }
] as const;

const RATE_UNITS = ['B/s', 'KB/s', 'MB/s', 'GB/s', 'TB/s'];
const BIT_UNITS = ['bps', 'Kbps', 'Mbps', 'Gbps', 'Tbps'];

export const operStatusLabel = (code: number | null) =>
  OPER_STATUS_OPTIONS.find((item) => item.value === code)?.label ?? (code == null ? '--' : String(code));

export const formatScaled = (value: number | null, units: string[]) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const sign = value < 0 ? '-' : '';
  let size = Math.abs(value);
  let index = 0;
  while (size >= 1000 && index < units.length - 1) {
    size /= 1000;
    index += 1;
  }
  const digits = size >= 100 || index === 0 ? 0 : size >= 10 ? 1 : 2;
  return `${sign}${size.toFixed(digits)} ${units[index]}`;
};

export const formatByteRate = (value: number | null) => formatScaled(value, RATE_UNITS);

export const formatBitRate = (value: number | null) => formatScaled(value, BIT_UNITS);

export const formatCountRate = (value: number | null) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const digits = Math.abs(value) >= 100 ? 0 : 2;
  return `${value.toFixed(digits)} /s`;
};

export const formatPair = (left: number | null, right: number | null) =>
  `${formatCountRate(left)} / ${formatCountRate(right)}`;

export interface TrendMetricSpec {
  key: string;
  title: string;
  names: string[];
}

export const INTERFACE_TREND_METRICS: TrendMetricSpec[] = [
  { key: 'in_rate', title: '入流量', names: ['interface_ifHCInOctets', 'interface_ifInOctets'] },
  { key: 'out_rate', title: '出流量', names: ['interface_ifHCOutOctets', 'interface_ifOutOctets'] },
  { key: 'bandwidth', title: '带宽', names: ['interface_ifSpeed'] },
  { key: 'in_ucast', title: '入单播包', names: ['interface_ifInUcastPkts'] },
  { key: 'out_ucast', title: '出单播包', names: ['interface_ifOutUcastPkts'] },
  { key: 'admin', title: '管理状态', names: ['interface_ifAdminStatus'] },
  { key: 'oper', title: '操作状态', names: ['interface_ifOperStatus'] },
  { key: 'in_errors', title: '入错包', names: ['interface_ifInErrors'] },
  { key: 'out_errors', title: '出错包', names: ['interface_ifOutErrors'] },
  { key: 'in_discards', title: '入丢包', names: ['interface_ifInDiscards'] },
  { key: 'out_discards', title: '出丢包', names: ['interface_ifOutDiscards'] }
];

export const indexFilter = (indexes: string[]) => {
  const items = indexes.map((value) => ({ field: 'ifIndex', operator: '=', value }));
  if (items.length <= 1) return items;
  return { logic: 'OR' as const, items };
};
