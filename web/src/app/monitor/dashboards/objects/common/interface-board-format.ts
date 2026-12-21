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
const SCALE_STEP = 1000;
const OPER_CODES = new Set<number>(OPER_STATUS_OPTIONS.map((item) => item.value));

export const operStatusLabel = (code: number | null) =>
  OPER_STATUS_OPTIONS.find((item) => item.value === code)?.label ?? (code == null ? '--' : String(code));

/** 按一列里的最大绝对值选单位档。空列停在最小单位。步进与原先逐格换算相同。 */
export const scaleIndex = (
  values: ReadonlyArray<number | null | undefined>,
  unitCount: number
) => {
  let max = 0;
  let seen = false;
  values.forEach((value) => {
    if (value == null || !Number.isFinite(value)) return;
    seen = true;
    max = Math.max(max, Math.abs(value));
  });
  if (!seen || unitCount <= 1) return 0;
  let index = 0;
  while (max >= SCALE_STEP && index < unitCount - 1) {
    max /= SCALE_STEP;
    index += 1;
  }
  return index;
};

export const bitColumnScale = (values: ReadonlyArray<number | null | undefined>) =>
  scaleIndex(values, BIT_UNITS.length);

export const byteColumnScale = (values: ReadonlyArray<number | null | undefined>) =>
  scaleIndex(values, RATE_UNITS.length);

export const bitUnit = (index: number) => BIT_UNITS[index] ?? BIT_UNITS[0];

export const byteUnit = (index: number) => RATE_UNITS[index] ?? RATE_UNITS[0];

/** 数字本身，不含单位。空值仍是 --。 */
export const formatScaledNumber = (value: number | null, index: number) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const sign = value < 0 ? '-' : '';
  let size = Math.abs(value);
  for (let step = 0; step < index; step += 1) size /= SCALE_STEP;
  const digits = size >= 100 || index === 0 ? 0 : size >= 10 ? 1 : 2;
  return `${sign}${size.toFixed(digits)}`;
};

export const formatScaled = (value: number | null, units: string[]) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const index = scaleIndex([value], units.length);
  return `${formatScaledNumber(value, index)} ${units[index]}`;
};

export const formatByteRate = (value: number | null) => formatScaled(value, RATE_UNITS);

export const formatBitRate = (value: number | null) => formatScaled(value, BIT_UNITS);

export const formatCountNumber = (value: number | null) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const digits = Math.abs(value) >= 100 ? 0 : 2;
  return value.toFixed(digits);
};

export const formatCountRate = (value: number | null) => {
  const number = formatCountNumber(value);
  return number === '--' ? '--' : `${number} /s`;
};

export const formatPair = (left: number | null, right: number | null) =>
  `${formatCountRate(left)} / ${formatCountRate(right)}`;

export const formatCountPair = (left: number | null, right: number | null) =>
  `${formatCountNumber(left)} / ${formatCountNumber(right)}`;

type ColumnFilterValue = readonly unknown[] | null | undefined;

export const operStatusCodes = (value: ColumnFilterValue) => {
  if (!value?.length) return [];
  const codes: number[] = [];
  value.forEach((item) => {
    if (typeof item !== 'string' && typeof item !== 'number' && typeof item !== 'bigint') return;
    const code = typeof item === 'number' ? item : Number(item);
    if (!Number.isInteger(code) || !OPER_CODES.has(code)) return;
    codes.push(code);
  });
  return codes;
};

export const columnFlagOn = (value: ColumnFilterValue, flag: string) => (
  Array.isArray(value) && value.some((item) => String(item) === flag)
);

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

export const chartUnitForSpec = (key: string) => {
  if (key === 'in_rate' || key === 'out_rate') return 'byteps';
  if (key === 'bandwidth') return 'bitps';
  if (key.endsWith('ucast') || key.endsWith('errors') || key.endsWith('discards')) return 'cps';
  return 'none';
};

export const indexFilter = (indexes: string[]) => {
  const items = indexes.map((value) => ({ field: 'ifIndex', operator: '=', value }));
  if (items.length <= 1) return items;
  return { logic: 'OR' as const, items };
};
