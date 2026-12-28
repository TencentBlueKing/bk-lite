'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Checkbox, Dropdown, Modal, Radio, Select, Spin, Tooltip, TreeSelect } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import { DownOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import CompactEmptyState from '@/components/compact-empty-state';
import CustomTable from '@/components/custom-table';
import { useRoleApi } from '@/app/system-manager/api/application';
import { useTranslation } from '@/utils/i18n';
import {
  instancePermission,
  pageSelection,
  rowMatches,
  scanResourceRows,
  validQueryList,
  withLiveResource,
  type GrantPermission,
  type GrantScope,
  type PickerRow,
  type ResourceGrant,
} from '@/app/system-manager/utils/grantEditor';
import { ConditionGrantFields, useConditionAttrs } from './conditionGrantFields';
import { grantObjectCopy } from '@/app/system-manager/utils/ruleRange';
import { PERMISSION_STATIC_OVERLAY_Z_INDEX } from '@/app/system-manager/utils/permissionOverlay';
import type { DataPermission, PaginationInfo } from '@/app/system-manager/types/permission';
import type { PermissionCatalogNode } from '@/app/system-manager/utils/permissionTreeUtils';

interface GrantTreeNode {
  value: string;
  title: string;
  path: string;
  selectable: boolean;
  children?: GrantTreeNode[];
}

function toGrantTree(nodes: PermissionCatalogNode[], parents: string[] = []): GrantTreeNode[] {
  return nodes.flatMap((node): GrantTreeNode[] => {
    const path = [...parents, node.title];
    const children = node.leaf ? undefined : toGrantTree(node.children, path);
    if (!node.leaf && !children?.length) return [];
    return [{
      value: node.leaf ? node.key : `group:${node.key}`,
      title: node.title,
      path: path.join(' / '),
      selectable: Boolean(node.leaf),
      children,
    }];
  });
}

interface GrantDialogProps {
  open: boolean;
  title: string;
  resourceType?: string;
  module?: string;
  subModule?: string;
  clientId?: string | null;
  formGroupId?: string;
  grant: ResourceGrant;
  loading: boolean;
  loadError?: boolean;
  rows: DataPermission[];
  pagination: PaginationInfo;
  serverSearch?: boolean;
  adding?: boolean;
  catalog?: PermissionCatalogNode[];
  selectedTypeKey?: string;
  onTypeChange?: (key: string) => void;
  onRetry?: () => void;
  onTableChange: (pagination: PaginationInfo) => void;
  onCancel: () => void;
  onConfirm: (grant: ResourceGrant) => void;
}

function withPermission(row: PickerRow, permission: GrantPermission): PickerRow {
  return { ...row, permission };
}

