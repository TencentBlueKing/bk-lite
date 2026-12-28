export function toChartNumber(value: unknown): number {
  const number = Number.parseFloat(String(value ?? 0));
  return Number.isNaN(number) ? 0 : number;
}
