// 按给定顺序浅拷贝白名单。缺少的字段仍须写入 undefined，才能在合并配置时清除旧值。
export function copyFields<T extends object, const K extends keyof T>(
  source: T,
  keys: readonly K[],
): Pick<T, K> {
  return Object.fromEntries(keys.map(key => [key, source[key]])) as Pick<T, K>;
}
