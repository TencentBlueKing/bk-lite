export interface GroupNameSource {
  id?: string | number;
  name?: string;
  parent_id?: string | number | null;
  parentId?: string | number | null;
  is_builtin?: boolean;
}

export interface GroupTreeOption {
  value: string;
  title: string;
  children?: GroupTreeOption[];
}

export function displayGroupName(
  groupId: string | number | null | undefined,
  storedName: string | null | undefined,
  groups: GroupNameSource[],
  builtinLabel?: string,
): string {
  if (groupId != null && groupId !== '') {
    const matched = groups.find((group) => String(group.id) === String(groupId));
    if (matched?.is_builtin && builtinLabel) {
      return builtinLabel;
    }
    if (matched?.name) {
      return matched.name;
    }
  }
  return storedName || '';
}

export function buildGroupTreeOptions(
  groups: GroupNameSource[],
  builtinLabel?: string,
): GroupTreeOption[] {
  const nodes = new Map<string, GroupTreeOption>();
  groups.forEach((group) => {
    if (group.id == null || group.id === '') {
      return;
    }
    const id = String(group.id);
    nodes.set(id, {
      value: id,
      title: group.is_builtin && builtinLabel ? builtinLabel : (group.name || id),
      children: [],
    });
  });
  const roots: GroupTreeOption[] = [];
  groups.forEach((group) => {
    if (group.id == null || group.id === '') {
      return;
    }
    const node = nodes.get(String(group.id));
    if (!node) {
      return;
    }
    const rawParent = group.parent_id ?? group.parentId;
    const parentId = rawParent == null || rawParent === '' ? '' : String(rawParent);
    const parent = parentId ? nodes.get(parentId) : undefined;
    if (parent && parent.value !== node.value) {
      parent.children = parent.children || [];
      parent.children.push(node);
      return;
    }
    roots.push(node);
  });
  const prune = (items: GroupTreeOption[]): GroupTreeOption[] => items.map((item) => ({
    value: item.value,
    title: item.title,
    ...(item.children && item.children.length > 0 ? { children: prune(item.children) } : {}),
  }));
  return prune(roots);
}
