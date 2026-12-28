interface MonitorObject {
  id: number;
  parent?: number | null;
  is_visible?: boolean;
}

/** 父对象隐藏时连同后代一起过滤。顺序不定，重复 id 或父子循环也只处理一次。 */
export function filterVisibleMonitorObjects<T extends MonitorObject>(objects: T[]): T[] {
  const hidden = new Set(objects.filter((item) => item.is_visible === false).map((item) => item.id));
  if (!hidden.size) return objects.slice();

  const children = new Map<number, number[]>();
  for (const { id, parent } of objects) {
    if (parent == null) continue;
    const ids = children.get(parent);
    if (ids) ids.push(id);
    else children.set(parent, [id]);
  }
  // Set 按插入顺序遍历，新增的后代会继续展开。
  for (const parent of hidden) {
    for (const child of children.get(parent) ?? []) hidden.add(child);
  }
  return objects.filter((item) => !hidden.has(item.id));
}
