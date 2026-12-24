import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { extractTextFromTitle } from '@/app/system-manager/utils/roleTreeUtils';

type SearchableTreeNode = TreeDataNode & { display_name?: string };

function nodeMatchesSearch(node: TreeDataNode, searchValue: string): boolean {
  const needle = searchValue.toLowerCase();
  const displayName = (node as SearchableTreeNode).display_name;
  if (typeof displayName === 'string' && displayName.toLowerCase().includes(needle)) {
    return true;
  }
  return extractTextFromTitle(node.title).toLowerCase().includes(needle);
}

export function filterTreeNode(
  node: TreeDataNode,
  searchValue: string
): TreeDataNode | null {
  if (nodeMatchesSearch(node, searchValue)) {
    return { ...node };
  }

  if (node.children && node.children.length > 0) {
    const filteredChildren = node.children
      .map((child) => filterTreeNode(child, searchValue))
      .filter(Boolean) as TreeDataNode[];

    if (filteredChildren.length > 0) {
      return { ...node, children: filteredChildren };
    }
  }

  return null;
}

export function getSearchExpandedKeys(
  nodes: TreeDataNode[],
  searchValue: string
): React.Key[] {
  const keys: React.Key[] = [];

  const traverse = (node: TreeDataNode) => {
    if (node.children && node.children.length > 0) {
      const hasMatchInChildren = node.children.some((child) => nodeMatchesSearch(child, searchValue));

      if (hasMatchInChildren || nodeMatchesSearch(node, searchValue)) {
        keys.push(node.key);
      }

      node.children.forEach(traverse);
    }
  };

  nodes.forEach(traverse);
  return keys;
}
