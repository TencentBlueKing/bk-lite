import React, { useEffect, useRef, useState } from 'react';
import { Tree, Spin } from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import { CaretDownFilled } from '@ant-design/icons';
import KeywordSearch from '@/components/keyword-search';
import { SidebarToolbar } from '@/components/resizable-sidebar';
import { TreeItem, TableDataItem, TreeSortData } from '@/app/monitor/types';
import { useTranslation } from '@/utils/i18n';
import type { TreeProps, TreeDataNode } from 'antd';
import { cloneDeep } from 'lodash';
import ObjectIcon from '@/app/monitor/components/objectIcon';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import EmptyModelVisibilityToggle from '@/components/empty-model-visibility-toggle';
import { useHideEmptyModelPreference } from '@/components/empty-model-visibility-toggle/useHideEmptyModelPreference';
import {
  MONITOR_OBJECT_TREE_HIDE_EMPTY_MODEL_KEY,
  omitEmptyCountedNodes,
  treeHasInstanceCounts,
} from '@/utils/emptyModelTree';
import styles from './index.module.scss';
import { shouldNotifyTreeNodeSelect } from './selectionNotify';

interface TreeComponentProps {
  data: TreeItem[];
  defaultSelectedKey?: React.Key;
  loading?: boolean;
  draggable?: boolean;
  showAllMenu?: boolean;
  /** 允许选中带 children 的一级分类（如「数据库」），用于按分类展示全部能力 */
  allowParentSelect?: boolean;
  searchPlaceholder?: string;
  toolbarActions?: React.ReactNode;
  /** 数据只有一层时按列表展示，去掉缩进、连线和展开箭头 */
  flat?: boolean;
  onNodeSelect?: (key: string) => void;
  onNodeDrag?: (sortNodes: TreeSortData[], nodes: TreeDataNode[]) => void;
}

