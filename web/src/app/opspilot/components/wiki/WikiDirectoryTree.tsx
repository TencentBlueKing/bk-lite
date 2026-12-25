"use client";

import React, { useMemo, useState } from "react";
import { Button, Popconfirm, Progress, Tree } from "antd";
import type { DataNode as TreeDataNode } from "antd/lib/tree";
import { DeleteOutlined } from "@ant-design/icons";
import { useTranslation } from "@/utils/i18n";
import PermissionWrapper from "@/components/permission";
import type {
  KnowledgePage,
  WikiDirectoryNode,
} from "@/app/opspilot/types/wiki";
import {
  canDeleteKnowledgeDirectory,
  isMaterialsRootDirectory,
  parseWikiTreeSelection,
  wikiMaterialTreeKey,
  wikiPageTreeKey,
} from "@/app/opspilot/utils/wikiDirectoryTreeOps";
import { useImeSafeSearchInput } from "@/app/opspilot/utils/imeKeyboard";
import KeywordSearch from "@/components/keyword-search";
import { formatWikiDirectoryLabel } from "./wikiFormat";

const directoryKey = (id: number) => `directory:${id}`;

export interface WikiTreePageItem {
  id: number;
  title: string;
  page_type: string;
  directory: number | null;
}

export interface WikiTreeMaterialItem {
  id: number;
  name: string;
}

interface WikiDirectoryTreeProps {
  directories: WikiDirectoryNode[];
  pages: WikiTreePageItem[];
  materials?: WikiTreeMaterialItem[];
  unclassifiedDirectoryId: number | null;
  selectedPageId: number | null;
  selectedMaterialId?: number | null;
  search: string;
  onSearchChange: (value: string) => void;
  onSelectPage: (pageId: number) => void;
  onSelectMaterial?: (materialId: number) => void;
  canMutate?: boolean;
  onDeletePage?: (pageId: number) => void;
  onDeleteDirectory?: (directoryId: number) => void;
  importProgress?: number | null;
  importProgressLabel?: string | null;
}

