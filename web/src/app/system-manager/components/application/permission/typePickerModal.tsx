'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Button, Checkbox, Modal, Tooltip } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import { CaretDownOutlined, CaretRightOutlined, CloseOutlined } from '@ant-design/icons';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useTranslation } from '@/utils/i18n';
import {
  filterPermissionCatalog,
  listCatalogLeaves,
  type PermissionCatalogNode,
  type PermissionLeaf,
} from '@/app/system-manager/utils/permissionTreeUtils';
import { grantObjectKind } from '@/app/system-manager/utils/ruleRange';

function leafKey(leaf: PermissionLeaf): string {
  return `${leaf.module}:${leaf.subModule || ''}`;
}

function collectLeaves(node: PermissionCatalogNode): PermissionLeaf[] {
  if (node.leaf) {
    return [node.leaf];
  }
  return node.children.flatMap(collectLeaves);
}

function categoryNodes(category: PermissionCatalogNode): PermissionCatalogNode[] {
  return category.leaf ? [category] : category.children;
}

function catalogUsesTabs(catalog: PermissionCatalogNode[]): boolean {
  return catalog.some((node) => node.children.length > 0);
}

function groupKeys(nodes: PermissionCatalogNode[]): string[] {
  const keys: string[] = [];
  const walk = (node: PermissionCatalogNode) => {
    if (!node.leaf && node.children.length > 0) {
      keys.push(node.key);
      node.children.forEach(walk);
    }
  };
  nodes.forEach(walk);
  return keys;
}

function firstExpandableGroup(
  nodes: PermissionCatalogNode[],
  addedKeys: Set<string>,
): string | undefined {
  for (const node of nodes) {
    if (!node.leaf && collectLeaves(node).some((leaf) => !addedKeys.has(leafKey(leaf)))) {
      return node.key;
    }
  }
  for (const node of nodes) {
    if (!node.leaf && collectLeaves(node).length > 0) {
      return node.key;
    }
  }
  return undefined;
}

function defaultCollapsed(nodes: PermissionCatalogNode[], addedKeys: Set<string>): Set<string> {
  const keys = groupKeys(nodes);
  const first = firstExpandableGroup(nodes, addedKeys);
  return new Set(keys.filter((key) => key !== first));
}

function pruneHiddenAdded(
  nodes: PermissionCatalogNode[],
  addedKeys: Set<string>,
  hideAdded: boolean,
): PermissionCatalogNode[] {
  if (!hideAdded) {
    return nodes;
  }
  const walk = (node: PermissionCatalogNode): PermissionCatalogNode | null => {
    if (node.leaf) {
      return addedKeys.has(leafKey(node.leaf)) ? null : node;
    }
    const children = node.children
      .map((child) => walk(child))
      .filter((child): child is PermissionCatalogNode => Boolean(child));
    return children.length > 0 ? { ...node, children } : null;
  };
  return nodes
    .map((node) => walk(node))
    .filter((node): node is PermissionCatalogNode => Boolean(node));
}

function searchPlaceholder(
  module: string | undefined,
  t: (key: string, fallback?: string) => string,
): string {
  const kind = grantObjectKind(module);
  if (kind === 'instance') {
    return t('system.permission.searchInstanceModels', '搜索模型名称或分组');
  }
  if (kind === 'model') {
    return t('system.permission.searchModelGroups', '搜索模型分组');
  }
  if (kind === 'task') {
    return t('system.permission.searchCollectTypes', '搜索采集类型');
  }
  return t('system.permission.searchInstanceType', '搜索资源类型');
}

interface TypePickerModalProps {
  open: boolean;
  catalog: PermissionCatalogNode[];
  addedKeys: Set<string>;
  labels: Record<string, { objectType: string; resourceName: string; full: string }>;
  onCancel: () => void;
  onConfirm: (leaves: PermissionLeaf[]) => void;
}