const TreeComponent: React.FC<TreeComponentProps> = ({
  data,
  defaultSelectedKey,
  loading = false,
  draggable = false,
  showAllMenu = false,
  allowParentSelect = false,
  searchPlaceholder,
  toolbarActions,
  flat = false,
  onNodeSelect,
  onNodeDrag
}) => {
  const { t } = useTranslation();
  const [selectedKeys, setSelectedKeys] = useState<React.Key[]>([]);
  const [expandedKeys, setExpandedKeys] = useState<React.Key[]>([]);
  const [treeSearchValue, setTreeSearchValue] = useState<string>('');
  const [originalTreeData, setOriginalTreeData] = useState<TreeItem[]>([]);
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const lastNotifiedKeyRef = useRef('');
  const appliedSearchRef = useRef('');
  const expandedKeysBeforeSearchRef = useRef<React.Key[] | null>(null);
  const {
    hideEmptyModels,
    hideEmptyModelsRef,
    preferenceReady,
    updateHideEmptyModels,
  } = useHideEmptyModelPreference(MONITOR_OBJECT_TREE_HIDE_EMPTY_MODEL_KEY);

  const notifyNodeSelect = (key: React.Key) => {
    if (!shouldNotifyTreeNodeSelect(lastNotifiedKeyRef.current, key)) {
      return;
    }
    lastNotifiedKeyRef.current = String(key);
    onNodeSelect?.(String(key));
  };

  useEffect(() => {
    if (!defaultSelectedKey) return;
    setSelectedKeys([defaultSelectedKey]);
    notifyNodeSelect(defaultSelectedKey);
  }, [defaultSelectedKey]);

  const filterAllMenu = (data: TreeItem[], searchValue: string = '') => {
    if (!showAllMenu) {
      return data.filter((item) => item.key !== 'all');
    }
    if (searchValue) {
      return data.filter((item) => item.key !== 'all');
    }
    return data;
  };

  const collectKeysWithChildren = (nodes: TreeItem[]): React.Key[] => {
    const keys: React.Key[] = [];
    nodes.forEach((item) => {
      if (item.children?.length) {
        keys.push(item.key);
        keys.push(...collectKeysWithChildren(item.children));
      }
    });
    return keys;
  };

  const restoreMatchingNodeChildren = (
    filtered: TreeItem[],
    original: TreeItem[],
    searchValue: string
  ): TreeItem[] => {
    const needle = searchValue.toLowerCase();
    return filtered.map((item) => {
      const originalItem = original.find((orig) => orig.key === item.key);
      if (!originalItem) return item;
      const titleMatches = String(item.title).toLowerCase().includes(needle);
      const originalChildren = originalItem.children || [];
      if (
        titleMatches &&
        (!item.children || item.children.length === 0) &&
        originalChildren.length
      ) {
        return { ...item, children: originalChildren };
      }
      return {
        ...item,
        children: restoreMatchingNodeChildren(
          item.children || [],
          originalChildren,
          searchValue
        )
      };
    });
  };

  const handleSelect = (selectedKeys: React.Key[], info: any) => {
    const hasChildren = !!info.node?.children?.length;
    // 默认仅叶子可选；allowParentSelect 时一级分类也可选（如点「数据库」看该类全部能力）。
    // 带 label 的监控对象（如 Cisco Meraki）即使挂了派生子节点也要能选中。
    const isObjectNode = Boolean(info.node?.label);
    if ((!hasChildren || allowParentSelect || isObjectNode) && selectedKeys?.length) {
      setSelectedKeys(selectedKeys);
      notifyNodeSelect(selectedKeys[0]);
    }
  };

  const filterTree = (data: TreeItem[], searchValue: string): TreeItem[] => {
    return data
      .map((item: any) => {
        const children = filterTree(item.children || [], searchValue);
        if (
          item.title.toLowerCase().includes(searchValue.toLowerCase()) ||
          children.length
        ) {
          return {
            ...item,
            children
          };
        }
        return null;
      })
      .filter(Boolean) as TreeItem[];
  };

  const buildVisibleTree = (
    source: TreeItem[],
    searchValue: string,
    hideEmpty: boolean
  ) => {
    const searched = searchValue
      ? restoreMatchingNodeChildren(
        filterAllMenu(filterTree(source, searchValue), searchValue),
        source,
        searchValue
      )
      : filterAllMenu(source);
    return hideEmpty ? omitEmptyCountedNodes(searched) : searched;
  };

  useEffect(() => {
    setOriginalTreeData(data);
    appliedSearchRef.current = '';
    expandedKeysBeforeSearchRef.current = null;
    const next = buildVisibleTree(data, '', hideEmptyModelsRef.current);
    setTreeData(next);
    setExpandedKeys(next.map((item) => item.key));
  }, [data]);

  const handleSearchTree = (value: string) => {
    appliedSearchRef.current = value;
    const next = buildVisibleTree(
      originalTreeData,
      value,
      hideEmptyModelsRef.current
    );
    setTreeData(next);
    if (value) {
      if (expandedKeysBeforeSearchRef.current === null) {
        expandedKeysBeforeSearchRef.current = expandedKeys;
      }
      setExpandedKeys(collectKeysWithChildren(next));
      return;
    }
    setExpandedKeys(
      expandedKeysBeforeSearchRef.current ?? next.map((item) => item.key)
    );
    expandedKeysBeforeSearchRef.current = null;
  };

  const handleHideEmptyModelsChange = (hide: boolean) => {
    updateHideEmptyModels(hide);
    setTreeData(
      buildVisibleTree(originalTreeData, appliedSearchRef.current, hide)
    );
  };

  const onDrop: TreeProps['onDrop'] = (info) => {
    const { dragNode, node: dropNode } = info;
    const dropKey = dropNode.key;
    const dragKey = dragNode.key;
    const dropPos = dropNode.pos.split('-');
    const dragPos = dragNode.pos.split('-');
    const dropLevel = dropPos.length; // 层级
    const dragLevel = dragPos.length; // 层级
    const dropPosition =
      info.dropPosition - Number(dropPos[dropPos.length - 1]);
    const _data = cloneDeep(data);
    // 一级节点只能在同级节点中排序
    if (dragLevel === 2) {
      if (
        dropNode.dragOverGapTop ||
        dropLevel === 2 ||
        dropNode.dragOverGapBottom
      ) {
        // 拖拽到最后一个下方时，dropNode.dragOverGapBottom 为 true
        // 此时 targetKey 应该是 dropNode 自身（一级节点没有父节点）
        const targetKey = dropNode.dragOverGapBottom
          ? dropKey // 直接使用 dropKey，因为一级节点没有父节点
          : dropKey;
        const draggingIndex = _data.findIndex((item) => item.key === dragKey);
        const targetIndex = _data.findIndex((item) => item.key === targetKey);
        if (draggingIndex === -1 || targetIndex === -1) return;
        const [draggedItem] = _data.splice(draggingIndex, 1);
        // 如果拖到下方，需要插入到 targetIndex 后面
        const insertIndex = dropNode.dragOverGapBottom
          ? targetIndex + 1
          : targetIndex;
        // 考虑删除元素后索引的变化
        const adjustedIndex =
          draggingIndex < insertIndex ? insertIndex - 1 : insertIndex;
        _data.splice(adjustedIndex, 0, draggedItem);
        onNodeDrag && onNodeDrag(getTreeSortData(_data), _data);
      }
      return;
    }
    // 子节点不能拖拽到非父节点内
    if (
      dragLevel === 3 &&
      (dragPos[0] !== dropPos[0] ||
        dragPos[1] !== dropPos[1] ||
        (dropLevel === 2 && info.dropToGap) ||
        (dropLevel === 3 && !info.dropToGap))
    ) {
      return;
    }
    const loop = (
      data: TreeDataNode[],
      key: React.Key,
      callback: (node: TreeDataNode, i: number, data: TreeDataNode[]) => void
    ) => {
      for (let i = 0; i < data.length; i++) {
        if (data[i].key === key) {
          return callback(data[i], i, data);
        }
        if (data[i].children) {
          loop(data[i].children!, key, callback);
        }
      }
    };
    let dragObj: TreeDataNode;
    loop(_data, dragKey, (item, index, arr) => {
      arr.splice(index, 1);
      dragObj = item;
    });
    if (!info.dropToGap) {
      loop(_data, dropKey, (item) => {
        item.children = item.children || [];
        item.children.unshift(dragObj);
      });
    } else {
      let ar: TreeDataNode[] = [];
      let i: number;
      loop(_data, dropKey, (_item, index, arr) => {
        ar = arr;
        i = index;
      });
      if (dropPosition === -1) {
        ar.splice(i!, 0, dragObj!);
      } else {
        ar.splice(i! + 1, 0, dragObj!);
      }
    }
    onNodeDrag && onNodeDrag(getTreeSortData(_data), _data);
  };

  // 叶子节点带 icon/count 时渲染「图标 + 标签 + 计数徽标」,否则按纯文本(向后兼容既有调用方)。
  const renderTitle = (node: TreeDataNode) => {
    const item = node as unknown as TreeItem;
    const hasMeta = !!item.icon || item.count != null;
    if (!hasMeta) {
      return <span>{item.title}</span>;
    }
    return (
      <span className={`${styles.node} treeMetaNode`}>
        <span className={styles.icon}>
          <ObjectIcon icon={item.icon} />
        </span>
        <span className={styles.label}>
          {typeof item.title === 'string' ? (
            <EllipsisWithTooltip className={styles.ellipsis} text={item.title} />
          ) : (
            item.title
          )}
        </span>
        {item.count != null ? (
          <span className={styles.count}>{item.count}</span>
        ) : null}
      </span>
    );
  };

  const getTreeSortData = (data: any[]) => {
    return data.map((item) => {
      return {
        type: item.key,
        object_list: (item.children || []).map(
          (child: TableDataItem) => child.label
        )
      };
    });
  };

  const showEmptyModelToggle = preferenceReady && treeHasInstanceCounts(data);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <Spin
        spinning={loading}
        wrapperClassName="flex h-full min-h-0 flex-1 flex-col [&_.ant-spin-container]:flex [&_.ant-spin-container]:h-full [&_.ant-spin-container]:min-h-0 [&_.ant-spin-container]:flex-1 [&_.ant-spin-container]:flex-col"
      >
        <SidebarToolbar className="mb-3 shrink-0">
          <div className="flex min-w-0 items-center gap-2">
            <KeywordSearch
              size="small"
              className="min-w-0 flex-1"
              allowClear
              placeholder={searchPlaceholder || t('monitor.object.searchObject')}
              aria-label={searchPlaceholder || t('monitor.object.searchObject')}
              value={treeSearchValue}
              onChange={(e) => setTreeSearchValue(e.target.value)}
              onSearch={handleSearchTree}
            />
            {toolbarActions ? (
              <div className="flex shrink-0 items-center gap-1">
                {toolbarActions}
              </div>
            ) : null}
          </div>
        </SidebarToolbar>
        {showEmptyModelToggle ? (
          <div className="mb-3 flex shrink-0 items-center pr-2">
            <EmptyModelVisibilityToggle
              hideEmptyModels={hideEmptyModels}
              onChange={handleHideEmptyModelsChange}
            />
          </div>
        ) : null}
        {treeData.length ? (
          <div className={`${styles.treeWrap} ${flat ? styles.flatList : ''} min-h-0 flex-1 overflow-x-hidden overflow-y-auto pr-2`}>
            <Tree
              showLine={flat ? false : { showLeafIcon: false }}
              switcherIcon={flat ? null : <CaretDownFilled className="!text-[12px] text-[var(--color-text-3)]" />}
              draggable={draggable}
              selectedKeys={selectedKeys}
              expandedKeys={expandedKeys}
              treeData={treeData}
              titleRender={renderTitle}
              onExpand={(keys) => setExpandedKeys(keys)}
              onSelect={handleSelect}
              onDrop={onDrop}
            />
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <CompactEmptyState description={t('common.noData')} />
          </div>
        )}
      </Spin>
    </div>
  );
};

export default TreeComponent;