const GrantDialog: React.FC<GrantDialogProps> = ({
  open,
  title,
  module,
  subModule,
  clientId,
  formGroupId,
  grant,
  loading,
  loadError = false,
  rows,
  pagination,
  serverSearch = false,
  adding = false,
  catalog = [],
  selectedTypeKey,
  onTypeChange,
  onRetry,
  onTableChange,
  onCancel,
  onConfirm,
}) => {
  const { t } = useTranslation();
  const { getAppData } = useRoleApi();
  const getAppDataRef = useRef(getAppData);
  getAppDataRef.current = getAppData;
  const copy = grantObjectCopy(module, t);
  const [draft, setDraft] = useState<ResourceGrant>(() => ({
    ...grant,
    instances: grant.instances.map((row) => withPermission(row, instancePermission(row, grant.permission))),
  }));
  const [query, setQuery] = useState(pagination.query || '');
  const [selectedOnly, setSelectedOnly] = useState(false);
  const [selectedPage, setSelectedPage] = useState(1);
  const [rowPermissions, setRowPermissions] = useState<Record<string, GrantPermission>>({});
  const [missingInstances, setMissingInstances] = useState(false);
  const [liveRows, setLiveRows] = useState<Record<string, PickerRow>>({});
  const [knownIds, setKnownIds] = useState<Set<string>>(new Set());
  const [verified, setVerified] = useState(false);
  const [scanError, setScanError] = useState(false);
  const [scanReloadKey, setScanReloadKey] = useState(0);
  const [objectModule, setObjectModule] = useState<string | undefined>(module);
  const [missingCondition, setMissingCondition] = useState(false);
  const [previewPage, setPreviewPage] = useState(1);
  const [previewRows, setPreviewRows] = useState<PickerRow[]>([]);
  const [previewTotal, setPreviewTotal] = useState(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const allowCondition = clientId === 'cmdb' && (objectModule || module) === 'instances';
  const { attrs, loading: attrsLoading } = useConditionAttrs(
    open && allowCondition && draft.scope === 'condition',
    getAppDataRef.current,
    { app: clientId, module: objectModule || module, childModule: subModule, groupId: formGroupId },
  );
  const resetToken = `${open}:${grant.key}:${selectedTypeKey || ''}`;
  const resetTokenRef = useRef(resetToken);
  const selectedIdKey = draft.instances.map((row) => String(row.id)).join(',');

  useEffect(() => {
    if (module) {
      setObjectModule(module);
    }
  }, [module]);

  useEffect(() => {
    if (resetTokenRef.current === resetToken) {
      return;
    }
    resetTokenRef.current = resetToken;
    if (!open) {
      return;
    }
    setDraft({
      ...grant,
      instances: grant.instances.map((row) => withPermission(row, instancePermission(row, grant.permission))),
    });
    setQuery(pagination.query || '');
    setSelectedOnly(false);
    setSelectedPage(1);
    setMissingInstances(false);
    setMissingCondition(false);
    setRowPermissions({});
    setPreviewPage(1);
  }, [grant, open, pagination.query, resetToken]);

  useEffect(() => {
    if (!open) {
      setLiveRows({});
      return;
    }
    setLiveRows((prev) => {
      let changed = false;
      const next = { ...prev };
      rows.forEach((row) => {
        const id = String(row.id);
        const current = next[id];
        if (!current || current.name !== row.name || current.ip !== row.ip) {
          next[id] = { id, name: row.name, ip: row.ip };
          changed = true;
        }
      });
      return changed ? next : prev;
    });
  }, [open, rows]);

  useEffect(() => {
    if (!open) {
      setKnownIds(new Set());
      setVerified(false);
      setScanError(false);
      return undefined;
    }
    const ids = selectedIdKey.split(',').filter(Boolean);
    if (ids.length === 0 || !clientId || !formGroupId || !module) {
      setKnownIds(new Set());
      setVerified(ids.length === 0);
      setScanError(false);
      return undefined;
    }
    let cancelled = false;
    setVerified(false);
    setScanError(false);
    void scanResourceRows(getAppDataRef.current, {
      app: clientId,
      module,
      childModule: subModule || '',
      groupId: formGroupId,
      ids,
      signal: {
        get cancelled() {
          return cancelled;
        },
      },
    }).then((live) => {
      if (cancelled) {
        return;
      }
      setLiveRows((prev) => {
        const next = { ...prev };
        live.forEach((row, id) => {
          next[id] = row;
        });
        return next;
      });
      setKnownIds(new Set(live.keys()));
      setVerified(true);
    }).catch(() => {
      if (!cancelled) {
        setKnownIds(new Set());
        setVerified(false);
        setScanError(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [clientId, formGroupId, module, open, scanReloadKey, selectedIdKey, subModule]);

  const fullyLoaded = (pagination.total || 0) <= rows.length;
  const resolvedInstances = draft.instances.map((row) => withLiveResource(row, liveRows[String(row.id)]));
  const showIp = copy.showIp && (rows.some((row) => row.ip) || resolvedInstances.some((row) => row.ip));
  const visibleRows = serverSearch && !selectedOnly ? rows : rows.filter((row) => rowMatches(row, query));
  const selectedVisible = resolvedInstances.filter((row) => rowMatches(row, query));
  const selectedPageSize = pagination.pageSize || 10;
  const selectedPageCount = Math.max(1, Math.ceil(selectedVisible.length / selectedPageSize));
  const currentSelectedPage = Math.min(selectedPage, selectedPageCount);
  const selectedPageRows = selectedVisible.slice(
    (currentSelectedPage - 1) * selectedPageSize,
    currentSelectedPage * selectedPageSize,
  );
  const tableRows: DataPermission[] = selectedOnly
    ? selectedPageRows.map((row) => ({
      id: String(row.id),
      name: row.name,
      ip: row.ip || undefined,
      view: true,
      operate: instancePermission(row, draft.permission) === 'operate',
      permission: instancePermission(row, draft.permission),
    }))
    : visibleRows;
  const selectedIds = draft.instances.map((row) => String(row.id));
  const selectedMap = new Map(draft.instances.map((row) => [String(row.id), row]));
  const emptyText = selectedOnly && draft.instances.length === 0
    ? t('system.permission.noSelectedResources', '暂未选择资源')
    : query.trim()
      ? t('system.permission.noMatchingResources', '未找到匹配的资源')
      : copy.noGrantable;

  const runSearch = (value: string) => {
    setQuery(value);
    onTableChange({
      current: 1,
      pageSize: pagination.pageSize || 10,
      total: pagination.total,
      query: value,
    });
  };

  const toggle = (row: DataPermission, checked: boolean) => {
    setMissingInstances(false);
    const id = String(row.id);
    if (!checked) {
      const selected = selectedMap.get(id);
      if (selected) {
        setRowPermissions((current) => ({
          ...current,
          [id]: instancePermission(selected, draft.permission),
        }));
      }
    }
    setDraft((current) => {
      const instances = checked
        ? (current.instances.some((item) => String(item.id) === id)
          ? current.instances
          : [...current.instances, {
            id,
            name: row.name,
            ip: row.ip,
            permission: rowPermissions[id] || current.permission,
          }])
        : current.instances.filter((item) => String(item.id) !== id);
      return { ...current, instances };
    });
  };

  const setRowPermission = (id: string, permission: GrantPermission) => {
    setRowPermissions((current) => ({ ...current, [id]: permission }));
    setDraft((current) => ({
      ...current,
      instances: current.instances.map((row) => (
        String(row.id) === id ? { ...row, permission } : row
      )),
    }));
  };

  const batchSetPermission = (permission: GrantPermission) => {
    setRowPermissions((current) => {
      const next = { ...current };
      draft.instances.forEach((row) => {
        next[String(row.id)] = permission;
      });
      return next;
    });
    setDraft((current) => ({
      ...current,
      instances: current.instances.map((row) => ({ ...row, permission })),
    }));
  };

  const clearSelected = () => {
    setMissingInstances(false);
    setRowPermissions((current) => {
      const next = { ...current };
      draft.instances.forEach((row) => {
        next[String(row.id)] = instancePermission(row, draft.permission);
      });
      return next;
    });
    setDraft((current) => ({ ...current, instances: [] }));
  };

  const queryListKey = JSON.stringify(validQueryList(draft.query_list));

  useEffect(() => {
    if (!open || draft.scope !== 'condition' || !allowCondition || !clientId || !formGroupId || !module) {
      setPreviewRows([]);
      setPreviewTotal(0);
      return undefined;
    }
    const query_list = validQueryList(draft.query_list);
    if (!query_list.length) {
      setPreviewRows([]);
      setPreviewTotal(0);
      return undefined;
    }
    let cancelled = false;
    setPreviewLoading(true);
    void getAppDataRef.current({
      params: {
        app: clientId,
        module,
        child_module: subModule || '',
        page: previewPage,
        page_size: 10,
        group_id: formGroupId,
        query_list: JSON.stringify(query_list),
      },
    }).then((data: { items?: PickerRow[]; count?: number }) => {
      if (cancelled) {
        return;
      }
      setPreviewRows((data?.items || []).map((row) => ({
        id: String(row.id),
        name: row.name || String(row.id),
        ip: row.ip,
      })));
      setPreviewTotal(Number(data?.count || 0));
      setPreviewLoading(false);
    }).catch(() => {
      if (!cancelled) {
        setPreviewRows([]);
        setPreviewTotal(0);
        setPreviewLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [allowCondition, clientId, draft.scope, formGroupId, module, open, previewPage, queryListKey, subModule]);

  const confirm = () => {
    if (adding && !selectedTypeKey) {
      return;
    }
    if (draft.scope === 'specific' && draft.instances.length === 0) {
      setMissingInstances(true);
      return;
    }
    if (draft.scope === 'condition') {
      const query_list = validQueryList(draft.query_list);
      if (!query_list.length) {
        setMissingCondition(true);
        return;
      }
      onConfirm({ ...draft, instances: [], query_list });
      return;
    }
    onConfirm(draft.scope === 'all' ? { ...draft, instances: [] } : draft);
  };

  const columns = [
    {
      title: copy.nameColumn,
      dataIndex: 'name',
      key: 'name',
      ellipsis: true,
      render: (name: string, record: DataPermission) => {
        const live = liveRows[String(record.id)];
        const label = live?.name || name || String(record.id);
        const missing = verified
          && selectedMap.has(String(record.id))
          && !knownIds.has(String(record.id))
          && !rows.some((row) => String(row.id) === String(record.id));
        const text = (
          <span className={`block truncate ${missing ? 'text-[var(--color-text-3)]' : ''}`}>{label}</span>
        );
        if (!missing) {
          return text;
        }
        const reason = module === 'instances'
          ? t('system.permission.instanceUnavailableHint', '该实例已被删除或当前无权访问。')
          : t('system.permission.resourceUnavailableHint', '该资源已被删除或当前无权访问。');
        return <Tooltip title={`${label}。${reason}`}>{text}</Tooltip>;
      },
    },
    ...(showIp ? [{
      title: t('system.permission.ip'),
      dataIndex: 'ip',
      key: 'ip',
      width: 160,
      render: (ip: string | undefined, record: DataPermission) => {
        const live = liveRows[String(record.id)];
        const missing = verified
          && selectedMap.has(String(record.id))
          && !knownIds.has(String(record.id))
          && !rows.some((row) => String(row.id) === String(record.id));
        return (
          <span className={missing ? 'text-[var(--color-text-3)]' : undefined}>
            {live?.ip || ip || '—'}
          </span>
        );
      },
    }] : []),
    ...(draft.scope === 'specific' ? [{
      title: t('system.permission.permissionField', '权限'),
      key: 'permission',
      width: 148,
      render: (_: unknown, record: DataPermission) => {
        const id = String(record.id);
        const selected = selectedMap.get(id);
        const permission = selected
          ? instancePermission(selected, draft.permission)
          : (rowPermissions[id] || draft.permission);
        return (
          <Select
            size="small"
            className="w-32"
            value={permission}
            options={[
              { value: 'view', label: t('system.permission.viewOnly') },
              { value: 'operate', label: t('system.permission.viewAndOperate') },
            ]}
            onClick={(event) => event.stopPropagation()}
            onChange={(value: GrantPermission) => setRowPermission(id, value)}
          />
        );
      },
    }] : []),
  ];

  const activeObject = catalog.length === 1 ? catalog[0] : catalog.find((item) => item.module === objectModule);
  const types = activeObject?.children ?? [];
  const nested = types.some((item) => !item.leaf);
  const treeData = React.useMemo(() => nested ? toGrantTree(types) : [], [nested, types]);
  const typeSelected = Boolean(selectedTypeKey);
  const dirty = draft.instances.length > 0 || draft.scope !== grant.scope || draft.permission !== grant.permission;
  const changeType = (key: string, nextModule = objectModule) => {
    if (!onTypeChange || (key === selectedTypeKey && nextModule === objectModule)) {
      return;
    }
    const apply = () => {
      setObjectModule(nextModule);
      onTypeChange(key);
    };
    if (!dirty) {
      apply();
      return;
    }
    Modal.confirm({
      title: t('system.permission.switchTypeConfirm', '切换资源类型将放弃当前未确认的选择，是否继续？'),
      okText: t('common.confirm', '确定'),
      cancelText: t('common.cancel'),
      centered: true,
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: apply,
    });
  };

  return (
    <Modal
      open={open}
      title={title}
      width="min(760px, calc(100vw - 32px))"
      centered
      destroyOnHidden
      transitionName=""
      maskTransitionName=""
      okText={t('system.permission.confirmGrant', '确定')}
      cancelText={t('common.cancel')}
      okButtonProps={{ disabled: adding && !typeSelected }}
      onOk={confirm}
      onCancel={onCancel}
    >
      <div className="flex min-h-[520px] flex-col pt-2">
      {catalog.length > 0 ? (
        <div className="mb-3 flex flex-col gap-3">
          {catalog.length > 1 ? (
            <div>
              <div className="mb-1 text-[13px] text-[var(--color-text-2)]">
                {t('system.permission.grantObject', '授权对象')}
              </div>
              <Select
                className="w-full"
                disabled={!adding}
                value={objectModule}
                placeholder={t('system.permission.selectGrantObject', '请选择授权对象')}
                options={catalog.map((item) => ({ value: item.module, label: item.title }))}
                onChange={adding ? (nextModule) => {
                  const next = catalog.find((item) => item.module === nextModule);
                  changeType(next?.leaf ? next.key : '', nextModule);
                } : undefined}
              />
            </div>
          ) : activeObject?.leaf ? (
            <div>{t('system.permission.grantObject', '授权对象')}：{activeObject.title}</div>
          ) : null}
          {activeObject && !activeObject.leaf ? (
            <div>
              <div className="mb-1 text-[13px] text-[var(--color-text-2)]">
                {t('system.permission.resourceTypeField', '资源类型')}
              </div>
              {nested ? (
                <TreeSelect
                  key={activeObject.module}
                  className="w-full"
                  disabled={!adding}
                  showSearch={adding}
                  treeNodeFilterProp="path"
                  treeNodeLabelProp="path"
                  treeDefaultExpandedKeys={treeData.slice(0, 1).map((node) => node.value)}
                  treeData={treeData}
                  value={selectedTypeKey || undefined}
                  placeholder={t('system.permission.selectResourceType', '请选择资源类型')}
                  onChange={adding ? (key) => changeType(String(key)) : undefined}
                />
              ) : (
                <Select
                  key={activeObject.module}
                  className="w-full"
                  disabled={!adding}
                  showSearch={adding}
                  optionFilterProp="label"
                  value={selectedTypeKey || undefined}
                  placeholder={t('system.permission.selectResourceType', '请选择资源类型')}
                  options={types.map((item) => ({ value: item.key, label: item.title }))}
                  onChange={adding ? (key) => changeType(String(key)) : undefined}
                />
              )}
            </div>
          ) : null}
        </div>
      ) : null}
      {adding && !typeSelected ? (
        <div className="flex flex-1 items-center justify-center">
          <CompactEmptyState
            description={!activeObject
              ? t('system.permission.selectGrantObject', '请选择授权对象')
              : t('system.permission.selectResourceTypeFirst', '请先选择资源类型')}
          />
        </div>
      ) : (
      <>
      <div className="mb-3">
        <div className="mb-1 flex items-center gap-1 text-[13px] text-[var(--color-text-2)]">
          {t('system.permission.grantScopeField', '授权范围')}
          <Tooltip title={copy.allScopeHint}>
            <span className="inline-flex cursor-help text-[var(--color-text-3)]" aria-label={copy.allScopeHint}>
              <QuestionCircleOutlined />
            </span>
          </Tooltip>
        </div>
        <Radio.Group
          name="grant-scope"
          value={draft.scope}
          onChange={(event) => {
            const scope = event.target.value as GrantScope;
            setMissingInstances(false);
            setMissingCondition(false);
            setDraft((current) => ({
              ...current,
              scope: scope === 'all' || scope === 'condition' || scope === 'specific' ? scope : 'specific',
              instances: scope === 'specific' ? current.instances : [],
              query_list: scope === 'condition' ? current.query_list : [],
            }));
          }}
        >
          <Radio value="all">{copy.allLabel}</Radio>
          <Radio value="specific">{copy.specificLabel}</Radio>
          {allowCondition ? (
            <Radio value="condition">{t('system.permission.conditionGrant', '按条件')}</Radio>
          ) : null}
        </Radio.Group>
      </div>
      {draft.scope === 'all' || draft.scope === 'condition' ? (
        <div className="mb-3">
          <div className="mb-1 text-[13px] text-[var(--color-text-2)]">
            {t('system.permission.permissionField', '权限')}
          </div>
          <Radio.Group
            name="grant-permission"
            value={draft.permission}
            onChange={(event) => {
              const permission = event.target.value === 'operate' ? 'operate' : 'view';
              setDraft((current) => ({
                ...current,
                permission,
                instances: current.instances.map((row) => ({ ...row, permission })),
              }));
            }}
          >
            <Radio value="view">{t('system.permission.viewOnly')}</Radio>
            <Radio value="operate">{t('system.permission.viewAndOperate')}</Radio>
          </Radio.Group>
        </div>
      ) : null}
      {draft.scope === 'condition' && allowCondition ? (
        <>
          <ConditionGrantFields
            queryList={draft.query_list || []}
            attrs={attrs}
            attrsLoading={attrsLoading}
            previewRows={previewRows}
            previewTotal={previewTotal}
            previewPage={previewPage}
            previewLoading={previewLoading}
            onChange={(next) => {
              setMissingCondition(false);
              setPreviewPage(1);
              setDraft((current) => ({ ...current, query_list: next }));
            }}
            onPreviewPage={setPreviewPage}
          />
          {missingCondition ? (
            <p className="mt-2 text-xs text-[var(--color-danger)]" role="alert">
              {t('system.permission.conditionRequired', '请至少添加一条有效条件')}
            </p>
          ) : null}
        </>
      ) : null}
      {draft.scope === 'specific' ? (
        <Spin
          spinning={loading}
          wrapperClassName="flex min-h-0 flex-1 flex-col [&_.ant-spin-container]:flex [&_.ant-spin-container]:min-h-0 [&_.ant-spin-container]:flex-1 [&_.ant-spin-container]:flex-col"
        >
          <div className="mb-3 flex items-center justify-start gap-2">
            <KeywordSearch
              allowClear
              value={query}
              placeholder={copy.searchPlaceholder}
              aria-label={copy.searchPlaceholder}
              onChange={(event) => {
                const value = event.target.value;
                setQuery(value);
                setSelectedPage(1);
                if (selectedOnly || !serverSearch) {
                  return;
                }
                if (!value) {
                  runSearch('');
                }
              }}
              onSearch={(value) => {
                setSelectedPage(1);
                if (selectedOnly || !serverSearch) {
                  setQuery(value);
                  return;
                }
                runSearch(value);
              }}
              className="w-60 min-w-0 max-w-full shrink"
            />
            <Dropdown
              disabled={draft.instances.length === 0}
              menu={{
                items: [
                  { key: 'view', label: t('system.permission.batchAllViewMenu', '全部仅查看') },
                  { key: 'operate', label: t('system.permission.batchAllOperateMenu', '全部可操作') },
                ],
                onClick: ({ key }) => {
                  batchSetPermission(key === 'operate' ? 'operate' : 'view');
                },
              }}
            >
              <Button disabled={draft.instances.length === 0}>
                {t('system.permission.batchApplySet', '批量设置')}
                <DownOutlined />
              </Button>
            </Dropdown>
            <Checkbox
              className="shrink-0"
              checked={selectedOnly}
              onChange={(event) => {
                setSelectedOnly(event.target.checked);
                setSelectedPage(1);
                if (!event.target.checked && serverSearch) {
                  runSearch(query);
                }
              }}
            >
              {t('system.permission.selectedOnlyCount', '仅看已选（{count}）', { count: String(draft.instances.length) })}
            </Checkbox>
            {draft.instances.length > 0 ? (
              <Button
                type="link"
                className="shrink-0 px-0"
                onClick={clearSelected}
              >
                {t('system.permission.clearSelected')}
              </Button>
            ) : null}
          </div>
          {!serverSearch && !fullyLoaded ? (
            <p className="mb-2 text-xs text-[var(--color-text-3)]">
              {t('system.permission.searchCurrentPageOnly')}
            </p>
          ) : null}
          {loadError ? (
            <div className="flex min-h-[240px] flex-1 items-center justify-center py-6 text-center">
              <div>
                <p className="mb-2 text-sm text-[var(--color-danger)]">{t('system.permission.resourceLoadFailedRetry', '资源加载失败，请重试')}</p>
                <Button onClick={() => onRetry?.()}>{t('common.retry', '重试')}</Button>
              </div>
            </div>
          ) : (
            <>
            {scanError ? (
              <div className="mb-3 flex items-center justify-between gap-3">
                <p className="m-0 text-sm text-[var(--color-danger)]">{t('system.permission.resourceLoadFailedRetry', '资源加载失败，请重试')}</p>
                <Button onClick={() => setScanReloadKey((current) => current + 1)}>{t('common.retry', '重试')}</Button>
              </div>
            ) : null}
            <div className="min-h-[240px] min-w-0 flex-1">
            <CustomTable
              rowKey="id"
              size="middle"
              columns={columns}
              dataSource={tableRows}
              locale={{ emptyText }}
              rowSelection={{
                type: 'checkbox',
                selectedRowKeys: pageSelection(selectedIds, tableRows),
                onSelect: (record: DataPermission, checked: boolean) => toggle(record, checked),
                onSelectAll: (checked: boolean, _selected: DataPermission[], changeRows: DataPermission[]) => {
                  changeRows.forEach((row) => toggle(row, checked));
                },
              }}
              pagination={selectedOnly ? {
                current: currentSelectedPage,
                pageSize: selectedPageSize,
                total: selectedVisible.length,
                showSizeChanger: false,
                showTotal: (total: number) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
                onChange: (page: number) => setSelectedPage(page),
              } : {
                current: pagination.current || 1,
                pageSize: pagination.pageSize || 10,
                total: pagination.total || 0,
                showSizeChanger: false,
                showTotal: (total: number) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
                onChange: (page: number, pageSize: number) => onTableChange({
                  current: page,
                  pageSize,
                  total: pagination.total,
                  query,
                }),
              }}
            />
            </div>
            </>
          )}
          {missingInstances ? (
            <p className="mt-2 text-xs text-[var(--color-danger)]" role="alert">
              {copy.pickRequired}
            </p>
          ) : null}
        </Spin>
      ) : null}
      </>
      )}
      </div>
    </Modal>
  );
};

export default GrantDialog;
