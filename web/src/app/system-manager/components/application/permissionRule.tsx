'use client';

import React, { useState, useEffect, useCallback, useRef, useMemo, useSyncExternalStore } from 'react';
import { CloseOutlined } from '@ant-design/icons';
import { Button, Checkbox, ConfigProvider, Input, Popover, Skeleton, Tabs, message } from 'antd';
import CustomTable from '@/components/custom-table';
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
  hasSubModules,
  deepClone,
  listPermissionLeaves,
  setNestedPermissionConfig,
  type PermissionLeaf,
} from '@/app/system-manager/utils/permissionTreeUtils';
import {
  configFromGrants,
  grantSignature,
  grantsFromConfig,
  nextGrantKey,
  retargetGrants,
  type ResourceGrant,
} from '@/app/system-manager/utils/grantEditor';
import GrantDialog from './permission/grantDialog';
import EffectiveGrantPreview from './permission/effectiveGrantPreview';

const EMPTY_PERMISSION_VALUE: PermissionsState = {};

function leafKey(leaf: PermissionLeaf): string {
  return `${leaf.module}:${leaf.subModule || ''}`;
}

function readConfig(source: PermissionsState, leaf: PermissionLeaf): PermissionConfig | undefined {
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

interface PickerSnapshot {
  query: string;
  leaves: PermissionLeaf[];
  added: ReadonlySet<string>;
}

interface PickerStore {
  snapshot: PickerSnapshot;
  listeners: Set<() => void>;
}

function usePickerSnapshot(store: PickerStore): PickerSnapshot {
  return useSyncExternalStore(
    (listener) => {
      store.listeners.add(listener);
      return () => {
        store.listeners.delete(listener);
      };
    },
    () => store.snapshot,
    () => store.snapshot,
  );
}

function TypePickerPanel({
  store,
  onQuery,
  onToggle,
  searchPlaceholder,
  emptyText,
}: {
  store: PickerStore;
  onQuery: (value: string) => void;
  onToggle: (leaf: PermissionLeaf, checked: boolean) => void;
  searchPlaceholder: string;
  emptyText: string;
}) {
  const snapshot = usePickerSnapshot(store);
  return (
    <div className="w-72" onClick={(event) => event.stopPropagation()}>
      <Input.Search
        allowClear
        value={snapshot.query}
        placeholder={searchPlaceholder}
        onChange={(event) => onQuery(event.target.value)}
        onPressEnter={(event) => {
          event.preventDefault();
          event.stopPropagation();
        }}
        className="mb-2"
      />
      <div className="flex max-h-60 flex-col gap-2 overflow-auto">
        {snapshot.leaves.length === 0 ? (
          <div className="text-sm text-[var(--color-text-3)]">{emptyText}</div>
        ) : snapshot.leaves.map((leaf) => {
          const key = leafKey(leaf);
          return (
            <Checkbox
              key={key}
              checked={snapshot.added.has(key)}
              onChange={(event) => onToggle(leaf, event.target.checked)}
            >
              {leaf.label}
            </Checkbox>
          );
        })}
      </div>
    </div>
  );
}

function grantsMatch(
  lists: Record<string, ResourceGrant[]>,
  source: PermissionsState,
  leaves: PermissionLeaf[],
): boolean {
  return leaves.every((leaf) => (
    grantSignature(lists[leafKey(leaf)] || []) === grantSignature(grantsFromConfig(readConfig(source, leaf)))
  ));
}

const PermissionRule: React.FC<PermissionRuleProps> = ({
  value = EMPTY_PERMISSION_VALUE,
  modules = [],
  moduleConfigs,
  onChange,
  formGroupId,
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
  } = useModuleConfig(clientId, moduleConfigs);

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
  const [typeQuery, setTypeQuery] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [grantEdit, setGrantEdit] = useState<{ leaf: PermissionLeaf; grant: ResourceGrant } | null>(null);
  const [grantPreviewOpen, setGrantPreviewOpen] = useState(false);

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
    moduleData,
    pagination,
    loadSpecificData,
    handleTableChange,
  } = usePermissionData(clientId, permissions, formGroupId, handleRowsLoaded);

  useEffect(() => {
    if (preview || moduleConfigs !== undefined) {
      return;
    }
    if (modules.length > 0 && moduleConfig.length === 0) {
      fetchModuleConfig();
    }
  }, [moduleConfig.length, moduleConfigs, modules, fetchModuleConfig, preview]);

  const leaves = useMemo(
    () => listPermissionLeaves(modules, moduleTree),
    [modules, moduleTree],
  );

  useEffect(() => {
    if (moduleConfig.length === 0 || modules.length === 0) {
      return;
    }
    const hasValue = value && Object.keys(value).length > 0;
    const nextPermissions = buildInitialPermissions({ moduleList: modules, hasValue, value, moduleTree });
    setPermissions(nextPermissions);
    permissionsRef.current = nextPermissions;
    let nextAdded = addedRef.current;
    if (!grantsMatch(grantListsRef.current, nextPermissions, leaves)) {
      const nextLists = hydrateGrants(nextPermissions, leaves);
      grantListsRef.current = nextLists;
      setGrantLists(nextLists);
      nextAdded = new Set(Object.keys(nextLists));
    }
    if (!preview && nextAdded.size === 0 && leaves.length > 0) {
      nextAdded = new Set(nextAdded);
      nextAdded.add(leafKey(leaves[0]));
    }
    if (nextAdded !== addedRef.current) {
      addedRef.current = nextAdded;
      setAddedKeys(nextAdded);
    }
    if (!selectedRef.current || !nextAdded.has(selectedRef.current)) {
      const nextLeaf = leaves.find((item) => nextAdded.has(leafKey(item)));
      const nextKey = nextLeaf ? leafKey(nextLeaf) : '';
      selectedRef.current = nextKey;
      setSelectedKey(nextKey);
    }
  }, [leaves, moduleConfig.length, modules.length, moduleTree, preview, value]);

  const commitGrants = useCallback((leaf: PermissionLeaf, grants: ResourceGrant[]) => {
    const key = leafKey(leaf);
    const nextLists = { ...grantListsRef.current, [key]: grants };
    grantListsRef.current = nextLists;
    setGrantLists(nextLists);
    const current = readConfig(permissionsRef.current, leaf);
    const nextPermissions = writeLeaf(
      permissionsRef.current,
      leaf,
      configFromGrants(current ?? emptyConfig(), grants),
    );
    permissionsRef.current = nextPermissions;
    setPermissions(nextPermissions);
    if (!preview) {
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
        commitGrants(leaf, next);
      }
    };
  }, [commitGrants, leaves]);

  const addedLeaves = leaves.filter((leaf) => addedRef.current.has(leafKey(leaf)) || addedKeys.has(leafKey(leaf)));
  const activeLeaf = addedLeaves.find((leaf) => leafKey(leaf) === selectedKey) ?? addedLeaves[0] ?? null;
  const activeGrants = activeLeaf ? (grantLists[leafKey(activeLeaf)] || []) : [];
  const needle = typeQuery.trim().toLowerCase();
  const pickerLeaves = needle
    ? leaves.filter((leaf) => leaf.label.toLowerCase().includes(needle))
    : leaves;
  const pickerStore = useRef<PickerStore>({
    snapshot: { query: '', leaves: [], added: new Set() },
    listeners: new Set(),
  });
  if (
    pickerStore.current.snapshot.query !== typeQuery
    || pickerStore.current.snapshot.leaves !== pickerLeaves
    || pickerStore.current.snapshot.added !== addedKeys
  ) {
    pickerStore.current.snapshot = { query: typeQuery, leaves: pickerLeaves, added: addedKeys };
  }
  // Popover 浮层由 rc-trigger 缓存，勾选和关页签后浮层不会跟着父组件重绘。
  // 面板自己订阅这份快照，关闭页签时勾选会一起去掉。
  useEffect(() => {
    pickerStore.current.listeners.forEach((listener) => listener());
  });
  const toggleLeafRef = useRef<(leaf: PermissionLeaf, checked: boolean) => void>(() => undefined);

  const addLeaf = (leaf: PermissionLeaf) => {
    const key = leafKey(leaf);
    const nextAdded = new Set(addedRef.current);
    nextAdded.add(key);
    addedRef.current = nextAdded;
    setAddedKeys(nextAdded);
    if (!selectedRef.current || !nextAdded.has(selectedRef.current)) {
      selectedRef.current = key;
      setSelectedKey(key);
    }
  };

  const removeLeaf = (leaf: PermissionLeaf) => {
    const key = leafKey(leaf);
    if (addedRef.current.size <= 1 && addedRef.current.has(key)) {
      message.warning(t('system.permission.keepOneInstanceType', '至少保留一个类型'));
      return;
    }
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
    if (selectedRef.current === key) {
      const nextLeaf = leaves.find((item) => nextAdded.has(leafKey(item)));
      const nextKey = nextLeaf ? leafKey(nextLeaf) : '';
      selectedRef.current = nextKey;
      setSelectedKey(nextKey);
    }
  };
  toggleLeafRef.current = (leaf, checked) => {
    if (checked) {
      addLeaf(leaf);
    } else {
      removeLeaf(leaf);
    }
  };

  const openGrant = (grant: ResourceGrant) => {
    if (!activeLeaf || preview) {
      return;
    }
    setGrantEdit({ leaf: activeLeaf, grant });
    void loadSpecificData(activeLeaf.module, activeLeaf.subModule);
  };

  const dataKey = activeLeaf
    ? (activeLeaf.subModule ? `${activeLeaf.module}_${activeLeaf.subModule}` : activeLeaf.module)
    : '';

  const grantRows = activeGrants.map((grant) => ({
    ...grant,
    scopeLabel: grant.scope === 'all'
      ? t('system.permission.allInstances')
      : (grant.instances.map((row) => row.name || row.id).join('、') || '—'),
  }));

  const columns = [
    {
      title: t('system.permission.grantScope'),
      dataIndex: 'scopeLabel',
      key: 'scope',
      ellipsis: true,
    },
    {
      title: t('system.permission.permissions'),
      key: 'permission',
      width: 140,
      render: (_: unknown, grant: ResourceGrant) => (
        grant.permission === 'operate'
          ? t('system.permission.viewAndOperate')
          : t('system.permission.viewOnly')
      ),
    },
    ...(!preview ? [{
      title: t('system.permission.actions'),
      key: 'actions',
      width: 120,
      render: (_: unknown, grant: ResourceGrant) => (
        <div className="flex gap-3">
          <Button type="link" className="px-0" onClick={() => openGrant(grant)}>
            {t('common.edit')}
          </Button>
          <Button
            type="link"
            className="px-0"
            onClick={() => activeLeaf && commitGrants(activeLeaf, activeGrants.filter((item) => item.key !== grant.key))}
          >
            {t('system.permission.removeType')}
          </Button>
        </div>
      ),
    }] : []),
  ];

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

  const addTypePicker = preview ? null : (
    <Popover
      trigger="click"
      placement="bottomRight"
      arrow={false}
      destroyOnHidden
      open={pickerOpen}
      onOpenChange={(next) => {
        setPickerOpen(next);
        if (next) {
          setTypeQuery('');
        }
      }}
      content={(
        <TypePickerPanel
          store={pickerStore.current}
          onQuery={setTypeQuery}
          onToggle={(leaf, checked) => toggleLeafRef.current(leaf, checked)}
          searchPlaceholder={t('system.permission.searchInstanceType')}
          emptyText={t('system.permission.noMatchingType')}
        />
      )}
    >
      <Button type="link" htmlType="button" className="px-0">
        {t('system.permission.addInstanceType')}
      </Button>
    </Popover>
  );

  return (
    <ConfigProvider componentDisabled={false}>
      <div className="flex flex-col gap-2">
        <div>
          {addedLeaves.length > 0 ? (
            <Tabs
              className="[&_.ant-tabs-content]:!hidden [&_.ant-tabs-content-holder]:!hidden [&_.ant-tabs-nav]:!mb-0"
              activeKey={activeLeaf ? leafKey(activeLeaf) : undefined}
              onChange={setSelectedKey}
              tabBarExtraContent={addTypePicker ? { right: addTypePicker } : undefined}
              items={addedLeaves.map((leaf) => ({
                key: leafKey(leaf),
                label: preview ? leaf.label : (
                  <span className="inline-flex items-center">
                    <span>{leaf.label}</span>
                    <button
                      type="button"
                      aria-label={`${leaf.label} ${t('system.permission.removeType')}`}
                      className="ant-tabs-tab-remove"
                      onMouseDown={(event) => event.stopPropagation()}
                      onClick={(event) => {
                        event.preventDefault();
                        event.stopPropagation();
                        removeLeaf(leaf);
                      }}
                    >
                      <CloseOutlined />
                    </button>
                  </span>
                ),
                children: null,
              }))}
            />
          ) : addTypePicker ? (
            <div className="flex justify-end">{addTypePicker}</div>
          ) : null}
        </div>
        {activeLeaf ? (
          <div>
            <div className="mb-2 flex justify-end gap-3">
              <Button
                type="link"
                className="px-0"
                onClick={() => setGrantPreviewOpen(true)}
              >
                {t('system.permission.previewResourceScope')}
              </Button>
              {!preview ? (
                <Button
                  type="link"
                  className="px-0"
                  onClick={() => openGrant({
                    key: nextGrantKey(),
                    scope: 'all',
                    permission: 'view',
                    instances: [],
                  })}
                >
                  {t('system.permission.addGrant')}
                </Button>
              ) : null}
            </div>
            <CustomTable
              rowKey="key"
              size="middle"
              columns={columns}
              dataSource={grantRows}
              pagination={false}
            />
          </div>
        ) : null}
      </div>
      {grantEdit ? (
        <GrantDialog
          key={grantEdit.grant.key}
          open
          title={grantEdit.leaf.label}
          grant={grantEdit.grant}
          loading={Boolean(loading[dataKey])}
          rows={moduleData[dataKey] || []}
          pagination={pagination[dataKey] || { current: 1, pageSize: 10, total: 0 }}
          onTableChange={(next) => {
            void handleTableChange(next, {}, {}, grantEdit.leaf.module, grantEdit.leaf.subModule);
          }}
          onCancel={() => setGrantEdit(null)}
          onConfirm={(grant) => {
            const leaf = grantEdit.leaf;
            const current = grantListsRef.current[leafKey(leaf)] || [];
            const exists = current.some((item) => item.key === grant.key);
            const next = exists
              ? current.map((item) => (item.key === grant.key ? grant : item))
              : [...current, grant];
            commitGrants(leaf, next);
            setGrantEdit(null);
          }}
        />
      ) : null}
      <EffectiveGrantPreview
        open={grantPreviewOpen && Boolean(activeLeaf)}
        grants={activeGrants}
        leaf={activeLeaf}
        clientId={clientId}
        formGroupId={formGroupId}
        onClose={() => setGrantPreviewOpen(false)}
      />
    </ConfigProvider>
  );
};

export default React.memo(PermissionRule);
