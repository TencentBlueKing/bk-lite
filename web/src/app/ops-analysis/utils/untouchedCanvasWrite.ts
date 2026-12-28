/**
 * 合并后的画布里，方案没点名的组件不能改业务字段。
 * 分组被删时，只允许这些组件丢掉指向该分组的 groupId。
 * 编辑器为已授权操作做的布局避让可以改未点名对象的坐标和尺寸。
 */

const LAYOUT_KEYS = new Set(['x', 'y', 'w', 'h']);

type Node = Record<string, unknown>;

const ident = (item: Node) => {
  const value = item.i ?? item.id;
  return typeof value === 'string' && value ? value : '';
};

const changedKeys = (before: Node, after: Node) => {
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  return [...keys].filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]));
};

export const untouchedNodesChanged = <T extends object>(
  before: readonly T[],
  after: readonly T[],
  mentioned: ReadonlySet<string>,
  removedGroups: ReadonlySet<string> = new Set(),
): boolean => {
  const beforeNodes = before as readonly Node[];
  const afterNodes = after as readonly Node[];
  const beforeById = new Map(beforeNodes.flatMap((item) => {
    const id = ident(item);
    return id ? [[id, item] as const] : [];
  }));
  const afterById = new Map(afterNodes.flatMap((item) => {
    const id = ident(item);
    return id ? [[id, item] as const] : [];
  }));
  for (const [id, item] of beforeById) {
    if (mentioned.has(id)) continue;
    const next = afterById.get(id);
    if (!next) return true;
    const keys = changedKeys(item, next);
    const groupOnly = keys.length === 1 && keys[0] === 'groupId' && removedGroups.has(String(item.groupId ?? ''));
    const layoutOnly = keys.length > 0 && keys.every((key) => LAYOUT_KEYS.has(key));
    if (!groupOnly && !layoutOnly && keys.length > 0) return true;
  }
  return false;
};
