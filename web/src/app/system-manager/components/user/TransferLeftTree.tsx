import React, { useEffect, useState } from 'react';
import { Tree, Checkbox } from 'antd';
import { CaretDownFilled } from '@ant-design/icons';
import KeywordSearch from '@/components/keyword-search';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import {
  isFullySelected,
  processLeftTreeData,
  isNodeDisabled,
  getSelectableLeafKeys,
  resolveRoleTreeLabel,
  TRANSFER_TREE_HEIGHT,
} from '@/app/system-manager/utils/roleTreeUtils';

const hasKey = (keys: React.Key[], targetKey: React.Key) =>
  keys.some((key) => String(key) === String(targetKey));

const getLeafRoleKeys = getSelectableLeafKeys;

const getRoleNodeCheckState = (
  node: TreeDataNode,
  personalRoleIds: React.Key[],
  organizationRoleIds: React.Key[]
) => {
  const leafKeys = getLeafRoleKeys(node);
  const selectedLeafKeys = leafKeys.filter(
    (key) => hasKey(personalRoleIds, key) || hasKey(organizationRoleIds, key)
  );

  const checked = leafKeys.length > 0 && selectedLeafKeys.length === leafKeys.length;
  const indeterminate = selectedLeafKeys.length > 0 && selectedLeafKeys.length < leafKeys.length;

  if (!node.children || node.children.length === 0) {
    const isPersonalRole = hasKey(personalRoleIds, node.key);
    const isOrganizationRole = hasKey(organizationRoleIds, node.key);

    return {
      checked: isPersonalRole,
      indeterminate: !isPersonalRole && isOrganizationRole,
    };
  }

  return { checked, indeterminate };
};

interface TransferLeftTreeProps {
  treeData: TreeDataNode[];
  selectedKeys: React.Key[];
  personalRoleIds: React.Key[];
  organizationRoleIds: React.Key[];
  leftSearchValue: string;
  leftExpandedKeys: React.Key[];
  disabled: boolean;
  loading: boolean;
  mode: 'group' | 'role';
  enableSubGroupSelect: boolean;
  t: (key: string) => string;
  onSearchChange: (value: string) => void;
  onExpandedKeysChange: (keys: React.Key[]) => void;
  onChange: (keys: React.Key[]) => void;
  onSubGroupToggle: (node: TreeDataNode, includeAll: boolean) => void;
  treeHeight?: number;
  /** 树高取自身容器的 clientHeight，不再使用外部像素高度。 */
  fillHeight?: boolean;
  showSearch?: boolean;
}

