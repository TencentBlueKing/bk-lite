export const calculateMetrics = (
  data: Record<string, number | null | undefined>[],
  key = 'value1',
) => {
  if (!data || data.length === 0) return {};
  const values = data
    .map((item) => item[key])
    .filter(
      (value): value is number =>
        typeof value === 'number' && !Number.isNaN(value) && value !== null,
    );
  if (values.length === 0) return {};

  const maxValue = Math.max(...values);
  const minValue = Math.min(...values);
  const sumValue = values.reduce((sum, value) => sum + value, 0);
  const avgValue = sumValue / values.length;
  const latestValue = values[values.length - 1];

  return {
    maxValue,
    minValue,
    avgValue,
    sumValue,
    latestValue,
  };
};
