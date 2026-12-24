'use client';

import React from 'react';
import { Button } from 'antd';
import { useScreenAwareRouter } from '@/console-layout';
import useBtnPermissions from '@/hooks/usePermissions';
import { useTranslation } from '@/utils/i18n';
import { toMonitorIdString } from '@/app/monitor/utils/monitorIds';

/**
 * 集成列表卡片上的「接入」按钮使用
 * `<Permission requiredPermissions={['Setting']}>`，且不传 permissionPath，
 * 因此实际读取当前路由 `/monitor/integration/list` 的 Setting。
 * 视图页不在该路由上，这里显式沿用同一路径和同一操作，不另造权限。
 */
export const INTEGRATION_LIST_PATH = '/monitor/integration/list';
export const INTEGRATION_ACCESS_PERMISSION = 'Setting';

export function useCanAccessIntegration(): boolean {
  const { hasPermission } = useBtnPermissions(INTEGRATION_LIST_PATH);
  return hasPermission([INTEGRATION_ACCESS_PERMISSION]);
}

export function buildIntegrationListHref(objectId?: React.Key | null): string {
  const id = toMonitorIdString(objectId).trim();
  if (!id) return INTEGRATION_LIST_PATH;
  const params = new URLSearchParams({ objId: id });
  return `${INTEGRATION_LIST_PATH}?${params.toString()}`;
}

export function hasActiveInstanceQuery(query: {
  searchText?: string;
  unassignedOnly?: boolean;
  colony?: readonly string[];
  node?: string | null;
  columnFilters?: Record<string, readonly string[] | undefined>;
}): boolean {
  if (query.searchText?.trim()) return true;
  if (query.unassignedOnly) return true;
  if (query.colony?.length) return true;
  if (query.node) return true;
  return Object.values(query.columnFilters || {}).some((values) =>
    Boolean(values?.length)
  );
}

export function GoToIntegrationButton({
  objectId,
  variant = 'default',
}: {
  objectId?: React.Key | null;
  variant?: 'default' | 'primary' | 'link';
}) {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const canAccess = useCanAccessIntegration();
  if (!canAccess) return null;
  const href = buildIntegrationListHref(objectId);
  const label = t('monitor.views.goToIntegration');
  if (variant === 'link') {
    return (
      <a
        href={href}
        className="inline-flex shrink-0 items-center gap-1 text-sm text-[var(--color-link)] hover:text-[var(--color-primary)]"
        onClick={(event) => {
          event.preventDefault();
          router.push(href);
        }}
      >
        {label}
        <span aria-hidden="true">↗</span>
      </a>
    );
  }
  return (
    <Button
      type={variant === 'primary' ? 'primary' : 'default'}
      onClick={() => router.push(href)}
    >
      {label}
    </Button>
  );
}
