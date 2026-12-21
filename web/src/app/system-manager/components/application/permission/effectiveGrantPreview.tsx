'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Empty, Spin, Tooltip } from 'antd';
import { CloseOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import { useRoleApi } from '@/app/system-manager/api/application';
import { useTranslation } from '@/utils/i18n';
import { USER_FORM_NOTICE, USER_FORM_NOTICE_ICON, USER_ROLE_PREVIEW_WIDTH, USER_RULE_FORM_DRAWER_WIDTH } from '@/app/system-manager/components/user/userDrawerVisual';
import type { PermissionLeaf } from '@/app/system-manager/utils/permissionTreeUtils';
import {
  EFFECTIVE_PREVIEW_LIMIT,
  mergeEffectiveGrants,
  type GrantPermission,
  type PickerRow,
  type ResourceGrant,
} from '@/app/system-manager/utils/grantEditor';

interface EffectiveGrantPreviewProps {
  open: boolean;
  grants: ResourceGrant[];
  leaf: PermissionLeaf | null;
  clientId: string | null;
  formGroupId?: string;
  onClose: () => void;
}

function permissionLabel(permission: GrantPermission, t: (key: string) => string): string {
  return permission === 'operate'
    ? t('system.permission.viewAndOperate')
    : t('system.permission.viewOnly');
}

const EffectiveGrantPreview: React.FC<EffectiveGrantPreviewProps> = ({
  open,
  grants,
  leaf,
  clientId,
  formGroupId,
  onClose,
}) => {
  const { t } = useTranslation();
  const { getAppData } = useRoleApi();
  const getAppDataRef = useRef(getAppData);
  getAppDataRef.current = getAppData;
  const [population, setPopulation] = useState<PickerRow[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(false);
  const hasAll = grants.some((grant) => grant.scope === 'all');
  const grantKey = grants.map((grant) => `${grant.key}:${grant.scope}:${grant.permission}:${grant.instances.map((row) => row.id).join(',')}`).join('|');

  useEffect(() => {
    const moduleName = leaf?.module || '';
    const subModule = leaf?.subModule || '';
    if (!open) {
      return undefined;
    }
    if (!hasAll || !moduleName || !clientId || !formGroupId) {
      setPopulation([]);
      setTruncated(false);
      setLoading(false);
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    getAppDataRef.current({
      params: {
        app: clientId,
        module: moduleName,
        child_module: subModule,
        page: 1,
        page_size: EFFECTIVE_PREVIEW_LIMIT,
        group_id: formGroupId,
      },
    }).then((data: { items?: PickerRow[]; count?: number }) => {
      if (cancelled) {
        return;
      }
      const items = Array.isArray(data?.items) ? data.items : [];
      const count = Number(data?.count ?? items.length);
      setPopulation(items.map((item) => ({
        id: String(item.id),
        name: item.name || String(item.id),
        ip: item.ip,
      })));
      setTruncated(count > items.length);
    }).catch(() => {
      if (!cancelled) {
        setPopulation([]);
        setTruncated(false);
      }
    }).finally(() => {
      if (!cancelled) {
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [clientId, formGroupId, grantKey, hasAll, leaf?.module, leaf?.subModule, open]);

  const merged = useMemo(() => mergeEffectiveGrants(grants, hasAll ? population : [], {
    allLabel: t('system.permission.allInstances'),
    populationComplete: hasAll && !loading && !truncated,
  }), [grants, hasAll, loading, population, t, truncated]);

  if (!open || typeof document === 'undefined') {
    return null;
  }

  const futureText = merged.futurePermission
    ? t('system.permission.futureInstancesHit', '以后新增的实例会命中「全部实例」，权限为{permission}。', {
      permission: permissionLabel(merged.futurePermission, t),
    })
    : '';

  return createPortal(
    <aside
      className="fixed inset-y-0 z-[1200] flex flex-col border-r border-[var(--color-border-1)] bg-[var(--color-bg)]"
      style={{
        right: USER_RULE_FORM_DRAWER_WIDTH,
        width: `min(${USER_ROLE_PREVIEW_WIDTH}px, calc(100vw - ${USER_RULE_FORM_DRAWER_WIDTH}px))`,
      }}
      data-testid="effective-grant-preview"
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-[var(--color-border-1)] px-4 py-3">
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-[var(--color-text-1)]">
          {t('system.permission.mergedGrantTitle')}
        </span>
        <button
          type="button"
          className="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center border-0 bg-transparent p-0 text-[var(--color-text-3)] hover:text-[var(--color-text-1)]"
          aria-label={t('common.close')}
          onClick={onClose}
        >
          <CloseOutlined />
        </button>
      </div>
      <div className="shrink-0 px-4 pt-2">
        <p className={USER_FORM_NOTICE}>
          <ExclamationCircleOutlined aria-hidden className={USER_FORM_NOTICE_ICON} />
          <span>{t('system.permission.mergedGrantHint')}</span>
        </p>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-4 pb-4">
        <Spin spinning={loading}>
          {grants.length === 0 || merged.rows.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <div className="grid grid-cols-[1fr_auto] overflow-hidden text-[var(--color-text-1)]">
              <span className="border-b border-[var(--ant-table-border-color,var(--color-border))] bg-[var(--ant-table-header-bg,#fafafa)] px-3 py-1.5 pr-3 text-sm font-semibold text-[var(--ant-table-header-color,var(--color-text-1))]">
                {t('system.permission.previewInstance')}
              </span>
              <span className="border-b border-[var(--ant-table-border-color,var(--color-border))] bg-[var(--ant-table-header-bg,#fafafa)] px-3 py-1.5 text-sm font-semibold text-[var(--ant-table-header-color,var(--color-text-1))]">
                {t('system.permission.actions')}
              </span>
              {merged.rows.map((row) => {
                const sourceLine = t('system.permission.grantSource', '来自：{sources}', {
                  sources: row.sources.join('、'),
                });
                return (
                  <React.Fragment key={row.id}>
                    <div className="min-w-0 border-b border-[var(--color-border-2)] px-3 py-2 pr-3 text-[13px]">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="truncate">{row.name}</span>
                        {row.missing ? (
                          <span className="shrink-0 text-xs text-[var(--color-warning)]">
                            {t('system.permission.instanceNotInOrg')}
                          </span>
                        ) : null}
                      </div>
                      <Tooltip title={sourceLine} zIndex={1300}>
                        <div className="min-w-0 truncate text-xs text-[var(--color-text-3)]">{sourceLine}</div>
                      </Tooltip>
                    </div>
                    <div className="flex items-center whitespace-nowrap border-b border-[var(--color-border-2)] px-3 text-[13px]">
                      {permissionLabel(row.permission, t)}
                    </div>
                  </React.Fragment>
                );
              })}
            </div>
          )}
          {futureText ? (
            <p className="m-0 mt-3 text-xs leading-5 text-[var(--color-text-3)]">{futureText}</p>
          ) : null}
          {truncated ? (
            <p className="m-0 mt-2 text-xs leading-5 text-[var(--color-text-3)]">
              {t('system.permission.previewTruncated', '只列出前 {count} 台。', {
                count: String(population.length),
              })}
            </p>
          ) : null}
        </Spin>
      </div>
    </aside>,
    document.body,
  );
};

export default EffectiveGrantPreview;
