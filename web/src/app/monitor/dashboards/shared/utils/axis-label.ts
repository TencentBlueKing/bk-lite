/** 同一格式的相邻刻度只留第一次。窗口两端强制画出的 min/max 不再并排印两遍。 */
export const dedupeAxisLabels = (format: (value: number) => string) => {
  const claimed = new Map<string, number>();
  return (value: number, index?: number): string => {
    if (index === 0) claimed.clear();
    const text = format(value);
    if (!text) return '';
    const owner = claimed.get(text);
    if (owner != null && Math.abs(owner - value) > 1) return '';
    if (owner == null) claimed.set(text, value);
    return text;
  };
};
