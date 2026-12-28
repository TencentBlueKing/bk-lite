export const trimTrailingZeros = (value: string) =>
  value.replace(/\.0+$|(?<=\.\d*[1-9])0+$/g, '');

export const formatCompactNumber = (value: number): string => {
  if (!isFinite(value)) return '--';

  const absValue = Math.abs(value);
  if (absValue >= 1_000_000) {
    return `${trimTrailingZeros((value / 1_000_000).toFixed(absValue >= 10_000_000 ? 1 : 2))}M`;
  }
  if (absValue >= 1_000) {
    return `${trimTrailingZeros((value / 1_000).toFixed(absValue >= 100_000 ? 0 : 1))}k`;
  }
  return Number.isInteger(value)
    ? String(value)
    : trimTrailingZeros(value.toFixed(2));
};

const formatRawKpiValue = (value: number): string => {
  if (Number.isInteger(value)) return String(value);
  return trimTrailingZeros(value.toFixed(1));
};

const formatCompactKpiValue = (value: number, unit: 'k' | 'M'): string => {
  const absValue = Math.abs(value);
  const scaledValue = unit === 'M' ? value / 1_000_000 : value / 1_000;
  const scaledIntegerDigits = Math.trunc(Math.abs(scaledValue)).toString()
    .length;
  const decimals = scaledIntegerDigits >= 5 ? 0 : 1;

  if (absValue % (unit === 'M' ? 1_000_000 : 1_000) === 0) {
    return `${scaledValue.toFixed(0)}${unit}`;
  }

  return `${trimTrailingZeros(scaledValue.toFixed(decimals))}${unit}`;
};

export const formatKpiValue = (value: number): string => {
  if (!isFinite(value)) return '--';
  const absValue = Math.abs(value);
  const integerDigitCount = Math.trunc(absValue).toString().length;

  if (absValue < 1_000 || integerDigitCount <= 5) {
    return formatRawKpiValue(value);
  }
  if (absValue >= 1_000_000) {
    return formatCompactKpiValue(value, 'M');
  }
  if (absValue >= 1_000) {
    return formatCompactKpiValue(value, 'k');
  }
  return formatRawKpiValue(value);
};