const WikiDirectoryTree: React.FC<WikiDirectoryTreeProps> = ({
  directories,
  pages,
  materials = [],
  unclassifiedDirectoryId,
  selectedPageId,
  selectedMaterialId = null,
  search,
  onSearchChange,
  onSelectPage,
  onSelectMaterial,
  canMutate = false,
  onDeletePage,
  onDeleteDirectory,
  importProgress = null,
  importProgressLabel = null,
}) => {
  const { t } = useTranslation();
  const [expandedKeys, setExpandedKeys] = useState<React.Key[]>([]);
  const searchInput = useImeSafeSearchInput(search, onSearchChange);

  const pagesByDirectory = useMemo(() => {
    const map = new Map<number | null, WikiTreePageItem[]>();
    const keyword = search.trim().toLowerCase();
    pages.forEach((page) => {
      if (keyword && !page.title.toLowerCase().includes(keyword)) return;
      const key = page.directory ?? null;
      const list = map.get(key) || [];
      list.push(page);
      map.set(key, list);
    });
    map.forEach((list, key) => {
      map.set(
        key,
        [...list].sort((a, b) => a.title.localeCompare(b.title, "zh")),
      );
    });
    return map;
  }, [pages, search]);

  const treeData = useMemo<TreeDataNode[]>(() => {
    const compareDirectories = (
      left: WikiDirectoryNode,
      right: WikiDirectoryNode,
    ) => {
      if (left.id === unclassifiedDirectoryId) return -1;
      if (right.id === unclassifiedDirectoryId) return 1;
      return left.order - right.order || left.name.localeCompare(right.name);
    };

    const stopTreeSelect = (event: React.MouseEvent) => {
      event.preventDefault();
      event.stopPropagation();
    };

    const renderDeleteControl = (
      confirm: string,
      onConfirm: () => void,
    ) => (
      <PermissionWrapper requiredPermissions={["Edit"]}>
        <Popconfirm
          title={confirm}
          disabled={!canMutate}
          onConfirm={onConfirm}
        >
          <Button
            type="text"
            size="small"
            danger
            disabled={!canMutate}
            icon={<DeleteOutlined />}
            className="h-6 w-6 min-w-6 p-0 opacity-0 group-hover:opacity-100"
            aria-label={t("common.delete")}
            onMouseDown={stopTreeSelect}
            onClick={stopTreeSelect}
          />
        </Popconfirm>
      </PermissionWrapper>
    );

    const toPageNode = (page: WikiTreePageItem): TreeDataNode => ({
      key: wikiPageTreeKey(page.id),
      isLeaf: true,
      title: (
        <span className="group flex min-w-0 items-center gap-1">
          <span className="block min-w-0 flex-1 truncate text-[13px] leading-5">
            {page.title}
          </span>
          {onDeletePage
            ? renderDeleteControl(t("wiki.deletePageConfirm"), () => {
              onDeletePage(page.id);
            })
            : null}
        </span>
      ),
    });

    const toMaterialNode = (material: WikiTreeMaterialItem): TreeDataNode => ({
      key: wikiMaterialTreeKey(material.id),
      isLeaf: true,
      title: (
        <span className="block min-w-0 truncate text-[13px] leading-5">
          {material.name}
        </span>
      ),
    });

    const keyword = search.trim().toLowerCase();
    const visibleMaterials = [...materials]
      .filter((material) =>
        !keyword || material.name.toLowerCase().includes(keyword),
      )
      .sort((left, right) => left.name.localeCompare(right.name, "zh"));

    const toTreeNode = (directory: WikiDirectoryNode): TreeDataNode => {
      const isUnclassified = directory.id === unclassifiedDirectoryId;
      const label = formatWikiDirectoryLabel(t, directory);
      const childDirectories = [...(directory.children || [])].sort(
        compareDirectories,
      );
      const childPages = pagesByDirectory.get(directory.id) || [];
      const materialsRoot = isMaterialsRootDirectory(directory);
      const materialItems = materialsRoot ? visibleMaterials : [];
      const emptyMaterials =
        materialsRoot &&
        !keyword &&
        materialItems.length === 0 &&
        childDirectories.length === 0 &&
        childPages.length === 0;

      const showDirectoryDelete =
        Boolean(onDeleteDirectory) &&
        canDeleteKnowledgeDirectory(
          directories,
          directory,
          unclassifiedDirectoryId,
        );

      return {
        key: directoryKey(directory.id),
        selectable: false,
        isLeaf: emptyMaterials,
        className: emptyMaterials ? "wiki-materials-root-empty" : undefined,
        title: (
          <span className="group flex min-w-0 flex-col gap-0.5">
            <span className="flex min-w-0 items-center gap-1">
              <span className="block min-w-0 flex-1 truncate text-[13px] font-medium leading-5 text-[var(--color-text-1)]">
                {label}
              </span>
              {showDirectoryDelete
                ? renderDeleteControl(t("wiki.deleteDirectoryConfirm"), () => {
                  onDeleteDirectory?.(directory.id);
                })
                : null}
            </span>
            {emptyMaterials ? (
              <span className="block text-[12px] font-normal leading-5 text-[var(--color-text-3)]">
                {t("wiki.materialsRootEmpty")}
              </span>
            ) : null}
          </span>
        ),
        children: emptyMaterials
          ? []
          : [
            ...childDirectories.map(toTreeNode),
            ...materialItems.map(toMaterialNode),
            ...childPages.map(toPageNode),
          ],
      };
    };

    const orphanPages = pagesByDirectory.get(null) || [];
    // 不再包一层「全部知识」：当前交互只选页面，该虚拟节点不可点、无筛选效果，徒增缩进
    return [
      ...[...directories].sort(compareDirectories).map(toTreeNode),
      ...orphanPages.map(toPageNode),
    ];
  }, [
    canMutate,
    directories,
    materials,
    onDeleteDirectory,
    onDeletePage,
    pagesByDirectory,
    search,
    t,
    unclassifiedDirectoryId,
  ]);

  const defaultExpanded = useMemo(() => {
    const keys: React.Key[] = [];
    const walk = (nodes: WikiDirectoryNode[]) => {
      nodes.forEach((node) => {
        keys.push(directoryKey(node.id));
        walk(node.children || []);
      });
    };
    walk(directories);
    return keys;
  }, [directories]);

  const effectiveExpandedKeys =
    expandedKeys.length > 0 ? expandedKeys : defaultExpanded;

  const selectedKeys =
    selectedMaterialId !== null
      ? [wikiMaterialTreeKey(selectedMaterialId)]
      : selectedPageId !== null
        ? [wikiPageTreeKey(selectedPageId)]
        : [];

  return (
    <aside className="flex h-full w-[260px] shrink-0 flex-col border-r border-[var(--color-border)] bg-[var(--color-bg-1)]">
      <div className="border-b border-[var(--color-border)] px-3 py-3">
        <div className="mb-2 text-sm font-semibold text-[var(--color-text-1)]">
          {t("wiki.directoryTitle")}
        </div>
        <KeywordSearch
          allowClear
          size="small"
          className="w-full"
          value={searchInput.value}
          placeholder={t("common.search")}
          onChange={searchInput.onChange}
          onCompositionStart={searchInput.onCompositionStart}
          onCompositionEnd={searchInput.onCompositionEnd}
          onSearch={searchInput.onSearch}
        />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        <Tree
          blockNode
          showIcon={false}
          expandedKeys={effectiveExpandedKeys}
          selectedKeys={selectedKeys}
          treeData={treeData}
          className={[
            "wiki-knowledge-tree bg-transparent",
            // 节点行：无图标、圆角、紧凑内边距（对齐 canvas PageRow）
            "[&_.ant-tree-treenode]:w-full [&_.ant-tree-treenode]:py-[1px]",
            "[&_.ant-tree-node-content-wrapper]:min-w-0",
            "[&_.ant-tree-node-content-wrapper]:rounded-md",
            "[&_.ant-tree-node-content-wrapper]:border-transparent",
            "[&_.ant-tree-node-content-wrapper]:px-2.5 [&_.ant-tree-node-content-wrapper]:py-1.5",
            "[&_.ant-tree-node-content-wrapper:hover]:!bg-[var(--color-fill-2)]",
            "[&_.ant-tree-title]:block [&_.ant-tree-title]:min-w-0",
            // 选中：浅填充 + 主题色文字（对齐 canvas fill.secondary / accent.primary）
            // Ant 版本差异：selected 可能在 content-wrapper 或 treenode 上
            "[&_.ant-tree-node-content-wrapper.ant-tree-node-selected]:!bg-[var(--color-fill-2)]",
            "[&_.ant-tree-node-content-wrapper.ant-tree-node-selected]:!text-[var(--color-primary)]",
            "[&_.ant-tree-node-content-wrapper.ant-tree-node-selected]:font-medium",
            "[&_.ant-tree-node-selected_.ant-tree-node-content-wrapper]:!bg-[var(--color-fill-2)]",
            "[&_.ant-tree-node-selected_.ant-tree-node-content-wrapper]:!text-[var(--color-primary)]",
            "[&_.ant-tree-node-selected_.ant-tree-node-content-wrapper]:font-medium",
            // 展开箭头保持中性色，不抢视觉
            "[&_.ant-tree-switcher]:text-[var(--color-text-3)]",
            "[&_.ant-tree-switcher]:flex [&_.ant-tree-switcher]:items-center [&_.ant-tree-switcher]:justify-center",
            // 「来源」空说明不是页面，去掉树节点的可点态
            "[&_.wiki-materials-root-empty>.ant-tree-node-content-wrapper]:cursor-default",
            "[&_.wiki-materials-root-empty>.ant-tree-node-content-wrapper:hover]:!bg-transparent",
          ].join(" ")}
          onExpand={(keys) => setExpandedKeys(keys)}
          onSelect={(keys) => {
            if (!keys.length) return;
            const selected = parseWikiTreeSelection(String(keys[0]));
            if (selected?.kind === "page") onSelectPage(selected.id);
            if (selected?.kind === "material") onSelectMaterial?.(selected.id);
          }}
        />
      </div>
      <div className="border-t border-[var(--color-border)] px-3 py-2 text-[11px] text-[var(--color-text-3)]">
        {importProgress != null && (
          <div className="mb-2">
            <div className="mb-1 text-[var(--color-text-2)]">
              {importProgressLabel
                || t("wiki.okfImportProgress", undefined, { progress: importProgress })}
            </div>
            <Progress
              percent={importProgress}
              size="small"
              status="active"
              showInfo={false}
            />
          </div>
        )}
        {t("wiki.directoryPageCount", undefined, { count: pages.length })}
      </div>
    </aside>
  );
};

