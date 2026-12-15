/** 采集间隔的产品下限。模板自己写了更大的 min 时仍用模板的。 */
export const COLLECT_INTERVAL_MIN_SECONDS = 10;

export const collectIntervalInputMin = (templateMin: unknown): number => {
  const parsed = Number(templateMin);
  const floor = Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
  return Math.max(floor, COLLECT_INTERVAL_MIN_SECONDS);
};