function renderTreeNodeTitle(
  node: TreeDataNode,
  selectedKeys: React.Key[],
  enableSubGroupSelect: boolean,
  onSubGroupToggle: (node: TreeDataNode, includeAll: boolean) => void,
  t: (key: string) => string
): React.ReactNode {
  const hasChildren = node.children && node.children.length > 0;
  const nodeTitle = typeof node.title === 'function' ? node.title(node) : node.title;

  if (!hasChildren || !enableSubGroupSelect) {
    return nodeTitle;
  }

  const isAllSubGroupsSelected = isFullySelected(node, selectedKeys);

  return (
    <div className="flex items-center justify-between w-full" onClick={(e) => e.stopPropagation()}>
      <span>{nodeTitle}</span>
      <Checkbox
        checked={isAllSubGroupsSelected}
        disabled={node.disabled === true}
        onChange={(e) => {
          e.stopPropagation();
          onSubGroupToggle(node, e.target.checked);
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <span className="text-xs">{t('system.user.selectAllSubGroups')}</span>
      </Checkbox>
    </div>
  );
}

function transformLeftTreeData(
  nodes: TreeDataNode[],
  selectedKeys: React.Key[],
  enableSubGroupSelect: boolean,
  onSubGroupToggle: (node: TreeDataNode, includeAll: boolean) => void,
  t: (key: string) => string
): TreeDataNode[] {
  return nodes.map(node => ({
    ...node,
    title: renderTreeNodeTitle(node, selectedKeys, enableSubGroupSelect, onSubGroupToggle, t),
    children: node.children ? transformLeftTreeData(
      node.children,
      selectedKeys,
      enableSubGroupSelect,
      onSubGroupToggle,
      t
    ) : undefined
  }));
}

function transformRoleTreeData(
  nodes: TreeDataNode[],
  personalRoleIds: React.Key[],
  organizationRoleIds: React.Key[],
  disabled: boolean,
  loading: boolean,
  onChange: (keys: React.Key[]) => void,
  t: (id: string, defaultMessage?: string) => string,
): TreeDataNode[] {
  return nodes.map((node) => {
    const { checked, indeterminate } = getRoleNodeCheckState(node, personalRoleIds, organizationRoleIds);
    const leafKeys = getLeafRoleKeys(node);
    const toggleNode = (nextChecked: boolean) => {
      if (disabled || loading) {
        return;
      }

      const nextPersonalRoleIds = nextChecked
        ? [...new Map([...personalRoleIds, ...leafKeys].map((key) => [String(key), key])).values()]
        : personalRoleIds.filter((key) => !leafKeys.some((leafKey) => String(leafKey) === String(key)));

      onChange(nextPersonalRoleIds.filter(
        (key): key is Exclude<React.Key, symbol> => typeof key !== 'symbol'
      ));
    };

    return {
      ...node,
      disableCheckbox: true,
      title: (
        <div className="flex items-center gap-2" onClick={(event) => event.stopPropagation()}>
          <Checkbox
            checked={checked}
            indeterminate={indeterminate}
            onChange={(event) => {
              event.stopPropagation();
              toggleNode(event.target.checked);
            }}
            onClick={(event) => event.stopPropagation()}
            disabled={disabled || loading}
          />
          <span>{resolveRoleTreeLabel(node, t)}</span>
        </div>
      ),
      children: node.children
        ? transformRoleTreeData(node.children, personalRoleIds, organizationRoleIds, disabled, loading, onChange, t)
        : undefined,
    };
  });
}

const TransferLeftTree: React.FC<TransferLeftTreeProps> = ({
  treeData,
  selectedKeys,
  personalRoleIds,
  organizationRoleIds,
  leftSearchValue,
  leftExpandedKeys,
  disabled,
  loading,
  mode,
  enableSubGroupSelect,
  t,
  onSearchChange,
  onExpandedKeysChange,
  onChange,
  onSubGroupToggle,
  treeHeight = TRANSFER_TREE_HEIGHT,
  fillHeight = false,
  showSearch = true,
}) => {
  const treeHostRef = React.useRef<HTMLDivElement>(null);
  const [filledTreeHeight, setFilledTreeHeight] = React.useState(0);
  const [searchDraft, setSearchDraft] = useState(leftSearchValue);

  useEffect(() => {
    setSearchDraft(leftSearchValue);
  }, [leftSearchValue]);

  React.useLayoutEffect(() => {
    if (!fillHeight) {
      return undefined;
    }
    const host = treeHostRef.current;
    if (!host) {
      return undefined;
    }
    const measure = () => {
      const next = Math.floor(host.clientHeight);
      if (next > 0) {
        setFilledTreeHeight((prev) => (prev === next ? prev : next));
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    return () => observer.disconnect();
  }, [fillHeight]);
  const processedTreeData = React.useMemo(() => {
    if (mode === 'group' && enableSubGroupSelect) {
      return transformLeftTreeData(
        treeData,
        selectedKeys,
        enableSubGroupSelect,
        onSubGroupToggle,
        t
      );
    }

    if (mode === 'role') {
      return transformRoleTreeData(
        treeData,
        personalRoleIds,
        organizationRoleIds,
        disabled,
        loading,
        onChange,
        t,
      );
    }

    return processLeftTreeData(treeData);
  }, [treeData, selectedKeys, enableSubGroupSelect, onSubGroupToggle, t, mode, personalRoleIds, organizationRoleIds, disabled, loading, onChange]);

  const handleCheck = React.useCallback((checkedKeys: React.Key[] | { checked: React.Key[]; halfChecked: React.Key[] }, info: { checkedNodes: TreeDataNode[] }) => {
    if (disabled || loading) return;

    const validCheckedNodes = info.checkedNodes.filter((node) => !isNodeDisabled(node));
    const newKeys = validCheckedNodes.map((node) => node.key);

    onChange(newKeys);
  }, [disabled, loading, onChange]);

  const resolvedTreeHeight = fillHeight ? filledTreeHeight : treeHeight;

  return (
    <div className={fillHeight ? 'flex h-full min-h-0 flex-1 flex-col overflow-hidden' : 'flex flex-col'}>
      {showSearch ? (
        <div className="p-2">
          <KeywordSearch
            size="small"
            className="w-full"
            placeholder={mode === 'group' ? t('system.role.searchAvailableOrganizations') : t('system.role.searchAvailableRoles')}
            aria-label={mode === 'group' ? t('system.role.searchAvailableOrganizations') : t('system.role.searchAvailableRoles')}
            value={searchDraft}
            onChange={(event) => setSearchDraft(event.target.value)}
            onSearch={(value) => {
              setSearchDraft(value);
              onSearchChange(value);
            }}
            allowClear
          />
        </div>
      ) : null}
      {fillHeight ? (
        <div className="relative min-h-0 flex-1 overflow-hidden">
          <div className="absolute inset-0 overflow-hidden px-1 pb-1 pt-3">
            <div ref={treeHostRef} className="h-full overflow-hidden">
              {resolvedTreeHeight > 0 ? (
                <Tree
                  blockNode
                  virtual
                  height={resolvedTreeHeight}
                  showLine={mode === 'group' ? { showLeafIcon: false } : undefined}
                  switcherIcon={mode === 'group' ? <CaretDownFilled className="!text-[12px] text-[var(--color-text-3)]" /> : undefined}
                  checkable={mode === 'group'}
                  selectable={false}
                  checkStrictly={mode === 'group'}
                  expandedKeys={leftExpandedKeys}
                  onExpand={(keys) => onExpandedKeysChange(keys)}
                  checkedKeys={mode === 'group' ? { checked: selectedKeys, halfChecked: [] } : undefined}
                  treeData={processedTreeData}
                  disabled={disabled || loading}
                  onCheck={mode === 'group' ? handleCheck : undefined}
                />
              ) : null}
            </div>
          </div>
        </div>
      ) : (
        <div className={showSearch ? 'p-1' : 'px-1 pb-1 pt-3'}>
          <Tree
            blockNode
            virtual
            height={resolvedTreeHeight}
            showLine={mode === 'group' ? { showLeafIcon: false } : undefined}
            switcherIcon={mode === 'group' ? <CaretDownFilled className="!text-[12px] text-[var(--color-text-3)]" /> : undefined}
            checkable={mode === 'group'}
            selectable={false}
            checkStrictly={mode === 'group'}
            expandedKeys={leftExpandedKeys}
            onExpand={(keys) => onExpandedKeysChange(keys)}
            checkedKeys={mode === 'group' ? { checked: selectedKeys, halfChecked: [] } : undefined}
            treeData={processedTreeData}
            disabled={disabled || loading}
            onCheck={mode === 'group' ? handleCheck : undefined}
          />
        </div>
      )}
    </div>
  );
};

export default TransferLeftTree;
