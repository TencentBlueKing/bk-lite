'use client';

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { Button, ConfigProvider, Dropdown, Modal, Skeleton, Tooltip, message } from 'antd';
import type { TableRowSelection } from 'antd/es/table/interface';
import { CaretDownOutlined, CaretRightOutlined, DownOutlined, PlusOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import CompactEmptyState from '@/components/compact-empty-state';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';

import type {
  PermissionRuleProps,
  PermissionsState,
  ProviderPermissionConfig,
  PermissionConfig,
  DataPermission,
} from '@/app/system-manager/types/permission';

import {
  useModuleConfig,
  usePermissionData,
  buildInitialPermissions,
} from '@/app/system-manager/hooks/usePermissionData';
import {
  findPermissionInTree,
  getNestedValue,
  hasSubModules,
  deepClone,
  listPermissionLeaves,
  buildPermissionCatalog,
  listCatalogLeaves,
  setNestedPermissionConfig,
  type PermissionCatalogNode,
  type PermissionLeaf,
} from '@/app/system-manager/utils/permissionTreeUtils';
import {
  configFromGrants,
  grantSignature,
  grantsFromConfig,
  nextGrantKey,
  grantAddsPermission,
  instancePermission,
  retargetGrants,
  setGrantsPermission,
  specificGrantKeepsHigherPermission,
  upsertGrant,
  type ResourceGrant,
} from '@/app/system-manager/utils/grantEditor';
import { buildModuleTree } from '@/app/system-manager/constants/application';
import { formatGrantScopeCell, grantObjectKind, localizeOpsPilotCatalog, moduleDisplayNames } from '@/app/system-manager/utils/ruleRange';
import GrantDialog from './permission/grantDialog';
import GrantResourceDetail, { GrantResourcePreview, GrantScopeLink } from './permission/grantResourceDetail';
import { PERMISSION_STATIC_OVERLAY_Z_INDEX } from '@/app/system-manager/utils/permissionOverlay';

const EMPTY_PERMISSION_VALUE: PermissionsState = {};

function leafKey(leaf: PermissionLeaf): string {
  return `${leaf.module}:${leaf.subModule || ''}`;
}

function mixedGrantPermissionLabel(
  grant: ResourceGrant,
  t: (key: string, fallback?: string, values?: Record<string, string>) => string,
): string {
  if (grant.scope !== 'specific') {
    return grant.permission === 'operate'
      ? t('system.permission.viewAndOperate')
      : t('system.permission.viewOnly');
  }
  let view = 0;
  let operate = 0;
  grant.instances.forEach((row) => {
    if (instancePermission(row, grant.permission) === 'operate') {
      operate += 1;
    } else {
      view += 1;
    }
  });
  if (view > 0 && operate > 0) {
    return t('system.permission.mixedGrantSummary', '仅查看 {view}，可操作 {operate}', {
      view: String(view),
      operate: String(operate),
    });
  }
  return operate > 0
    ? t('system.permission.viewAndOperate')
    : t('system.permission.viewOnly');
}

function readConfig(source: PermissionsState, leaf: PermissionLeaf): PermissionConfig | undefined {
  if (leaf.module === 'task' && leaf.path?.length) {
    const value = getNestedValue(source, leaf.path);
    return value && typeof value === 'object' && typeof (value as PermissionConfig).type !== 'undefined'
      ? (value as PermissionConfig)
      : undefined;
  }
  const modulePermission = source[leaf.module];
  if (!modulePermission) {
    return undefined;
  }
  if (leaf.subModule && hasSubModules(modulePermission)) {
    return findPermissionInTree(modulePermission as ProviderPermissionConfig, leaf.subModule);
  }
  return modulePermission as PermissionConfig;
}

function writeLeaf(source: PermissionsState, leaf: PermissionLeaf, nextConfig: PermissionConfig): PermissionsState {
  const next = { ...source };
  if (leaf.module === 'task' && leaf.path && leaf.path.length > 1) {
    const cloned = deepClone(source.task || {}) as Record<string, unknown>;
    let current: Record<string, unknown> = cloned;
    for (let index = 1; index < leaf.path.length - 1; index += 1) {
      const key = leaf.path[index];
      const child = current[key];
      const nextChild = child && typeof child === 'object' ? { ...(child as Record<string, unknown>) } : {};
      current[key] = nextChild;
      current = nextChild;
    }
    current[leaf.path[leaf.path.length - 1]] = nextConfig;
    next.task = cloned as ProviderPermissionConfig;
    return next;
  }
  const modulePermission = source[leaf.module];
  if (leaf.subModule && modulePermission && hasSubModules(modulePermission)) {
    const cloned = deepClone(modulePermission) as ProviderPermissionConfig;
    if (setNestedPermissionConfig(cloned, leaf.subModule, nextConfig)) {
      next[leaf.module] = cloned;
    }
    return next;
  }
  next[leaf.module] = nextConfig;
  return next;
}

function emptyConfig(current?: PermissionConfig): PermissionConfig {
  return {
    type: current?.type || 'specific',
    allEnabled: false,
    allPermissions: { view: false, operate: false },
    specificData: [],
    conditionData: [],
  };
}

function hydrateGrants(source: PermissionsState, leaves: PermissionLeaf[]): Record<string, ResourceGrant[]> {
  const next: Record<string, ResourceGrant[]> = {};
  leaves.forEach((leaf) => {
    const grants = grantsFromConfig(readConfig(source, leaf));
    if (grants.length > 0) {
      next[leafKey(leaf)] = grants;
    }
  });
  return next;
}

function grantListsSignature(lists: Record<string, ResourceGrant[]>): string {
  return Object.keys(lists).sort().map((key) => (
    `${key}:${grantSignature(lists[key] || [])}`
  )).join('|');
}

export const PermissionSectionHeading: React.FC = () => {
  const { t } = useTranslation();
  const hint = t('system.permission.unaddedTypeHint', '同一资源有多条授权时，按最高权限生效。');
  return (
    <div className="flex min-w-0 items-center gap-1 text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)]">
      <span>{t('system.permission.dataPermissionSection', '数据权限配置')}</span>
      <Tooltip title={hint}>
        <span
          className="inline-flex cursor-help text-[13px] font-normal text-[var(--color-text-3)]"
          aria-label={hint}
        >
          <QuestionCircleOutlined />
        </span>
      </Tooltip>
    </div>
  );
};

const PermissionRule: React.FC<PermissionRuleProps> = ({
  value = EMPTY_PERMISSION_VALUE,
  modules = [],
  moduleConfigs,
  onChange,
  formGroupId,
  formGroupName,
  clientId: clientIdProp,
  preview = false,
}) => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const clientId = clientIdProp ?? (searchParams ? searchParams.get('clientId') : null);
  const {
    moduleConfig,
    moduleTree,
    moduleConfigLoading,
    fetchModuleConfig,
  } = useModuleConfig(clientId, clientId === 'cmdb' && formGroupId ? undefined : moduleConfigs, formGroupId);

  const [permissions, setPermissions] = useState<PermissionsState>(() => {
    const hasValue = value && Object.keys(value).length > 0;
    return buildInitialPermissions({ moduleList: modules, hasValue, value, moduleTree });
  });
  const permissionsRef = useRef(permissions);
  permissionsRef.current = permissions;
  const [grantLists, setGrantLists] = useState<Record<string, ResourceGrant[]>>({});
  const grantListsRef = useRef(grantLists);
  grantListsRef.current = grantLists;
  const [addedKeys, setAddedKeys] = useState<Set<string>>(() => new Set());
  const addedRef = useRef(addedKeys);
  addedRef.current = addedKeys;
  const [selectedKey, setSelectedKey] = useState('');
  const selectedRef = useRef(selectedKey);
  selectedRef.current = selectedKey;
  const [grantEdit, setGrantEdit] = useState<{ leaf: PermissionLeaf | null; grant: ResourceGrant; adding: boolean } | null>(null);
  const [grantDetail, setGrantDetail] = useState<{ grant: ResourceGrant; module?: string; subModule?: string; typeLabel?: string } | null>(null);
  const [collapsedGroupKeys, setCollapsedGroupKeys] = useState<Set<string>>(() => new Set());
  const [batchKeys, setBatchKeys] = useState<Set<string>>(() => new Set());

  const onRowsLoadedRef = useRef<(module: string, subModule: string | undefined, rows: DataPermission[]) => void>(() => undefined);
  const handleRowsLoaded = useCallback((
    module: string,
    subModule: string | undefined,
    rows: DataPermission[],
  ) => {
    onRowsLoadedRef.current(module, subModule, rows);
  }, []);

  const {
    loading,
    loadError,
    moduleData,
    pagination,
    loadSpecificData,
    handleTableChange,
    resetQueries,
  } = usePermissionData(clientId, permissions, formGroupId, handleRowsLoaded);
  const groupRef = useRef(formGroupId);

  useEffect(() => {
    if (preview || (moduleConfigs !== undefined && !(clientId === 'cmdb' && formGroupId))) {
      return;
    }
    if (modules.length > 0 && moduleConfig.length === 0) {
      fetchModuleConfig();
    }
  }, [moduleConfig.length, moduleConfigs, modules, fetchModuleConfig, preview, clientId, formGroupId]);

  const leaves = useMemo(
    () => listPermissionLeaves(modules, moduleTree),
    [modules, moduleTree],
  );

  useEffect(() => {
    if (moduleConfig.length === 0 || modules.length === 0 || leaves.length === 0) {
      return;
    }
    const hasValue = value && Object.keys(value).length > 0;
    const nextPermissions = buildInitialPermissions({ moduleList: modules, hasValue, value, moduleTree });
    setPermissions(nextPermissions);
    permissionsRef.current = nextPermissions;
    const nextLists = hydrateGrants(nextPermissions, leaves);
    const nextListsKey = grantListsSignature(nextLists);
    const currentListsKey = grantListsSignature(grantListsRef.current);
    let nextAdded = addedRef.current;
    if (nextListsKey !== currentListsKey) {
      grantListsRef.current = nextLists;
      setGrantLists(nextLists);
      nextAdded = new Set(Object.keys(nextLists));
    }
    if (nextAdded !== addedRef.current) {
      addedRef.current = nextAdded;
      setAddedKeys(nextAdded);
    }
    if (nextAdded.size === 0) {
      setCollapsedGroupKeys(new Set());
    }
    if (!selectedRef.current || !nextAdded.has(selectedRef.current)) {
      const nextLeaf = leaves.find((item) => nextAdded.has(leafKey(item)));
      const nextKey = nextLeaf ? leafKey(nextLeaf) : '';
      selectedRef.current = nextKey;
      setSelectedKey(nextKey);
    }
  }, [leaves, moduleConfig.length, modules.length, moduleTree, preview, value]);

  useEffect(() => {
    if (groupRef.current === formGroupId) {
      return;
    }
    groupRef.current = formGroupId;
    resetQueries();
    setGrantEdit(null);
  }, [formGroupId, resetQueries]);

  const commitGrants = useCallback((leaf: PermissionLeaf, grants: ResourceGrant[], notify = true) => {
    const key = leafKey(leaf);
    const current = readConfig(permissionsRef.current, leaf);
    const config = configFromGrants(current ?? emptyConfig(), grants);
    const normalized = grantsFromConfig(config);
    if (normalized.length === 0) {
      const nextAdded = new Set(addedRef.current);
      nextAdded.delete(key);
      addedRef.current = nextAdded;
      setAddedKeys(nextAdded);
    }
    const nextLists = { ...grantListsRef.current, [key]: normalized };
    grantListsRef.current = nextLists;
    setGrantLists(nextLists);
    const nextPermissions = writeLeaf(permissionsRef.current, leaf, config);
    permissionsRef.current = nextPermissions;
    setPermissions(nextPermissions);
    if (!preview && notify) {
      onChange?.(nextPermissions);
    }
  }, [onChange, preview]);

  useEffect(() => {
    onRowsLoadedRef.current = (module, subModule, rows) => {
      const leaf = leaves.find((item) => item.module === module && (item.subModule || '') === (subModule || ''));
      if (!leaf) {
        return;
      }
      const key = leafKey(leaf);
      const current = grantListsRef.current[key];
      if (!current?.length) {
        return;
      }
      const pickerRows = rows.map((row) => ({ id: String(row.id), name: row.name, ip: row.ip }));
      let changed = false;
      const next = current.map((grant) => {
        if (grant.scope !== 'specific') {
          return grant;
        }
        const instances = retargetGrants(grant.instances, pickerRows);
        const same = instances.every((item, index) => (
          String(item.id) === String(grant.instances[index]?.id) && item.name === grant.instances[index]?.name
        ));
        if (!same) {
          changed = true;
        }
        return { ...grant, instances };
      });
      if (changed) {
        commitGrants(leaf, next, false);
      }
    };
  }, [commitGrants, leaves]);

  const orderedCatalog = useMemo(() => {
    const catalog = modules.map((module) => moduleTree[module] || { name: module, display_name: module });
    if (clientId === 'opspilot') {
      return buildPermissionCatalog(modules, buildModuleTree(localizeOpsPilotCatalog(catalog, t)));
    }
    const labels = moduleDisplayNames(catalog, { app: clientId || undefined, t });
    const built = buildPermissionCatalog(modules, moduleTree).map((node) => ({
      ...node,
      title: labels[node.module] || node.title,
    }));
    if (clientId !== 'cmdb') {
      return built;
    }
    return [...built].sort((left, right) => {
      const rank = (module: string) => {
        const kind = grantObjectKind(module);
        if (kind === 'instance') return 0;
        if (kind === 'model') return 1;
        if (kind === 'task') return 2;
        return 3;
      };
      return rank(left.module) - rank(right.module);
    });
  }, [clientId, moduleTree, modules, t]);
  const orderedLeaves = useMemo(() => listCatalogLeaves(orderedCatalog), [orderedCatalog]);
  const orderedLeavesRef = useRef(orderedLeaves);
  orderedLeavesRef.current = orderedLeaves;
  const addedTypeLabels = useMemo(() => {
    const labels: Record<string, { objectType: string; resourceName: string; short: string; full: string }> = {};
    const walk = (node: PermissionCatalogNode, parents: string[]) => {
      if (node.leaf) {
        const objectType = parents[0] || '';
        const resourceName = node.title;
        labels[leafKey(node.leaf)] = {
          objectType,
          resourceName,
          short: objectType ? `${objectType} · ${resourceName}` : resourceName,
          full: [...parents, node.title].join(' · '),
        };
        return;
      }
      node.children.forEach((child) => walk(child, [...parents, node.title]));
    };
    orderedCatalog.forEach((node) => walk(node, []));
    return labels;
  }, [orderedCatalog]);
  const addedLeaves = orderedLeaves.filter((leaf) => addedRef.current.has(leafKey(leaf)) || addedKeys.has(leafKey(leaf)));
  const addedGroups = orderedCatalog
    .map((category) => ({
      module: category.module,
      title: category.title,
      leaves: addedLeaves.filter((leaf) => leaf.module === category.module),
    }))
    .filter((group) => group.leaves.length > 0);
  const catalogHasGroups = orderedCatalog.some((node) => node.children.length > 0);
  const showGroupHeaders = catalogHasGroups && addedGroups.length > 1;
  const singleGroupTitle = catalogHasGroups && addedGroups.length === 1 ? addedGroups[0] : null;

  const addLeaf = (leaf: PermissionLeaf) => {
    const key = leafKey(leaf);
    const nextAdded = new Set(addedRef.current);
    nextAdded.add(key);
    addedRef.current = nextAdded;
    setAddedKeys(nextAdded);
  };

  const applyRemoveLeaf = (leaf: PermissionLeaf) => {
    const key = leafKey(leaf);
    const ordered = leaves.filter((item) => addedRef.current.has(leafKey(item)));
    const removedIndex = ordered.findIndex((item) => leafKey(item) === key);
    const nextAdded = new Set(addedRef.current);
    nextAdded.delete(key);
    addedRef.current = nextAdded;
    setAddedKeys(nextAdded);
    const nextLists = { ...grantListsRef.current };
    delete nextLists[key];
    grantListsRef.current = nextLists;
    setGrantLists(nextLists);
    const nextPermissions = writeLeaf(permissionsRef.current, leaf, emptyConfig(readConfig(permissionsRef.current, leaf)));
    permissionsRef.current = nextPermissions;
    setPermissions(nextPermissions);
    if (!preview) {
      onChange?.(nextPermissions);
    }
    setBatchKeys((current) => {
      const next = new Set(current);
      next.delete(key);
      return next;
    });
    if (selectedRef.current === key) {
      const nextLeaf = ordered[removedIndex + 1] || ordered[removedIndex - 1] || null;
      const nextKey = nextLeaf && nextAdded.has(leafKey(nextLeaf)) ? leafKey(nextLeaf) : '';
      selectedRef.current = nextKey;
      setSelectedKey(nextKey);
    }
  };

  const removeLeaf = (leaf: PermissionLeaf) => {
    const key = leafKey(leaf);
    const grants = grantListsRef.current[key] || [];
    if (grants.length === 0) {
      applyRemoveLeaf(leaf);
      return;
    }
    const typeLabel = addedTypeLabels[key] || { short: leaf.label, full: leaf.label };
    Modal.confirm({
      title: t('system.permission.removeTypeTitle', '确认移除「{name}」？', { name: typeLabel.short }),
      content: t(
        'system.permission.removeTypeHint',
        '该类型下的 {count} 条授权范围将一并移除，保存规则后生效。',
        { count: String(grants.length) },
      ),
      okText: t('system.permission.removeType'),
      okButtonProps: { danger: true },
      cancelText: t('common.cancel'),
      centered: true,
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: () => applyRemoveLeaf(leaf),
    });
  };

  const openGrant = (leaf: PermissionLeaf | null, grant: ResourceGrant, adding = false) => {
    if (preview) {
      return;
    }
    setGrantEdit({ leaf, grant, adding });
    if (leaf) {
      void loadSpecificData(leaf.module, leaf.subModule);
    }
  };

  const startAddGrant = () => {
    openGrant(orderedCatalog.length === 1 ? orderedCatalog[0].leaf ?? null : null, {
      key: nextGrantKey(),
      scope: 'all',
      permission: 'view',
      instances: [],
    }, true);
  };

  const applyExistingGrantPermission = (leaf: PermissionLeaf, permission: ResourceGrant['permission']) => {
    const key = leafKey(leaf);
    commitGrants(leaf, setGrantsPermission(grantListsRef.current[key] || [], permission));
  };

  const dataKey = grantEdit?.leaf
    ? (grantEdit.leaf.subModule ? `${grantEdit.leaf.module}_${grantEdit.leaf.subModule}` : grantEdit.leaf.module)
    : '';

  if (moduleConfigLoading && !preview) {
    return (
      <div className="permission-rule-skeleton">
        <Skeleton.Button active size="large" style={{ width: 120, marginRight: 16 }} />
        <Skeleton.Button active size="large" style={{ width: 100, marginRight: 16 }} />
        <Skeleton.Button active size="large" style={{ width: 140 }} />
        <div className="mt-6">
          <Skeleton active paragraph={{ rows: 8 }} />
        </div>
      </div>
    );
  }

  if (modules.length === 0) {
    return <div>{t('system.permission.noAvailableModules')}</div>;
  }

  const selectedBatchLeaves = addedLeaves.filter((leaf) => batchKeys.has(leafKey(leaf)));
  const applyBatchAll = (permission: ResourceGrant['permission']) => {
    const run = () => {
      selectedBatchLeaves.forEach((leaf) => applyExistingGrantPermission(leaf, permission));
      setBatchKeys(new Set());
    };
    Modal.confirm({
      title: permission === 'view'
        ? t('system.permission.batchExistingViewTitle', '将已配置授权设为仅查看？')
        : t('system.permission.batchExistingOperateTitle', '将已配置授权设为可操作？'),
      content: permission === 'operate'
        ? t(
          'system.permission.batchExistingOperateConfirm',
          '将所选 {count} 个资源类型里已经配置的授权设为可操作，授权范围保持不变。',
          { count: String(selectedBatchLeaves.length) },
        )
        : t(
          'system.permission.batchExistingViewConfirm',
          '将所选 {count} 个资源类型里已经配置的授权设为仅查看，授权范围保持不变。',
          { count: String(selectedBatchLeaves.length) },
        ),
      okText: t('system.permission.batchApply', '确定'),
      cancelText: t('common.cancel'),
      centered: true,
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: run,
    });
  };
  const applyBatchRemove = () => {
    const run = () => {
      selectedBatchLeaves.forEach((leaf) => applyRemoveLeaf(leaf));
      setBatchKeys(new Set());
    };
    Modal.confirm({
      title: t('system.permission.batchRemoveTitle', '移除所选资源类型？'),
      content: t(
        'system.permission.batchRemoveHint',
        '将移除所选 {count} 个资源类型及其全部授权记录。',
        { count: String(selectedBatchLeaves.length) },
      ),
      okText: t('system.permission.batchRemoveOk', '移除'),
      okButtonProps: { danger: true },
      cancelText: t('common.cancel'),
      centered: true,
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: run,
    });
  };
  const applyClearAll = () => {
    const leavesToClear = [...addedLeaves];
    const run = () => {
      leavesToClear.forEach((leaf) => applyRemoveLeaf(leaf));
      setBatchKeys(new Set());
    };
    Modal.confirm({
      title: t('system.permission.clearAddedTitle', '清空全部授权？'),
      content: t(
        'system.permission.clearAddedHint',
        '将移除已添加的 {count} 个资源类型及其全部授权记录，保存规则后生效。',
        { count: String(leavesToClear.length) },
      ),
      okText: t('system.permission.clearAdded', '清空'),
      okButtonProps: { danger: true, autoInsertSpace: false },
      cancelText: t('common.cancel'),
      centered: true,
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: run,
    });
  };

  const addGrantEntry = preview ? null : (
    <Button htmlType="button" type="primary" icon={<PlusOutlined />} aria-label={t('system.permission.addGrant', '添加授权')} onClick={() => startAddGrant()}>
      {t('system.permission.addGrant', '添加授权')}
    </Button>
  );
  return (
    <ConfigProvider componentDisabled={false}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <PermissionSectionHeading />
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {showGroupHeaders ? (
              <Button
                type="link"
                className="px-0"
                onClick={() => {
                  const allCollapsed = addedGroups.every((group) => collapsedGroupKeys.has(group.module));
                  setCollapsedGroupKeys(allCollapsed
                    ? new Set()
                    : new Set(addedGroups.map((group) => group.module)));
                }}
              >
                {addedGroups.every((group) => collapsedGroupKeys.has(group.module))
                  ? t('system.permission.expandAllGroups', '全部展开')
                  : t('system.permission.collapseAll', '全部收起')}
              </Button>
            ) : null}
            {!preview && addedLeaves.length > 0 ? (
              <Button type="link" className="px-0" htmlType="button" autoInsertSpace={false} onClick={applyClearAll}>
                {t('system.permission.clearAdded', '清空')}
              </Button>
            ) : null}
            {!preview ? (
              <Dropdown
                disabled={batchKeys.size === 0}
                menu={{
                  items: [
                    { key: 'view', label: t('system.permission.batchAllViewMenu', '全部仅查看') },
                    { key: 'operate', label: t('system.permission.batchAllOperateMenu', '全部可操作') },
                    { key: 'remove', label: t('system.permission.removeType', '移除'), danger: true },
                  ],
                  onClick: ({ key }) => {
                    if (key === 'remove') {
                      applyBatchRemove();
                      return;
                    }
                    applyBatchAll(key === 'operate' ? 'operate' : 'view');
                  },
                }}
              >
                <Button
                  disabled={batchKeys.size === 0}
                  icon={<DownOutlined />}
                  iconPosition="end"
                >
                  {batchKeys.size > 0
                    ? t('system.permission.batchSetCount', '批量操作({count})', { count: String(batchKeys.size) })
                    : t('system.permission.batchSet')}
                </Button>
              </Dropdown>
            ) : null}
            {addGrantEntry}
          </div>
        </div>
        {addedLeaves.length === 0 && addGrantEntry ? (
          <div className="flex min-h-[200px] items-center justify-center py-8">
            <CompactEmptyState description={t('system.permission.noResourceType', '暂未添加授权')} />
          </div>
        ) : null}
        {addedGroups.length > 0 ? (
        <div className={showGroupHeaders ? 'flex flex-col gap-4' : 'flex flex-col gap-2'}>
        {singleGroupTitle ? (
          <div className="flex items-center gap-2 text-[13px] text-[var(--color-text-1)]">
            <span>{singleGroupTitle.title}</span>
          </div>
        ) : null}
        {addedGroups.map((group) => {
          const groupOpen = !showGroupHeaders || !collapsedGroupKeys.has(group.module);
          const groupKeys = group.leaves.map((leaf) => leafKey(leaf));
          return (
            <div key={group.module} className="flex flex-col gap-2">
              {showGroupHeaders ? (
                <div className="flex min-h-8 items-center gap-2">
                  <button
                    type="button"
                    aria-expanded={groupOpen}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-left"
                    onClick={() => {
                      setCollapsedGroupKeys((current) => {
                        const next = new Set(current);
                        if (next.has(group.module)) {
                          next.delete(group.module);
                        } else {
                          next.add(group.module);
                        }
                        return next;
                      });
                    }}
                  >
                    <span className="flex h-5 w-5 items-center justify-center text-[var(--color-text-3)]">
                      {groupOpen ? <CaretDownOutlined className="text-[14px]" /> : <CaretRightOutlined className="text-[14px]" />}
                    </span>
                    <span className="text-[13px] text-[var(--color-text-2)]">
                      {group.title}
                    </span>
                  </button>
                </div>
              ) : null}
              {groupOpen ? (() => {
                const rows = group.leaves.flatMap((leaf) => {
                  const key = leafKey(leaf);
                  const typeLabel = addedTypeLabels[key] || { objectType: '', resourceName: leaf.label, short: leaf.label, full: leaf.label };
                  const grants = grantLists[key] || [];
                  const grantRows = grants.length > 0 ? grants : [{
                    key: `${key}:empty`,
                    scope: 'specific' as const,
                    permission: 'view' as const,
                    instances: [],
                    empty: true,
                  }];
                  return grantRows.map((grant, index) => ({
                    ...grant,
                    leaf,
                    typeKey: key,
                    typeLabel,
                    firstOfType: index === 0,
                    rowSpan: index === 0 ? grantRows.length : 0,
                    scopeCell: 'empty' in grant && grant.empty
                      ? { label: t('system.permission.noGrantConfigured', '暂未配置授权'), names: [], count: 0, specific: false }
                      : formatGrantScopeCell(grant, leaf.module, t),
                  }));
                });
                return (
                  <CustomTable
                    rowKey={(row: { typeKey: string; key: string }) => `${row.typeKey}:${row.key}`}
                    size="small"
                    pagination={false}
                    dataSource={rows}
                    rowSelection={preview ? undefined : {
                      type: 'checkbox',
                      selectedRowKeys: rows
                        .filter((row) => batchKeys.has(row.typeKey))
                        .map((row) => `${row.typeKey}:${row.key}`),
                      onCell: (row: { rowSpan: number }) => ({ rowSpan: row.rowSpan }),
                      renderCell: (_checked, row: { rowSpan: number }, _index, originNode) => (
                        row.rowSpan === 0 ? null : originNode
                      ),
                      getTitleCheckboxProps: () => ({ 'aria-label': t('common.selectAll') }),
                      getCheckboxProps: ((row: { typeLabel: { short: string } }) => ({
                        'aria-label': `${t('common.select')} ${row.typeLabel.short}`,
                      })) as TableRowSelection['getCheckboxProps'],
                      onSelect: (row: { typeKey: string }, checked: boolean) => {
                        setBatchKeys((current) => {
                          const next = new Set(current);
                          if (checked) {
                            next.add(row.typeKey);
                          } else {
                            next.delete(row.typeKey);
                          }
                          return next;
                        });
                      },
                      onSelectAll: (checked: boolean) => {
                        setBatchKeys((current) => {
                          const next = new Set(current);
                          groupKeys.forEach((key) => {
                            if (checked) {
                              next.add(key);
                            } else {
                              next.delete(key);
                            }
                          });
                          return next;
                        });
                      },
                    }}
                    columns={[
                      {
                        title: t('system.permission.resourceTypeField', '资源类型'),
                        key: 'resourceType',
                        width: 120,
                        onCell: (row: { rowSpan: number }) => ({ rowSpan: row.rowSpan }),
                        render: (_: unknown, row: {
                          typeLabel: { resourceName: string; full: string; short: string };
                        }) => (
                          <EllipsisWithTooltip
                            text={row.typeLabel.resourceName}
                            tooltip={row.typeLabel.full}
                            className="block min-w-0 truncate text-[13px] text-[var(--color-text-1)]"
                          />
                        ),
                      },
                      {
                        title: t('system.permission.grantScope'),
                        key: 'scope',
                        width: 160,
                        render: (_: unknown, grant: ResourceGrant & {
                          empty?: boolean;
                          leaf: PermissionLeaf;
                          typeLabel: { short: string };
                          scopeCell: ReturnType<typeof formatGrantScopeCell>;
                        }) => {
                          if (grant.empty) {
                            return <span className="text-[var(--color-text-3)]">{grant.scopeCell.label}</span>;
                          }
                          const { scopeCell } = grant;
                          const openDetail = () => setGrantDetail({
                            grant,
                            module: grant.leaf.module,
                            subModule: grant.leaf.subModule,
                            typeLabel: grant.typeLabel.short,
                          });
                          return scopeCell.specific ? (
                            <GrantResourcePreview
                              module={grant.leaf.module}
                              instances={grant.instances}
                              permission={grant.permission}
                              label={scopeCell.label}
                              onOpen={openDetail}
                            />
                          ) : (
                            <GrantScopeLink label={scopeCell.label} onOpen={openDetail} />
                          );
                        },
                      },
                      {
                        title: t('system.permission.permissions'),
                        key: 'permission',
                        width: 160,
                        render: (_: unknown, grant: ResourceGrant & { empty?: boolean }) => (
                          grant.empty
                            ? '—'
                            : mixedGrantPermissionLabel(grant, t)
                        ),
                      },
                      ...(preview ? [] : [{
                        title: t('system.permission.actions'),
                        key: 'actions',
                        width: 160,
                        render: (_: unknown, grant: ResourceGrant & {
                          empty?: boolean;
                          leaf: PermissionLeaf;
                          typeKey: string;
                          typeLabel: { resourceName: string };
                        }) => (
                          <div className="flex gap-3">
                            {!grant.empty ? (
                              <Button type="link" className="px-0" onClick={() => openGrant(grant.leaf, grant)}>
                                {t('common.edit')}
                              </Button>
                            ) : null}
                            <Button
                              type="link"
                              className="px-0"
                              aria-label={`${grant.typeLabel.resourceName} ${t('system.permission.removeType')}`}
                              onClick={() => {
                                if (grant.empty) {
                                  removeLeaf(grant.leaf);
                                  return;
                                }
                                commitGrants(
                                  grant.leaf,
                                  (grantListsRef.current[grant.typeKey] || []).filter((item) => item.key !== grant.key),
                                );
                              }}
                            >
                              {t('system.permission.removeType')}
                            </Button>
                          </div>
                        ),
                      }]),
                    ]}
                  />
                );
              })() : null}
            </div>
          );
        })}
        </div>
        ) : null}
      </div>
      {grantEdit ? (
        <GrantDialog
          key={`${grantEdit.grant.key}:${formGroupId || ''}`}
          open
          title={grantEdit.adding
            ? t('system.permission.addGrantTitle', '添加授权')
            : t('system.permission.editGrantTitle', '编辑授权')}
          resourceType={grantEdit.leaf
            ? (addedTypeLabels[leafKey(grantEdit.leaf)] || { short: grantEdit.leaf.label }).short
            : undefined}
          module={grantEdit.leaf?.module}
          subModule={grantEdit.leaf?.subModule}
          clientId={clientId}
          formGroupId={formGroupId}
          grant={grantEdit.grant}
          loading={Boolean(loading[dataKey])}
          loadError={Boolean(loadError[dataKey])}
          rows={moduleData[dataKey] || []}
          pagination={pagination[dataKey] || { current: 1, pageSize: 10, total: 0 }}
          serverSearch={clientId === 'cmdb' || clientId === 'monitor' || clientId === 'log' || clientId === 'job'}
          adding={grantEdit.adding}
          selectedTypeKey={grantEdit.leaf ? leafKey(grantEdit.leaf) : undefined}
          catalog={orderedCatalog}
          onTypeChange={(key) => {
            const nextLeaf = orderedLeaves.find((leaf) => leafKey(leaf) === key) || null;
            setGrantEdit((current) => current ? {
              ...current,
              leaf: nextLeaf,
              grant: { ...current.grant, instances: [] },
            } : current);
            if (nextLeaf) {
              void loadSpecificData(nextLeaf.module, nextLeaf.subModule);
            }
          }}
          onRetry={() => {
            if (grantEdit.leaf) {
              void loadSpecificData(grantEdit.leaf.module, grantEdit.leaf.subModule);
            }
          }}
          onTableChange={(next) => {
            if (grantEdit.leaf) {
              void handleTableChange(next, {}, {}, grantEdit.leaf.module, grantEdit.leaf.subModule);
            }
          }}
          onCancel={() => setGrantEdit(null)}
          onConfirm={(grant) => {
            const leaf = grantEdit.leaf;
            if (!leaf) {
              return;
            }
            const current = grantListsRef.current[leafKey(leaf)] || [];
            if (grantEdit.adding && !grantAddsPermission(current, grant)) {
              message.warning(t(
                'system.permission.grantAlreadyCovered',
                '该授权已被现有权限覆盖，无需重复添加。',
              ));
              return;
            }
            if (specificGrantKeepsHigherPermission(current, grant)) {
              message.warning(t(
                'system.permission.lowerGrantKeptHigher',
                '同一资源已有更高权限，较低权限不会覆盖原有授权。',
              ));
            }
            addLeaf(leaf);
            commitGrants(leaf, upsertGrant(current, grant));
            setGrantEdit(null);
          }}
        />
      ) : null}
      <GrantResourceDetail
        open={Boolean(grantDetail)}
        title={grantDetail
          ? (grantDetail.grant.scope === 'all' || grantDetail.grant.scope === 'condition'
            ? formatGrantScopeCell(grantDetail.grant, grantDetail.module, t).label
            : t(
              grantDetail.module === 'model'
                ? 'system.permission.authorizedModelsTitle'
                : grantDetail.module === 'task'
                  ? 'system.permission.authorizedTasksTitle'
                  : grantDetail.module === 'instances'
                    ? 'system.permission.authorizedInstancesTitle'
                    : 'system.permission.authorizedResourcesTitle',
              grantDetail.module === 'model'
                ? '已授权模型（{count}）'
                : grantDetail.module === 'task'
                  ? '已授权任务（{count}）'
                  : grantDetail.module === 'instances'
                    ? '已授权实例（{count}）'
                    : '已授权资源（{count}）',
              { count: String(grantDetail.grant.instances.length) },
            ))
          : t('system.permission.grantResourceDetail', '授权资源明细')}
        resourceType={grantDetail?.typeLabel}
        module={grantDetail?.module}
        subModule={grantDetail?.subModule}
        clientId={clientId}
        formGroupId={formGroupId}
        scope={grantDetail?.grant.scope || 'specific'}
        instances={grantDetail?.grant.instances || []}
        queryList={grantDetail?.grant.query_list}
        permission={grantDetail?.grant.permission || 'view'}
        onClose={() => setGrantDetail(null)}
      />
    </ConfigProvider>
  );
};

export default React.memo(PermissionRule);
