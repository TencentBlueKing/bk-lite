export const EMPTY_READING = '暂无数据';
export const NOT_ONBOARDED = '尚未接入采集';
export const COLLECTION_OK = '采集成功';

export type DurationUnit = 'ms' | 's' | 'min';

const trimNumber = (value: number, digits: number) => (
  value.toFixed(digits).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
);

export const durationUnitLabel = (unit: DurationUnit) => (
  unit === 'ms' ? '毫秒' : unit === 's' ? '秒' : '分钟'
);

export const pickDurationUnit = (maxAbsMs: number): DurationUnit => {
  if (!(maxAbsMs >= 1000)) return 'ms';
  if (maxAbsMs < 60_000) return 's';
  return 'min';
};

/** 大数本身。单位由问号、图例或列头承担，不拼在数字后面。 */
export const formatDurationValue = (ms: number, unit: DurationUnit) => {
  if (!Number.isFinite(ms)) return EMPTY_READING;
  if (unit === 'ms') {
    const digits = Math.abs(ms) >= 100 || ms === 0 ? 0 : 1;
    return trimNumber(ms, digits);
  }
  const scaled = unit === 's' ? ms / 1000 : ms / 60_000;
  return trimNumber(scaled, Math.abs(scaled) >= 100 ? 0 : 1);
};

export const formatDuration = (ms: number, unit: DurationUnit) => {
  const value = formatDurationValue(ms, unit);
  if (value === EMPTY_READING) return value;
  const suffix = durationUnitLabel(unit);
  return `${value} ${suffix}`;
};

export const formatDecimal = (value: number) => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  const abs = Math.abs(value);
  const digits = abs >= 100 || value === 0 ? 0 : abs >= 10 ? 1 : 2;
  return trimNumber(value, digits);
};

export const formatPerSecond = (value: number, noun: string) => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  return `${formatDecimal(value)} ${noun}/秒`;
};

export const formatCount = (value: number, unit: string) => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  const digits = Math.abs(value) >= 100 || Number.isInteger(value) ? 0 : 1;
  const text = trimNumber(value, digits);
  return unit ? `${text} ${unit}` : text;
};

export const formatPercent = (ratio: number | null) => {
  if (ratio == null || !Number.isFinite(ratio)) return EMPTY_READING;
  return `${(ratio * 100).toFixed(1)}%`;
};

/** 图例、排行、饼图读数去掉单独的「次」「个」。「次/秒」和耗时、流量单位留着。 */
export const stripCountUnit = (reading: string) => (
  reading
    .replace(/(\d(?:\.\d+)?)(?:\s*)(次|个)(?=$|[\s·,，。])/g, '$1')
    .replace(/\s{2,}/g, ' ')
    .trim()
);

/** 与主机 / MySQL / Redis 的 byteps 刻度同一套，不另造「字节/秒」。 */
const BYTE_SCALES = [
  { div: 1, suffix: 'Bytes/s' },
  { div: 1024, suffix: 'KiB/s' },
  { div: 1024 ** 2, suffix: 'MiB/s' },
  { div: 1024 ** 3, suffix: 'GiB/s' }
] as const;

export const byteScale = (peak: number) => {
  let picked: (typeof BYTE_SCALES)[number] = BYTE_SCALES[0];
  BYTE_SCALES.forEach((scale) => {
    if (peak >= scale.div) picked = scale;
  });
  return picked;
};

export const formatBytesPerSecond = (value: number, scale: { div: number; suffix: string }) => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  const scaled = value / scale.div;
  const abs = Math.abs(scaled);
  const digits = abs >= 100 || scaled === 0 ? 0 : abs >= 10 ? 1 : 2;
  return `${trimNumber(scaled, digits)} ${scale.suffix}`;
};

/** 表单元格只留数字。空值是 --，不跟单位。 */
export const formatTableNumber = (value: number | null | undefined, div = 1) => {
  if (value == null || !Number.isFinite(value)) return '--';
  const scaled = value / div;
  const abs = Math.abs(scaled);
  const digits = abs >= 100 || scaled === 0 ? 0 : abs >= 10 ? 1 : 2;
  return trimNumber(scaled, digits);
};

export const columnPeak = (values: readonly (number | null | undefined)[]) => {
  let peak = 0;
  values.forEach((value) => {
    if (value != null && Number.isFinite(value)) peak = Math.max(peak, Math.abs(value));
  });
  return peak;
};

/** 字节列按本列最大值锁定一个量纲，列头带单位，单元格只写数字。 */
export const columnByteScale = (values: readonly (number | null | undefined)[]) => byteScale(columnPeak(values));

export const byteAmountLabel = (suffix: string) => suffix.replace(/\/s$/, '');

/** 窗口累计字节，单位随数值走，不带「每秒」。 */
export const formatBytes = (value: number) => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  const scale = byteScale(Math.abs(value));
  const scaled = value / scale.div;
  const abs = Math.abs(scaled);
  const digits = abs >= 100 || scaled === 0 ? 0 : abs >= 10 ? 1 : 2;
  return `${trimNumber(scaled, digits)} ${scale.suffix.replace(/\/s$/, '')}`;
};

/** 上游耗时只在毫秒和秒之间换算。 */
export const pickUpstreamDurationUnit = (maxAbsMs: number): DurationUnit => (
  maxAbsMs >= 1000 ? 's' : 'ms'
);

export const formatPlain = (value: number, suffix = '') => {
  if (!Number.isFinite(value)) return EMPTY_READING;
  const digits = Math.abs(value) >= 100 || Number.isInteger(value) ? 0 : 1;
  const text = trimNumber(value, digits);
  return suffix ? `${text} ${suffix}` : text;
};

export const nonNegativeBounds = (samples: readonly number[], floor: number) => {
  let peak = 0;
  samples.forEach((value) => {
    if (Number.isFinite(value)) peak = Math.max(peak, Math.abs(value));
  });
  return { min: 0, max: Math.max(peak, floor) * 1.1 };
};
