import { moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';
import type { AppDisplaySource } from '@/utils/appDisplayName';
import React from 'react';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { resolveAppDisplayName } from '@/utils/appDisplayName';

export const TRANSFER_TREE_HEIGHT = 250;

export interface FlattenedRole {
  key: React.Key;
  title: string;
}

const hasKey = (keys: React.Key[], targetKey: React.Key): boolean => {
  const normalizedTargetKey = String(targetKey);
  return keys.some((key) => String(key) === normalizedTargetKey);
};

export function flattenRoleData(nodes: TreeDataNode[]): FlattenedRole[] {
  return nodes?.reduce<FlattenedRole[]>((acc, node) => {
    if (node.selectable) {
      acc.push({ key: node.key, title: extractTextFromTitle(node.title) });
    }
    if (node.children) {
      acc = acc.concat(flattenRoleData(node.children));
    }
    return acc;
  }, []);
}

export function filterTreeData(nodes: TreeDataNode[], selectedKeys: React.Key[]): TreeDataNode[] {
  return nodes.reduce<TreeDataNode[]>((acc, node) => {
    const newNode = { ...node };
    if (node.children) {
      const filtered = filterTreeData(node.children, selectedKeys);
      if (filtered.length > 0) {
        newNode.children = filtered;
        acc.push(newNode);
      } else if (hasKey(selectedKeys, node.key)) {
        acc.push(newNode);
      }
    } else if (hasKey(selectedKeys, node.key)) {
      acc.push(newNode);
    }
    return acc;
  }, []);
}

export function getSubtreeKeys(node: TreeDataNode): React.Key[] {
  const keys: React.Key[] = [node.key];
  if (node.children && node.children.length > 0) {
    node.children.forEach(child => {
      keys.push(...getSubtreeKeys(child));
    });
  }
  return keys;
}

export function getDeletableSubtreeKeys(node: TreeDataNode, organizationRoleIds: React.Key[]): React.Key[] {
  const keys: React.Key[] = [];

  if (!hasKey(organizationRoleIds, node.key)) {
    keys.push(node.key);
  }

  if (node.children && node.children.length > 0) {
    node.children.forEach(child => {
      keys.push(...getDeletableSubtreeKeys(child, organizationRoleIds));
    });
  }

  return keys;
}

export function cleanSelectedKeys(
  selected: React.Key[],
  nodes: TreeDataNode[]
): React.Key[] {
  let result = [...selected];
  nodes.forEach(node => {
    if (!node.selectable && node.children) {
      const childSelectable = flattenRoleData(node.children).map(item => item.key);
      if (hasKey(result, node.key)) {
        if (!childSelectable.every(childKey => hasKey(result, childKey))) {
          result = result.filter(key => String(key) !== String(node.key));
        }
      }
      result = cleanSelectedKeys(result, node.children);
    }
  });
  return result;
}

export function isFullySelected(node: TreeDataNode, selectedKeys: React.Key[]): boolean {
  if (!hasKey(selectedKeys, node.key)) {
    return false;
  }

  if (node.children && node.children.length > 0) {
    return node.children.every(child => isFullySelected(child, selectedKeys));
  }
  return true;
}

export function getAllKeys(nodes: TreeDataNode[]): React.Key[] {
  return nodes.reduce<React.Key[]>((acc, node) => {
    acc.push(node.key);
    if (node.children) {
      acc.push(...getAllKeys(node.children));
    }
    return acc;
  }, []);
}

/**
 * Keys that must be expanded so `targetKeys` are visible, without opening
 * the selected nodes themselves. A long sibling list (e.g. Guest children)
 * stays collapsed until the user expands it.
 */
export function getAncestorKeys(nodes: TreeDataNode[], targetKeys: React.Key[]): React.Key[] {
  if (targetKeys.length === 0) {
    return [];
  }

  const targets = new Set(targetKeys.map(String));
  const ancestors: React.Key[] = [];

  const visit = (node: TreeDataNode): boolean => {
    const childMatched = Boolean(node.children?.some((child) => visit(child)));
    if (childMatched) {
      ancestors.push(node.key);
      return true;
    }
    return targets.has(String(node.key));
  };

  nodes.forEach((node) => {
    visit(node);
  });

  return ancestors;
}

export function resolveLeftExpandedKeys(input: {
  searchValue: string;
  mode: 'group' | 'role';
  treeData: TreeDataNode[];
  selectedKeys: React.Key[];
  prevExpandedKeys: React.Key[];
  keysBeforeSearch: React.Key[] | null;
  userHasExpanded: boolean;
  defaultExpandAll?: boolean;
  t?: RoleTreeTranslate;
}): { expandedKeys: React.Key[]; keysBeforeSearch: React.Key[] | null } {
  if (input.searchValue) {
    return {
      expandedKeys: getSearchExpandedKeys(input.treeData, input.searchValue, input.t),
      keysBeforeSearch: input.keysBeforeSearch ?? input.prevExpandedKeys,
    };
  }

  if (input.keysBeforeSearch !== null) {
    return {
      expandedKeys: input.keysBeforeSearch,
      keysBeforeSearch: null,
    };
  }

  if (input.userHasExpanded) {
    return {
      expandedKeys: input.prevExpandedKeys,
      keysBeforeSearch: null,
    };
  }

  return {
    expandedKeys: input.mode === 'group' && !input.defaultExpandAll
      ? getAncestorKeys(input.treeData, input.selectedKeys)
      : getAllKeys(input.treeData),
    keysBeforeSearch: null,
  };
}

export function isNodeDisabled(node: TreeDataNode): boolean {
  return node.disabled === true;
}

type SearchableTreeNode = TreeDataNode & { display_name?: string; app?: AppDisplaySource };

type RoleTreeTranslate = (id: string, defaultMessage?: string, values?: { app: string }) => string;

/** 内置应用标题走界面语言词条；模块角色使用父应用显示名模板；其余角色名保持原标题。 */
export function resolveRoleTreeLabel(
  node: SearchableTreeNode,
  t: RoleTreeTranslate,
): React.ReactNode {
  const rawTitle = typeof node.title === 'function' ? node.title(node) : node.title;
  if (typeof rawTitle === 'string' && (rawTitle === 'module_admin' || rawTitle === 'module_auditor')) {
    const appName = node.app ? resolveAppDisplayName(node.app, t) : undefined;
    return moduleRoleLabel(rawTitle, t, appName);
  }
  if (typeof node.display_name === 'string' && typeof rawTitle === 'string') {
    return resolveAppDisplayName(
      { name: rawTitle, display_name: node.display_name, is_build_in: true },
      t,
    );
  }
  return node.display_name || rawTitle;
}

function searchText(value: React.ReactNode | ((data: TreeDataNode) => React.ReactNode)): string {
  return typeof value === 'function' ? '' : extractTextFromTitle(value).toLowerCase();
}

/** 只比较屏幕标题和节点原文。原文里的应用 ID、角色名仍可命中。 */
function nodeMatchesSearch(node: TreeDataNode, searchValue: string, t?: RoleTreeTranslate): boolean {
  const needle = searchValue.toLowerCase();
  if (searchText(node.title).includes(needle)) {
    return true;
  }
  return t ? searchText(resolveRoleTreeLabel(node, t)).includes(needle) : false;
}

/** 只收集可选中的角色叶子。应用节点不可选，它的 key 不能进入角色列表。 */
export function getSelectableLeafKeys(node: TreeDataNode): React.Key[] {
  if (node.children && node.children.length > 0) {
    return node.children.flatMap((child) => getSelectableLeafKeys(child));
  }
  return node.selectable ? [node.key] : [];
}

export function extractTextFromTitle(title: React.ReactNode | ((data: TreeDataNode) => React.ReactNode)): string {
  if (typeof title === 'function') {
    return '';
  }
  if (typeof title === 'string') {
    return title;
  }
  if (typeof title === 'number') {
    return String(title);
  }
  if (React.isValidElement(title)) {
    const props = title.props as Record<string, unknown>;
    if (props && props.children) {
      if (typeof props.children === 'string') {
        return props.children;
      }
      if (typeof props.children === 'number') {
        return String(props.children);
      }
      if (Array.isArray(props.children)) {
        return (props.children as unknown[])
          .map((child) => {
            if (typeof child === 'string' || typeof child === 'number') {
              return String(child);
            }
            if (React.isValidElement(child)) {
              return extractTextFromTitle(child);
            }
            return '';
          })
          .filter(Boolean)
          .join('');
      }
    }
  }
  return '';
}

export function filterTreeNode(
  node: TreeDataNode,
  searchValue: string,
  t?: RoleTreeTranslate,
): TreeDataNode | null {
  if (nodeMatchesSearch(node, searchValue, t)) {
    return { ...node };
  }

  if (node.children && node.children.length > 0) {
    const filteredChildren = node.children
      .map(child => filterTreeNode(child, searchValue, t))
      .filter(Boolean) as TreeDataNode[];

    if (filteredChildren.length > 0) {
      return { ...node, children: filteredChildren };
    }
  }

  return null;
}

export function getSearchExpandedKeys(
  nodes: TreeDataNode[],
  searchValue: string,
  t?: RoleTreeTranslate,
): React.Key[] {
  const keys: React.Key[] = [];

  const traverse = (node: TreeDataNode) => {
    if (node.children && node.children.length > 0) {
      const hasMatchInChildren = node.children.some(child => nodeMatchesSearch(child, searchValue, t));

      if (hasMatchInChildren || nodeMatchesSearch(node, searchValue, t)) {
        keys.push(node.key);
      }

      node.children.forEach(traverse);
    }
  };

  nodes.forEach(traverse);
  return keys;
}

export function processLeftTreeData(nodes: TreeDataNode[]): TreeDataNode[] {
  return nodes.map(node => ({
    ...node,
    children: node.children ? processLeftTreeData(node.children) : undefined
  }));
}

export function getAllLeafNodes(nodes: TreeDataNode[]): FlattenedRole[] {
  return nodes.reduce<FlattenedRole[]>((acc, node) => {
    if (!node.children || node.children.length === 0) {
      acc.push({ key: node.key, title: extractTextFromTitle(node.title) });
    } else {
      acc = acc.concat(getAllLeafNodes(node.children));
    }
    return acc;
  }, []);
}