export const toWikiTreePages = (
  pages: KnowledgePage[],
): WikiTreePageItem[] =>
  pages.map((page) => ({
    id: page.id,
    title: page.title,
    page_type: page.page_type,
    directory: page.directory ?? null,
  }));

/** 按左侧树展示顺序取第一份页面：目录(含空目录跳过) → 子目录 → 目录下页面 → 无目录孤儿页。 */
export const findFirstWikiTreePageId = (
  directories: WikiDirectoryNode[],
  pages: WikiTreePageItem[],
  unclassifiedDirectoryId: number | null,
  search = "",
): number | null => {
  const pagesByDirectory = new Map<number | null, WikiTreePageItem[]>();
  const keyword = search.trim().toLowerCase();
  pages.forEach((page) => {
    if (keyword && !page.title.toLowerCase().includes(keyword)) return;
    const key = page.directory ?? null;
    const list = pagesByDirectory.get(key) || [];
    list.push(page);
    pagesByDirectory.set(key, list);
  });
  pagesByDirectory.forEach((list, key) => {
    pagesByDirectory.set(
      key,
      [...list].sort((a, b) => a.title.localeCompare(b.title, "zh")),
    );
  });

  const compareDirectories = (
    left: WikiDirectoryNode,
    right: WikiDirectoryNode,
  ) => {
    if (left.id === unclassifiedDirectoryId) return -1;
    if (right.id === unclassifiedDirectoryId) return 1;
    return left.order - right.order || left.name.localeCompare(right.name);
  };

  const walkDirectory = (directory: WikiDirectoryNode): number | null => {
    const childDirectories = [...(directory.children || [])].sort(
      compareDirectories,
    );
    for (const child of childDirectories) {
      const found = walkDirectory(child);
      if (found != null) return found;
    }
    const childPages = pagesByDirectory.get(directory.id) || [];
    return childPages[0]?.id ?? null;
  };

  for (const directory of [...directories].sort(compareDirectories)) {
    const found = walkDirectory(directory);
    if (found != null) return found;
  }
  const orphanPages = pagesByDirectory.get(null) || [];
  return orphanPages[0]?.id ?? null;
};

export default WikiDirectoryTree;