const TypePickerModal: React.FC<TypePickerModalProps> = ({
  open,
  catalog,
  addedKeys,
  labels,
  onCancel,
  onConfirm,
}) => {
  const { t } = useTranslation();
  const categories = useMemo(
    () => catalog.filter((node) => listCatalogLeaves([node]).length > 0),
    [catalog],
  );
  const showTabs = catalogUsesTabs(categories);
  const [activeKey, setActiveKey] = useState('');
  const [query, setQuery] = useState('');
  const [hideAdded, setHideAdded] = useState(false);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [collapsedBeforeSearch, setCollapsedBeforeSearch] = useState<Set<string> | null>(null);
  const [draft, setDraft] = useState<Set<string>>(() => new Set());
  const searching = query.trim().length > 0;
  const activeCategory = categories.find((node) => node.key === activeKey) || categories[0];
  const visibleRoots = useMemo(() => {
    if (!activeCategory) {
      return [];
    }
    const roots = showTabs ? categoryNodes(activeCategory) : categories.flatMap((node) => (
      node.leaf ? [node] : categoryNodes(node)
    ));
    return pruneHiddenAdded(filterPermissionCatalog(roots, query), addedKeys, hideAdded);
  }, [activeCategory, addedKeys, categories, hideAdded, query, showTabs]);
  const hasGroups = groupKeys(visibleRoots).length > 0;
  const selectableVisible = useMemo(
    () => listCatalogLeaves(visibleRoots).filter((leaf) => !addedKeys.has(leafKey(leaf))),
    [addedKeys, visibleRoots],
  );
  const selectedLeaves = useMemo(
    () => listCatalogLeaves(catalog).filter((leaf) => draft.has(leafKey(leaf))),
    [catalog, draft],
  );

  const resetCategoryView = (category: PermissionCatalogNode | undefined, nextShowTabs: boolean) => {
    const roots = !category
      ? []
      : nextShowTabs
        ? categoryNodes(category)
        : categories.flatMap((node) => (node.leaf ? [node] : categoryNodes(node)));
    setCollapsed(defaultCollapsed(roots, addedKeys));
    setCollapsedBeforeSearch(null);
    setQuery('');
  };

  useEffect(() => {
    if (!open) {
      return;
    }
    const nextCategories = catalog.filter((node) => listCatalogLeaves([node]).length > 0);
    const nextShowTabs = catalogUsesTabs(nextCategories);
    const first = nextCategories[0];
    setActiveKey(first?.key || '');
    setHideAdded(false);
    setDraft(new Set());
    resetCategoryView(first, nextShowTabs);
  }, [open, catalog]);

  const toggleLeaf = (leaf: PermissionLeaf, checked: boolean) => {
    const key = leafKey(leaf);
    if (addedKeys.has(key)) {
      return;
    }
    setDraft((current) => {
      const next = new Set(current);
      if (checked) {
        next.add(key);
      } else {
        next.delete(key);
      }
      return next;
    });
  };

  const toggleLeaves = (leaves: PermissionLeaf[], checked: boolean) => {
    setDraft((current) => {
      const next = new Set(current);
      leaves.forEach((leaf) => {
        if (addedKeys.has(leafKey(leaf))) {
          return;
        }
        if (checked) {
          next.add(leafKey(leaf));
        } else {
          next.delete(leafKey(leaf));
        }
      });
      return next;
    });
  };

  const groupState = (node: PermissionCatalogNode) => {
    const leaves = collectLeaves(node);
    const selectable = leaves.filter((leaf) => !addedKeys.has(leafKey(leaf)));
    if (selectable.length === 0) {
      return { checked: leaves.length > 0, indeterminate: false, disabled: true };
    }
    const selected = selectable.filter((leaf) => draft.has(leafKey(leaf))).length;
    return {
      checked: selected === selectable.length,
      indeterminate: selected > 0 && selected < selectable.length,
      disabled: false,
    };
  };

  const categoryDraftCount = (category: PermissionCatalogNode) => (
    listCatalogLeaves([category]).filter((leaf) => draft.has(leafKey(leaf))).length
  );

  const allVisibleSelected = selectableVisible.length > 0
    && selectableVisible.every((leaf) => draft.has(leafKey(leaf)));
  const someVisibleSelected = selectableVisible.some((leaf) => draft.has(leafKey(leaf)));

  const changeQuery = (nextQuery: string) => {
    const nextSearching = nextQuery.trim().length > 0;
    if (nextSearching && !searching) {
      setCollapsedBeforeSearch(new Set(collapsed));
    }
    if (!nextSearching && searching) {
      setCollapsed(collapsedBeforeSearch ? new Set(collapsedBeforeSearch) : new Set());
      setCollapsedBeforeSearch(null);
    }
    setQuery(nextQuery);
  };

  const renderNode = (node: PermissionCatalogNode, depth: number): React.ReactNode => {
    if (node.leaf) {
      const key = leafKey(node.leaf);
      const added = addedKeys.has(key);
      const parts = labels[key] || { objectType: '', resourceName: node.title, full: node.title };
      return (
        <div
          key={node.key}
          className={`flex min-h-8 min-w-0 items-center ${added ? 'text-[var(--color-text-3)]' : 'text-[var(--color-text-1)]'}`}
          style={{ paddingLeft: depth * 20 }}
        >
          <Checkbox
            checked={added || draft.has(key)}
            disabled={added}
            aria-label={parts.full || parts.resourceName}
            onChange={(event) => toggleLeaf(node.leaf as PermissionLeaf, event.target.checked)}
          >
            <span className={`inline-flex max-w-full items-center gap-2 align-middle ${added ? 'text-[var(--color-text-3)]' : ''}`}>
              <EllipsisWithTooltip
                text={parts.resourceName}
                tooltip={parts.full}
                className="min-w-0 truncate"
                getPopupContainer={() => document.body}
              />
              {added ? (
                <span className="shrink-0 text-xs text-[var(--color-text-3)]">
                  {t('system.permission.alreadyAdded', '已添加')}
                </span>
              ) : null}
            </span>
          </Checkbox>
        </div>
      );
    }
    const openNode = searching || !collapsed.has(node.key);
    const state = groupState(node);
    const count = collectLeaves(node).length;
    const groupLabel = t('system.permission.categorySelectedCount', '{name}（{count}）', {
      name: node.title,
      count: String(count),
    });
    return (
      <div key={node.key} className="flex flex-col">
        <div className="flex min-h-8 items-center gap-1" style={{ paddingLeft: depth * 20 }}>
          <button
            type="button"
            aria-expanded={openNode}
            aria-label={node.title}
            className="flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[var(--color-text-3)]"
            onClick={() => {
              setCollapsed((current) => {
                const next = new Set(current);
                if (next.has(node.key)) {
                  next.delete(node.key);
                } else {
                  next.add(node.key);
                }
                return next;
              });
            }}
          >
            {openNode ? <CaretDownOutlined className="text-[14px]" /> : <CaretRightOutlined className="text-[14px]" />}
          </button>
          <Checkbox
            checked={state.checked}
            indeterminate={state.indeterminate}
            disabled={state.disabled}
            onClick={(event) => event.stopPropagation()}
            onChange={(event) => toggleLeaves(collectLeaves(node), event.target.checked)}
          />
          <button
            type="button"
            className="min-w-0 flex-1 cursor-pointer truncate border-0 bg-transparent p-0 text-left text-[13px] font-medium text-[var(--color-text-1)]"
            onClick={() => {
              setCollapsed((current) => {
                const next = new Set(current);
                if (next.has(node.key)) {
                  next.delete(node.key);
                } else {
                  next.add(node.key);
                }
                return next;
              });
            }}
          >
            <EllipsisWithTooltip
              text={groupLabel}
              tooltip={groupLabel}
              className="min-w-0 truncate"
              getPopupContainer={() => document.body}
            />
          </button>
        </div>
        {openNode ? node.children.map((child) => renderNode(child, depth + 1)) : null}
      </div>
    );
  };

  const selectedGroups = categories
    .map((category) => ({
      category,
      leaves: listCatalogLeaves([category]).filter((leaf) => draft.has(leafKey(leaf))),
    }))
    .filter((group) => group.leaves.length > 0);

  return (
    <Modal
      open={open}
      title={t('system.permission.addResourceType', '添加资源类型')}
      width={900}
      style={{ maxWidth: 'calc(100vw - 32px)' }}
      centered
      destroyOnHidden
      transitionName=""
      maskTransitionName=""
      onCancel={onCancel}
      footer={(
        <div className="flex justify-end gap-2">
          <Button onClick={onCancel}>{t('common.cancel')}</Button>
          <Button
            type="primary"
            disabled={draft.size === 0}
            onClick={() => onConfirm(selectedLeaves)}
          >
            {t('system.permission.confirmAddTypes', '添加')}
          </Button>
        </div>
      )}
    >
      <div className="flex h-[520px] max-h-[calc(100vh-220px)] min-h-[320px] min-w-0 flex-row">
        <div className="flex min-h-0 min-w-0 w-2/3 flex-none flex-col pr-4">
          {showTabs ? (
            <div className="mb-2 flex min-w-0 gap-4 overflow-x-auto">
              {categories.map((category) => {
                const count = categoryDraftCount(category);
                const active = category.key === (activeCategory?.key || '');
                const label = count > 0
                  ? t('system.permission.categorySelectedCount', '{name}（{count}）', {
                    name: category.title,
                    count: String(count),
                  })
                  : category.title;
                return (
                  <button
                    key={category.key}
                    type="button"
                    aria-pressed={active}
                    className={`shrink-0 cursor-pointer border-0 border-b-2 bg-transparent px-0 pb-1 text-[13px] ${
                      active
                        ? 'border-[var(--color-primary)] font-medium text-[var(--color-text-1)]'
                        : 'border-transparent text-[var(--color-text-2)]'
                    }`}
                    onClick={() => {
                      setActiveKey(category.key);
                      resetCategoryView(category, true);
                    }}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          ) : null}
          <KeywordSearch
            allowClear
            value={query}
            placeholder={searchPlaceholder(showTabs ? activeCategory?.module : undefined, t)}
            aria-label={searchPlaceholder(showTabs ? activeCategory?.module : undefined, t)}
            onChange={(event) => changeQuery(event.target.value)}
            onSearch={changeQuery}
            className="mb-2 w-60"
          />
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-3">
              <Checkbox
                checked={allVisibleSelected}
                indeterminate={someVisibleSelected && !allVisibleSelected}
                disabled={selectableVisible.length === 0}
                onChange={(event) => toggleLeaves(selectableVisible, event.target.checked)}
              >
                {searching
                  ? t('system.permission.selectSearchResults', '全选搜索结果')
                  : t('system.permission.selectCurrentCategory', '全选当前分类')}
              </Checkbox>
              <Checkbox checked={hideAdded} onChange={(event) => setHideAdded(event.target.checked)}>
                {t('system.permission.hideAddedTypes', '隐藏已添加')}
              </Checkbox>
            </div>
            {hasGroups ? (
              <div className="flex items-center gap-2">
                <Button
                  type="link"
                  className="h-auto px-0"
                  onClick={() => setCollapsed(new Set())}
                >
                  {t('system.permission.expandAllGroups', '全部展开')}
                </Button>
                <Button
                  type="link"
                  className="h-auto px-0"
                  onClick={() => setCollapsed(new Set(groupKeys(visibleRoots)))}
                >
                  {t('system.permission.collapseAllGroups', '全部收起')}
                </Button>
              </div>
            ) : null}
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            {visibleRoots.length === 0 ? (
              <div className="text-sm text-[var(--color-text-3)]">{t('system.permission.noMatchingType')}</div>
            ) : visibleRoots.map((node) => renderNode(node, 0))}
          </div>
        </div>
        <div className="flex min-h-0 min-w-0 w-1/3 flex-col border-l border-[var(--color-border-1)] pl-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="text-[13px] text-[var(--color-text-1)]">
              {t('system.permission.selectedDraftCount', '已选（{count}）', { count: String(draft.size) })}
            </span>
            <Button
              type="link"
              className="px-0"
              disabled={draft.size === 0}
              onClick={() => setDraft(new Set())}
            >
              {t('system.permission.clearDraftTypes', '清空')}
            </Button>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            {selectedLeaves.length === 0 ? (
              <p className="m-0 text-sm text-[var(--color-text-3)]">
                {t('system.permission.pickTypeFromLeft', '请从左侧选择资源类型')}
              </p>
            ) : selectedGroups.map((group) => (
              <div key={group.category.key} className="mb-3">
                {showTabs ? (
                  <div className="mb-1 text-xs font-medium text-[var(--color-text-2)]">
                    {t('system.permission.categorySelectedCount', '{name}（{count}）', {
                      name: group.category.title,
                      count: String(group.leaves.length),
                    })}
                  </div>
                ) : null}
                {group.leaves.map((leaf) => {
                  const key = leafKey(leaf);
                  const parts = labels[key] || { objectType: '', resourceName: leaf.label, full: leaf.label };
                  return (
                    <div key={key} className="flex min-h-8 items-center justify-between gap-2">
                      <EllipsisWithTooltip
                        text={parts.resourceName}
                        tooltip={parts.full}
                        className="min-w-0 truncate text-[13px] text-[var(--color-text-1)]"
                        getPopupContainer={() => document.body}
                      />
                      <Tooltip title={t('system.permission.removeType', '移除')}>
                        <button
                          type="button"
                          aria-label={`${t('system.permission.removeType', '移除')} ${parts.resourceName}`}
                          className="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[var(--color-text-3)]"
                          onClick={() => toggleLeaf(leaf, false)}
                        >
                          <CloseOutlined />
                        </button>
                      </Tooltip>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      </div>
    </Modal>
  );
};

export default TypePickerModal;
