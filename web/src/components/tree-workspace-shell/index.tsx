import React from 'react';
import ResizableSidebar from '@/components/resizable-sidebar';
import TreeSelectorPanel, {
  type TreeSelectorPanelProps,
} from '@/components/tree-selector-panel';

export interface TreeWorkspaceShellProps<TSortData = unknown> {
  treePanelProps: TreeSelectorPanelProps<TSortData>;
  children: React.ReactNode;
  sidebarHeader?: React.ReactNode;
  sidebarMode?: 'fixed' | 'resizable';
  collapseStorageKey?: string;
  sidebarClassName?: string;
  sidebarContentClassName?: string;
  treeContainerClassName?: string;
  contentClassName?: string;
  containerClassName?: string;
}

function TreeWorkspaceShell<TSortData = unknown>({
  treePanelProps,
  children,
  sidebarHeader,
  sidebarMode = 'fixed',
  collapseStorageKey,
  sidebarClassName = '',
  sidebarContentClassName = 'flex h-full min-h-0 w-full flex-col overflow-hidden border-r border-[var(--color-border)] bg-[var(--color-bg)] pt-4 pb-3 pl-3',
  treeContainerClassName = 'min-h-0 flex-1',
  contentClassName = 'flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg)] p-4',
  containerClassName = 'flex h-full min-h-0 w-full min-w-0 overflow-hidden rounded-lg bg-[var(--color-bg)]',
}: TreeWorkspaceShellProps<TSortData>) {
  const sidebarContent = (
    <div className={sidebarContentClassName}>
      {sidebarHeader}
      <div className={treeContainerClassName}>
        <TreeSelectorPanel {...treePanelProps} />
      </div>
    </div>
  );
  const resolvedSidebarClassName = sidebarMode === 'fixed'
    ? ['shrink-0', sidebarClassName].filter(Boolean).join(' ')
    : sidebarClassName;

  return (
    <div className={containerClassName}>
      {sidebarMode === 'resizable' ? (
        <ResizableSidebar collapseStorageKey={collapseStorageKey}>
          {sidebarContent}
        </ResizableSidebar>
      ) : (
        <div className={resolvedSidebarClassName}>{sidebarContent}</div>
      )}
      <div className={contentClassName}>{children}</div>
    </div>
  );
}

export default TreeWorkspaceShell;
