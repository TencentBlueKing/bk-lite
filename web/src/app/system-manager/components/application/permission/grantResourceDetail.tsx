'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Modal, Popover, Spin, Tooltip } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useRoleApi } from '@/app/system-manager/api/application';
import { useTranslation } from '@/utils/i18n';
import type { FilterQueryItem } from '@/app/system-manager/types/permission';
import { grantObjectCopy, uniqueGrantInstances, type GrantScopeInstance } from '@/app/system-manager/utils/ruleRange';
import { instancePermission, scanResourceRows, validQueryList, withLiveResource, type GrantPermission, type PickerRow } from '@/app/system-manager/utils/grantEditor';

interface GrantResourceDetailProps {
  open: boolean;
  title: string;
  resourceType?: string;
  module?: string;
  subModule?: string;
  clientId?: string | null;
  formGroupId?: string;
  scope?: 'all' | 'specific' | 'condition';
  instances: Array<GrantScopeInstance & { permission?: GrantPermission }>;
  queryList?: FilterQueryItem[];
  permission: GrantPermission;
  onClose: () => void;
}

const SERVER_SEARCH_APPS = new Set(['cmdb', 'monitor', 'log', 'job']);
const DETAIL_PAGE_SIZE = 10;

function unavailableText(module: string | undefined, t: (key: string, fallback?: string) => string): string {
  return module === 'instances'
    ? t('system.permission.instanceUnavailableHint', '该实例可能已被删除，或你当前无权访问。')
    : t('system.permission.resourceUnavailableHint', '该资源可能已被删除，或你当前无权访问。');
}

function permissionText(permission: GrantPermission, t: (key: string) => string): string {
  return permission === 'operate'
    ? t('system.permission.viewAndOperate')
    : t('system.permission.viewOnly');
}

