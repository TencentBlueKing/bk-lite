/**
 * 阈值命中判定工具(design.md §2.5, §7.7)。
 *
 * 阈值数据结构为 `[{value: number, color: string}]`,由用户配置任意值 + 任意颜色;
 * 命中等级按阈值数值从小到大计算,不依赖配置数组展示顺序。
 *
 * 单个指标的命中规则:
 * - 当前值 V(有限数字)
 * - 找到位置最深的、value <= V 的阈值,用其 color
 * - 未命中(value < 最小阈值) -> 用最小阈值的 color(基线状态)
 * - V 为 null/undefined/NaN / 阈值列表为空 -> null,不参与聚合
 */

export interface SimpleThreshold {
  value: number;
  color: string;
}

// 有序等级等于命中条数减一。相同阈值取最后一条，低于所有阈值时取最小值的第一条。
function thresholdAtValue(thresholds: ReadonlyArray<SimpleThreshold>, value: number) {
  if (!Array.isArray(thresholds)) return null;
  let lowest = Infinity;
  let deepest = -Infinity;
  let count = 0;
  let selected: SimpleThreshold | undefined;
  for (const threshold of thresholds) {
    const limit = Number(threshold?.value);
    if (!Number.isFinite(limit)) continue;
    if (limit <= value) {
      count++;
      if (limit >= deepest) {
        deepest = limit;
        selected = threshold;
      }
    } else if (count === 0 && limit < lowest) {
      lowest = limit;
      selected = threshold;
    }
  }
  return selected ? { level: Math.max(0, count - 1), color: selected.color } : null;
}

export function pickThresholdLevel(
  thresholds: ReadonlyArray<SimpleThreshold>,
  value: number,
): number {
  return thresholdAtValue(thresholds, value)?.level ?? -1;
}

/** 阈值列表结构校验(用于 Drawer 中提交前过滤)。 */
export function isValidThresholdList(
  thresholds: ReadonlyArray<unknown>,
): thresholds is ReadonlyArray<SimpleThreshold> {
  if (!Array.isArray(thresholds)) return false;
  for (const t of thresholds) {
    if (!t || typeof t !== 'object') return false;
    const value = Number((t as SimpleThreshold).value);
    if (!Number.isFinite(value)) return false;
    const color = (t as SimpleThreshold).color;
    if (typeof color !== 'string' || color.trim() === '') return false;
  }
  return true;
}

/** 取最深命中阈值。命中(level >= 0) -> {level, color};否则 null。 */
export function pickDeepestThresholdHit(
  thresholds: ReadonlyArray<SimpleThreshold>,
  value: number,
): { level: number; color: string } | null {
  const hit = thresholdAtValue(thresholds, value);
  return typeof hit?.color === 'string' ? hit : null;
}
