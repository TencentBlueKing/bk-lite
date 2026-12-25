import React, { useState, useMemo, useCallback, useEffect, useRef } from 'react';
import { Transfer, Spin } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import { useTranslation } from '@/utils/i18n';
import PermissionModal from './permissionModal';
import TransferLeftTree from './TransferLeftTree';
import TransferRightTree from './TransferRightTree';
import {
  flattenRoleData,
  filterTreeData,
  getAllKeys,
  resolveLeftExpandedKeys,
  filterTreeNode,
  getSearchExpandedKeys,
  getAllLeafNodes,
  type FlattenedRole
} from '@/app/system-manager/utils/roleTreeUtils';

const areKeysEqual = (left: React.Key[], right: React.Key[]) => {
  if (left.length !== right.length) {
    return false;
  }

  return left.every((key, index) => String(key) === String(right[index]));
};

interface TreeTransferProps {
  treeData: TreeDataNode[];
  selectedKeys: React.Key[];
  personalRoleIds?: React.Key[];
  groupRules?: { [key: string]: { [app: string]: number } };
  onChange: (newKeys: React.Key[]) => void;
  onChangeRule?: (newKey: number, newRules: { [app: string]: number }) => void;
  mode?: 'group' | 'role';
  disabled?: boolean;
  loading?: boolean;
  forceOrganizationRole?: boolean;
  organizationRoleIds?: React.Key[];
  organizationRoleSourceMap?: Record<string, string>;
  enableSubGroupSelect?: boolean;
  inheritedRoleIds?: React.Key[];
  inheritedRoleSourceMap?: Record<string, string>;
  titles?: React.ReactNode[];
  targetContent?: React.ReactNode;
  treeHeight?: number;
  /** 占满父级剩余高度，列表内部滚动，不把外层撑出滚动条。 */
  fillHeight?: boolean;
  searchInHeader?: boolean;
  defaultExpandAll?: boolean;
}

export { flattenRoleData };

