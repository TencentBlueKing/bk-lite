/**
 * User Tree Utilities
 * Pure functions for tree traversal and filtering in user structure page
 */

import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import type { OriginalGroup } from '@/app/system-manager/types/group';

export interface ExtendedTreeDataNode extends TreeDataNode {
  hasAuth?: boolean;
  isVirtual?: boolean;
  isBuiltin?: boolean;
  roleIds?: number[];
  syncSource?: number | null;
  parentId?: number;
  children?: ExtendedTreeDataNode[];
}

/**
 * Convert API group response to tree data nodes
 */
/**
 * Convert page organization tree nodes for GroupTreeSelect.
 */
export function toGroupTreeSelectNodes(nodes: ExtendedTreeDataNode[]): Array<{
  key: number;
  value: number;
  title: string;
  disabled: boolean;
  children?: ReturnType<typeof toGroupTreeSelectNodes>;
}> {
  return nodes.map((node) => ({
    key: Number(node.key),
    value: Number(node.key),
    title: String(node.title ?? ''),
    disabled: node.hasAuth === false,
    children: node.children?.length ? toGroupTreeSelectNodes(node.children) : undefined,
  }));
}

/**
 * Convert API group response to tree data nodes
 */
export function convertGroupsToTreeData(groups: OriginalGroup[]): ExtendedTreeDataNode[] {
  return groups.map((group) => {
    const currentIsVirtual = group.is_virtual === true;
    return {
      key: group.id,
      title: group.name,
      hasAuth: group.hasAuth,
      isVirtual: currentIsVirtual,
      isBuiltin: group.is_builtin === true,
      roleIds: group.role_ids || [],
      syncSource: group.sync_source ?? null,
      parentId: (group as OriginalGroup & { parentId?: number }).parentId,
      children: group.subGroups ? convertGroupsToTreeData(group.subGroups) : [],
    };
  });
}

/**
 * Check if a node with given key exists in the tree
 */
export function nodeExistsInTree(tree: ExtendedTreeDataNode[], key: React.Key): boolean {
  for (const node of tree) {
    if (String(node.key) === String(key)) return true;
    if (node.children && node.children.length > 0) {
      if (nodeExistsInTree(node.children, key)) return true;
    }
  }
  return false;
}

/**
 * Find a node by key in the tree
 */
export function findNodeByKey(tree: ExtendedTreeDataNode[], key: React.Key): ExtendedTreeDataNode | undefined {
  for (const node of tree) {
    if (String(node.key) === String(key)) return node;
    if (node.children) {
      const found = findNodeByKey(node.children, key);
      if (found) return found;
    }
  }
  return undefined;
}

/** 目标节点的上级路径。根节点或找不到时返回空字符串。 */
export function groupAncestorPath(tree: ExtendedTreeDataNode[], key: React.Key): string {
  const trail = findNameTrail(tree, key);
  if (!trail || trail.length <= 1) {
    return '';
  }
  return trail.slice(0, -1).join(' / ');
}

function findNameTrail(tree: ExtendedTreeDataNode[], key: React.Key, trail: string[] = []): string[] | null {
  for (const node of tree) {
    const next = [...trail, String(node.title ?? '')];
    if (String(node.key) === String(key)) {
      return next;
    }
    if (node.children?.length) {
      const found = findNameTrail(node.children, key, next);
      if (found) {
        return found;
      }
    }
  }
  return null;
}

/**
 * Filter tree data by search query (recursive)
 */
export function filterTreeBySearch(data: ExtendedTreeDataNode[], searchQuery: string): ExtendedTreeDataNode[] {
  if (!searchQuery) return data;

  return data.reduce<ExtendedTreeDataNode[]>((acc, item) => {
    const children = item.children ? filterTreeBySearch(item.children, searchQuery) : [];
    if ((item.title as string).toLowerCase().includes(searchQuery.toLowerCase()) || children.length) {
      acc.push({ ...item, children });
    }
    return acc;
  }, []);
}

/**
 * Check if a node has children
 */
export function hasChildren(node: ExtendedTreeDataNode): boolean {
  return !!(node.children && node.children.length > 0);
}

export function collectExpandableKeys(nodes: ExtendedTreeDataNode[]): React.Key[] {
  const keys: React.Key[] = [];
  for (const node of nodes) {
    if (!hasChildren(node)) {
      continue;
    }
    keys.push(node.key as React.Key);
    keys.push(...collectExpandableKeys(node.children || []));
  }
  return keys;
}