export function GrantResourcePreview({
  module,
  instances,
  permission,
  label,
  onOpen,
}: {
  module?: string;
  instances: Array<PickerRow>;
  permission: GrantPermission;
  label: string;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  const copy = grantObjectCopy(module, t);
  const rows = uniqueGrantInstances(instances);
  const showIp = copy.showIp;

  return (
    <Popover
      trigger="hover"
      placement="bottomLeft"
      arrow={false}
      getPopupContainer={() => document.body}
      content={(
        <div className="w-60">
          <div className="mb-2 min-w-0 truncate text-[13px] font-medium leading-5 text-[var(--color-text-1)]">
            {label}
          </div>
          <ul className="m-0 flex max-h-60 list-none flex-col gap-1 overflow-y-auto p-0">
            {rows.map((row) => (
              <li
                key={String(row.id)}
                className="min-w-0 rounded-md bg-[var(--color-fill-1)]/35 px-2 py-1"
              >
                <div className="flex min-w-0 items-center justify-between gap-2">
                  <EllipsisWithTooltip
                    text={row.name || String(row.id)}
                    className="min-w-0 flex-1 truncate text-[13px] leading-5 text-[var(--color-text-1)]"
                    getPopupContainer={() => document.body}
                  />
                  <span className="shrink-0 text-xs leading-5 text-[var(--color-text-2)]">
                    {permissionText(instancePermission(row, permission), t)}
                  </span>
                </div>
                {showIp && row.ip ? (
                  <div className="truncate text-xs leading-5 text-[var(--color-text-3)]">{row.ip}</div>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      )}
    >
      <button
        type="button"
        className="w-fit cursor-pointer border-0 bg-transparent p-0 text-left text-[13px] text-[var(--color-primary)]"
        onClick={onOpen}
      >
        {label}
      </button>
    </Popover>
  );
}

export function GrantScopeLink({
  label,
  onOpen,
}: {
  label: string;
  onOpen: () => void;
}) {
  return (
    <button
      type="button"
      className="w-fit cursor-pointer border-0 bg-transparent p-0 text-left text-[13px] text-[var(--color-primary)]"
      onClick={onOpen}
    >
      {label}
    </button>
  );
}

const GrantResourceDetail: React.FC<GrantResourceDetailProps> = ({
  open,
  title,
  resourceType,
  module,
  subModule,
  clientId,
  formGroupId,
  scope = 'specific',
  instances,
  queryList,
  permission,
  onClose,
}) => {
  const { t } = useTranslation();
  const { getAppData } = useRoleApi();
  const getAppDataRef = useRef(getAppData);
  getAppDataRef.current = getAppData;
  const copy = grantObjectCopy(module, t);
  const isAll = scope === 'all' || scope === 'condition';
  const conditionQuery = JSON.stringify(validQueryList(queryList));
  const serverSearch = Boolean(clientId && SERVER_SEARCH_APPS.has(clientId));
  const [query, setQuery] = useState('');
  const [appliedQuery, setAppliedQuery] = useState('');
  const [page, setPage] = useState(1);
  const [knownIds, setKnownIds] = useState<Set<string>>(new Set());
  const [liveRows, setLiveRows] = useState<Map<string, PickerRow>>(new Map());
  const [allRows, setAllRows] = useState<PickerRow[]>([]);
  const [allTotal, setAllTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [verified, setVerified] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const requestSeq = useRef(0);
  const specificRows = useMemo(
    () => uniqueGrantInstances(instances).map((row) => withLiveResource(row, liveRows.get(String(row.id || '')))),
    [instances, liveRows],
  );
  const showIp = copy.showIp && (
    isAll
      ? allRows.some((row) => row.ip)
      : specificRows.some((row) => row.ip)
  );
  const filteredSpecific = specificRows.filter((row) => {
    const needle = appliedQuery.trim().toLowerCase();
    if (!needle) {
      return true;
    }
    return (row.name || '').toLowerCase().includes(needle)
      || Boolean(row.ip && String(row.ip).toLowerCase().includes(needle));
  });
  const paged = isAll
    ? allRows
    : filteredSpecific.slice((page - 1) * DETAIL_PAGE_SIZE, page * DETAIL_PAGE_SIZE);
  const pagerTotal = isAll ? allTotal : filteredSpecific.length;

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    setQuery('');
    setAppliedQuery('');
    setPage(1);
    setAllRows([]);
    setAllTotal(0);
    if (isAll) {
      setKnownIds(new Set());
      setLiveRows(new Map());
      setVerified(true);
      setLoadError(false);
      return undefined;
    }
    if (!clientId || !formGroupId || !module || instances.length === 0) {
      setKnownIds(new Set());
      setLiveRows(new Map());
      setVerified(false);
      setLoadError(false);
      return undefined;
    }
    let cancelled = false;
    setVerified(false);
    setLoadError(false);
    void scanResourceRows(getAppDataRef.current, {
      app: clientId,
      module,
      childModule: subModule || '',
      groupId: formGroupId,
      ids: instances.map((row) => String(row.id || '')).filter(Boolean),
      signal: {
        get cancelled() {
          return cancelled;
        },
      },
    }).then((live) => {
      if (!cancelled) {
        setLiveRows(live);
        setKnownIds(new Set(live.keys()));
        setVerified(true);
      }
    }).catch(() => {
      if (!cancelled) {
        setKnownIds(new Set());
        setLiveRows(new Map());
        setVerified(false);
        setLoadError(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [clientId, formGroupId, instances.length, isAll, module, open, reloadKey, subModule]);

  useEffect(() => {
    if (!open || !isAll) {
      return undefined;
    }
    if (!clientId || !formGroupId || !module) {
      setAllRows([]);
      setAllTotal(0);
      setLoading(false);
      setLoadError(false);
      return undefined;
    }
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    let cancelled = false;
    setLoading(true);
    setLoadError(false);
    void getAppDataRef.current({
      params: {
        app: clientId,
        module,
        child_module: subModule || '',
        page,
        page_size: DETAIL_PAGE_SIZE,
        group_id: formGroupId,
        ...(serverSearch && appliedQuery.trim() ? { query: appliedQuery.trim() } : {}),
        ...(scope === 'condition' ? { query_list: conditionQuery } : {}),
      },
    }).then((data: { items?: Array<{ id?: string; name?: string; ip?: string }>; count?: number }) => {
      if (cancelled || requestSeq.current !== seq) {
        return;
      }
      const items = Array.isArray(data?.items) ? data.items : [];
      const mapped = items.map((item) => ({
        id: String(item.id),
        name: item.name || String(item.id),
        ip: item.ip,
      }));
      const needle = appliedQuery.trim().toLowerCase();
      const visible = !serverSearch && needle
        ? mapped.filter((row) => (
          (row.name || '').toLowerCase().includes(needle)
          || Boolean(row.ip && String(row.ip).toLowerCase().includes(needle))
        ))
        : mapped;
      setAllRows(visible);
      setAllTotal(Number(data?.count ?? visible.length));
      setLoading(false);
    }).catch(() => {
      if (!cancelled && requestSeq.current === seq) {
        setAllRows([]);
        setAllTotal(0);
        setLoadError(true);
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [appliedQuery, clientId, conditionQuery, formGroupId, isAll, module, open, page, reloadKey, scope, serverSearch, subModule]);

  return (
    <Modal
      open={open}
      title={title}
      width="min(720px, calc(100vw - 32px))"
      centered
      footer={null}
      destroyOnHidden
      onCancel={onClose}
    >
      {resourceType ? (
        <p className="mb-3 text-[13px] text-[var(--color-text-1)]">
          <span className="text-[var(--color-text-3)]">{t('system.permission.resourceTypeField', '资源类型')}：</span>
          {resourceType}
        </p>
      ) : null}
      <div className="mb-3 flex justify-end">
        <KeywordSearch
          allowClear
          className="w-60 max-w-full"
          placeholder={copy.searchPlaceholder}
          aria-label={copy.searchPlaceholder}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onSearch={(value) => {
            setQuery(value);
            setAppliedQuery(value);
            setPage(1);
          }}
        />
      </div>
      {isAll && !serverSearch ? (
        <p className="mb-2 text-xs text-[var(--color-text-3)]">
          {t('system.permission.searchCurrentPageOnly')}
        </p>
      ) : null}
      {loadError ? (
        <div className="mb-3 flex items-center justify-between gap-3">
          <p className="m-0 text-sm text-[var(--color-danger)]">{t('system.permission.resourceLoadFailedRetry', '资源加载失败，请重试')}</p>
          <Button onClick={() => setReloadKey((current) => current + 1)}>{t('common.retry', '重试')}</Button>
        </div>
      ) : null}
      <Spin spinning={loading}>
        <CustomTable
          rowKey={(row: GrantScopeInstance) => String(row.id)}
          size="small"
          dataSource={paged}
          locale={{ emptyText: t('system.permission.noMatchingResources', '未找到匹配的资源') }}
          pagination={{
            current: page,
            pageSize: DETAIL_PAGE_SIZE,
            total: pagerTotal,
            showSizeChanger: false,
            onChange: (next: number) => setPage(next),
          }}
          columns={[
            {
              title: copy.nameColumn,
              dataIndex: 'name',
              ellipsis: true,
              render: (name: string, row: GrantScopeInstance) => {
                const missing = !isAll && verified && !knownIds.has(String(row.id));
                const label = name || row.id || '—';
                const text = (
                  <span className={`block truncate ${missing ? 'text-[var(--color-text-3)]' : ''}`}>{label}</span>
                );
                if (!missing) {
                  return text;
                }
                return (
                  <Tooltip title={`${label}。${unavailableText(module, t)}`}>
                    {text}
                  </Tooltip>
                );
              },
            },
            ...(showIp ? [{
              title: t('system.permission.ip'),
              dataIndex: 'ip',
              width: 140,
              render: (ip: string | undefined, row: GrantScopeInstance) => (
                <span className={!isAll && verified && !knownIds.has(String(row.id)) ? 'text-[var(--color-text-3)]' : undefined}>
                  {ip || '—'}
                </span>
              ),
            }] : []),
            {
              title: t('system.permission.permissionField', '权限'),
              key: 'permission',
              width: 120,
              render: (_: unknown, row: GrantScopeInstance & { permission?: GrantPermission }) => (
                <span className={!isAll && verified && !knownIds.has(String(row.id)) ? 'text-[var(--color-text-3)]' : undefined}>
                  {permissionText(instancePermission(row, permission), t)}
                </span>
              ),
            },
          ]}
        />
      </Spin>
    </Modal>
  );
};

export default GrantResourceDetail;