const RoleTransfer: React.FC<TreeTransferProps> = ({
  treeData,
  selectedKeys,
  personalRoleIds = [],
  groupRules = {},
  onChange,
  onChangeRule,
  mode = 'role',
  disabled = false,
  loading = false,
  forceOrganizationRole = false,
  organizationRoleIds = [],
  organizationRoleSourceMap = {},
  enableSubGroupSelect = false,
  inheritedRoleIds = [],
  inheritedRoleSourceMap = {},
  titles,
  targetContent,
  treeHeight,
  fillHeight = false,
  searchInHeader = false,
  defaultExpandAll = false,
}) => {
  const { t } = useTranslation();
  const [isPermissionModalVisible, setIsPermissionModalVisible] = useState<boolean>(false);
  const [currentNode, setCurrentNode] = useState<TreeDataNode | null>(null);
  const [currentRules, setCurrentRules] = useState<{ [app: string]: number }>({});
  const [leftSearchValue, setLeftSearchValue] = useState<string>('');
  const [leftSearchDraft, setLeftSearchDraft] = useState<string>('');
  const [rightSearchValue, setRightSearchValue] = useState<string>('');
  const [leftExpandedKeys, setLeftExpandedKeys] = useState<React.Key[]>([]);
  const [rightExpandedKeys, setRightExpandedKeys] = useState<React.Key[]>([]);
  const selectedKeysRef = useRef(selectedKeys);
  selectedKeysRef.current = selectedKeys;
  const leftExpandedKeysRef = useRef(leftExpandedKeys);
  leftExpandedKeysRef.current = leftExpandedKeys;
  const keysBeforeSearchRef = useRef<React.Key[] | null>(null);
  const userHasExpandedRef = useRef(false);

  const handleSubGroupToggle = useCallback((node: TreeDataNode, includeAll: boolean) => {
    if (disabled || loading || node.disabled) return;

    const enabledSubtreeKeys = (root: TreeDataNode): React.Key[] => {
      const nested = (root.children ?? []).flatMap((child) => enabledSubtreeKeys(child));
      return root.disabled ? nested : [root.key, ...nested];
    };
    const subtreeKeys = enabledSubtreeKeys(node);
    let newSelectedKeys: React.Key[] = [...selectedKeys];

    if (includeAll) {
      const idsToAdd = subtreeKeys.filter(id => !newSelectedKeys.some((key) => String(key) === String(id)));
      newSelectedKeys = [...newSelectedKeys, ...idsToAdd];
    } else {
      newSelectedKeys = newSelectedKeys.filter(id => !subtreeKeys.some((key) => String(key) === String(id)));
    }

    onChange(newSelectedKeys);
  }, [selectedKeys, onChange, disabled, loading]);

  const leftTreeData = useMemo(() => {
    if (!leftSearchValue) return treeData;

    return treeData
      .map(node => filterTreeNode(node, leftSearchValue, t))
      .filter(Boolean) as TreeDataNode[];
  }, [treeData, leftSearchValue, t]);

  useEffect(() => {
    const resolved = resolveLeftExpandedKeys({
      searchValue: leftSearchValue,
      mode,
      treeData,
      selectedKeys: selectedKeysRef.current,
      prevExpandedKeys: leftExpandedKeysRef.current,
      keysBeforeSearch: keysBeforeSearchRef.current,
      userHasExpanded: userHasExpandedRef.current,
      defaultExpandAll,
      t,
    });
    keysBeforeSearchRef.current = resolved.keysBeforeSearch;
    setLeftExpandedKeys((prevKeys) => (
      areKeysEqual(prevKeys, resolved.expandedKeys) ? prevKeys : resolved.expandedKeys
    ));
    // selectedKeys 不进 deps：勾选 / 「全部子组织」不得按祖先重开已收起的长列表。
    // 编辑态由 loading 卸挂保证首次挂载已带真实选中项；此处读 selectedKeysRef。
  }, [leftSearchValue, treeData, mode, defaultExpandAll, t]);

  const filteredRightData = useMemo(() => {
    const allRightKeys = [...new Map([...selectedKeys, ...inheritedRoleIds].map((key) => [String(key), key])).values()]
      .filter((key): key is Exclude<React.Key, symbol> => typeof key !== 'symbol');
    let filtered = filterTreeData(treeData, allRightKeys);

    if (rightSearchValue) {
      filtered = filtered
        .map(node => filterTreeNode(node, rightSearchValue, t))
        .filter(Boolean) as TreeDataNode[];
    }

    return filtered;
  }, [treeData, selectedKeys, inheritedRoleIds, rightSearchValue, t]);

  useEffect(() => {
    const nextExpandedKeys = rightSearchValue
      ? getSearchExpandedKeys(filteredRightData, rightSearchValue, t)
      : getAllKeys(filteredRightData);

    setRightExpandedKeys((prevKeys) => (areKeysEqual(prevKeys, nextExpandedKeys) ? prevKeys : nextExpandedKeys));
  }, [rightSearchValue, filteredRightData, t]);

  const flattenedRoleData = useMemo(() => flattenRoleData(leftTreeData), [leftTreeData]);

  const handlePermissionSetting = useCallback((node: TreeDataNode, e: React.MouseEvent) => {
    e.stopPropagation();
    setCurrentNode(node);
    const nodeKey = node.key as number;
    const rules = groupRules[nodeKey] || {};
    setCurrentRules(rules);
    setIsPermissionModalVisible(true);
  }, [groupRules]);

  const handlePermissionOk = useCallback((values: { permissions?: Array<{ app: string; permission: number }> }) => {
    if (!currentNode || !onChangeRule) return;

    const appPermissionMap: { [app: string]: number } = {};
    values?.permissions?.forEach((permission) => {
      if (permission.permission !== 0) {
        appPermissionMap[permission.app] = permission.permission;
      }
    });

    const nodeKey = currentNode.key as number;
    onChangeRule(nodeKey, appPermissionMap);
    setIsPermissionModalVisible(false);
  }, [currentNode, onChangeRule]);

  const transferDataSource = useMemo((): FlattenedRole[] => {
    if (mode === 'group') {
      return getAllLeafNodes(treeData);
    }
    return flattenedRoleData;
  }, [treeData, mode, flattenedRoleData]);

  return (
    <>
      <Spin
        spinning={loading}
        wrapperClassName={fillHeight ? 'flex h-full min-h-0 flex-1 flex-col overflow-hidden [&_.ant-spin-container]:flex [&_.ant-spin-container]:h-full [&_.ant-spin-container]:min-h-0 [&_.ant-spin-container]:flex-1 [&_.ant-spin-container]:flex-col [&_.ant-spin-container]:overflow-hidden' : undefined}
      >
        <Transfer
          oneWay
          dataSource={transferDataSource}
          targetKeys={selectedKeys.map((key) => String(key))}
          titles={searchInHeader ? [
            <KeywordSearch
              key="header-search"
              size="small"
              placeholder={mode === 'group' ? t('system.role.searchAvailableOrganizations') : t('system.role.searchAvailableRoles')}
              aria-label={mode === 'group' ? t('system.role.searchAvailableOrganizations') : t('system.role.searchAvailableRoles')}
              value={leftSearchDraft}
              allowClear
              className="w-full"
              onMouseDown={(event) => event.stopPropagation()}
              onChange={(event) => setLeftSearchDraft(event.target.value)}
              onSearch={(value) => {
                setLeftSearchDraft(value);
                setLeftSearchValue(value.trim());
              }}
            />,
            titles?.[1],
          ] : titles}
          className={`tree-transfer${fillHeight ? ' h-full min-h-0 flex-1 overflow-hidden [&_.ant-transfer-list]:!flex [&_.ant-transfer-list]:!h-full [&_.ant-transfer-list]:!min-h-0 [&_.ant-transfer-list]:!flex-col [&_.ant-transfer-list]:overflow-hidden [&_.ant-transfer-list-body]:!min-h-0 [&_.ant-transfer-list-body]:!flex-1 [&_.ant-transfer-list-body]:!overflow-hidden [&_.ant-transfer-list-body-customize-wrapper]:flex [&_.ant-transfer-list-body-customize-wrapper]:h-full [&_.ant-transfer-list-body-customize-wrapper]:min-h-0 [&_.ant-transfer-list-body-customize-wrapper]:flex-1 [&_.ant-transfer-list-body-customize-wrapper]:flex-col [&_.ant-transfer-list-body-customize-wrapper]:overflow-hidden' : ''}${targetContent ? ' [&_.ant-transfer-list-header-selected]:hidden' : ''}${searchInHeader ? ' [&_.ant-transfer-list-header]:!h-auto [&_.ant-transfer-list-header]:!px-3 [&_.ant-transfer-list-header]:!py-3 [&_.ant-transfer-list-header-title]:min-w-0 [&_.ant-transfer-list-header-title]:flex-1 [&_.ant-transfer-list-header-title]:!overflow-visible [&_.ant-transfer-list-header-title]:!whitespace-normal' : ''}`}
          render={(item) => item.title}
          showSelectAll={false}
          disabled={disabled || loading}
          onChange={(nextTargetKeys) => {
            if (!disabled && !loading) {
              onChange(nextTargetKeys);
            }
          }}
        >
          {({ direction }) => {
            if (direction === 'left') {
              const leftTreePersonalRoleIds = forceOrganizationRole ? selectedKeys : personalRoleIds;
              const leftTreeOrganizationRoleIds = forceOrganizationRole ? inheritedRoleIds : organizationRoleIds;

              return (
                <TransferLeftTree
                  treeData={leftTreeData}
                  selectedKeys={selectedKeys}
                  personalRoleIds={leftTreePersonalRoleIds}
                  organizationRoleIds={leftTreeOrganizationRoleIds}
                  leftSearchValue={leftSearchValue}
                  leftExpandedKeys={leftExpandedKeys}
                  disabled={disabled}
                  loading={loading}
                  mode={mode}
                  enableSubGroupSelect={enableSubGroupSelect}
                  t={t}
                  onSearchChange={setLeftSearchValue}
                  onExpandedKeysChange={(keys) => {
                    userHasExpandedRef.current = true;
                    setLeftExpandedKeys(keys);
                  }}
                  onChange={onChange}
                  onSubGroupToggle={handleSubGroupToggle}
                  treeHeight={treeHeight}
                  fillHeight={fillHeight}
                  showSearch={!searchInHeader}
                />
              );
            } else if (direction === 'right') {
              if (targetContent) {
                return targetContent;
              }
              return (
                <TransferRightTree
                  treeData={treeData}
                  filteredRightData={filteredRightData}
                  selectedKeys={selectedKeys}
                  personalRoleIds={personalRoleIds}
                  organizationRoleIds={organizationRoleIds}
                  organizationRoleSourceMap={organizationRoleSourceMap}
                  inheritedRoleIds={inheritedRoleIds}
                  inheritedRoleSourceMap={inheritedRoleSourceMap}
                  rightSearchValue={rightSearchValue}
                  rightExpandedKeys={rightExpandedKeys}
                  disabled={disabled}
                  loading={loading}
                  mode={mode}
                  forceOrganizationRole={forceOrganizationRole}
                  t={t}
                  onSearchChange={setRightSearchValue}
                  onExpandedKeysChange={setRightExpandedKeys}
                  onChange={onChange}
                  onPermissionSetting={onChangeRule ? handlePermissionSetting : undefined}
                />
              );
            }
          }}
        </Transfer>
      </Spin>
      {currentNode && (
        <PermissionModal
          visible={isPermissionModalVisible}
          rules={currentRules}
          node={currentNode}
          onOk={handlePermissionOk}
          onCancel={() => setIsPermissionModalVisible(false)}
        />
      )}
    </>
  );
};

export default RoleTransfer;
