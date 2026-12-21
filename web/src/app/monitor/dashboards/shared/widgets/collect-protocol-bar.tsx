'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Dropdown } from 'antd';
import { DownOutlined } from '@ant-design/icons';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import type { FlowDashboardPlugin } from '../utils/flow-dashboard-route';
import { getDashboardDisplayModeFromParams } from '../utils/display-mode-route';
import {
  flowPluginCacheKey,
  getCachedFlowPlugins,
  setCachedFlowPlugins,
} from '../utils/flow-plugin-cache';
import {
  buildFlowViewSwitchUrl,
  FLOW_VIEW_LABELS,
  getAvailableFlowViews,
  isFlowViewSwitchContext,
  resolveCurrentFlowView,
  type FlowViewKind,
} from '../utils/flow-view-navigation';
import { normalizeDashboardKey } from '../utils';
import { useDashboardText } from '../utils/content-i18n';

export interface CollectProtocolBarProps {
  routeKey?: string;
  monitorObjectName?: string | null;
  monitorObjectId?: React.Key | null;
  instanceId?: React.Key | null;
  styles: {
    protocolBar?: string;
    protocolPill?: string;
    protocolPillText?: string;
    protocolPillSizer?: string;
    protocolCaret?: string;
  };
}

const FLOW_VIEW_ORDER: readonly FlowViewKind[] = ['snmp', 'netflow', 'sflow'];

/** 标题行里的采集切换：一个胶囊，菜单固定 SNMP / NetFlow / sFlow。 */
export function CollectProtocolBar({
  routeKey = '',
  monitorObjectName,
  monitorObjectId,
  instanceId,
  styles,
}: CollectProtocolBarProps) {
  const { dt } = useDashboardText();
  const router = useRouter();
  const searchParams = useSearchParams();
  const params = useParams<{ objectKey?: string }>();
  const activeRouteKey =
    normalizeDashboardKey(params?.objectKey) || normalizeDashboardKey(routeKey);
  const { isLoading } = useApiClient();
  const { getEffectivePlugins } = useMonitorApi();

  const resolvedMonitorObjectId =
    monitorObjectId != null
      ? String(monitorObjectId)
      : searchParams.get('monitorObjId') || '';
  const resolvedInstanceId =
    instanceId != null ? String(instanceId) : searchParams.get('instance_id') || '';
  const pluginCacheKey =
    resolvedMonitorObjectId && resolvedInstanceId
      ? flowPluginCacheKey(resolvedMonitorObjectId, resolvedInstanceId)
      : '';

  const [plugins, setPlugins] = useState<FlowDashboardPlugin[] | null>(() =>
    pluginCacheKey ? getCachedFlowPlugins(pluginCacheKey) ?? null : null,
  );
  const [pluginsLoading, setPluginsLoading] = useState(false);

  const resolvedObjectName = monitorObjectName || searchParams.get('name') || '';
  const isDashboardMode = getDashboardDisplayModeFromParams(searchParams) === 'dashboard';

  useEffect(() => {
    if (!pluginCacheKey) {
      setPlugins(null);
      setPluginsLoading(false);
      return;
    }

    const cached = getCachedFlowPlugins(pluginCacheKey);
    if (cached) {
      setPlugins(cached);
    }

    if (isLoading) return;

    let active = true;
    const silentRefresh = Boolean(cached);
    if (!silentRefresh) {
      setPluginsLoading(true);
    }

    const loadPlugins = async () => {
      try {
        const data = await getEffectivePlugins(resolvedMonitorObjectId, {
          instance_id: resolvedInstanceId,
        });
        if (!active) return;
        const next = Array.isArray(data) ? data : [];
        setCachedFlowPlugins(pluginCacheKey, next);
        setPlugins(next);
      } catch {
        if (!active) return;
        if (!silentRefresh) {
          setCachedFlowPlugins(pluginCacheKey, []);
          setPlugins([]);
        }
      } finally {
        if (active && !silentRefresh) {
          setPluginsLoading(false);
        }
      }
    };

    void loadPlugins();

    return () => {
      active = false;
    };
  }, [
    isLoading,
    pluginCacheKey,
    resolvedInstanceId,
    resolvedMonitorObjectId,
  ]);

  const resolvedPlugins = useMemo(() => plugins ?? [], [plugins]);

  const availableViews = useMemo(
    () => getAvailableFlowViews(resolvedPlugins),
    [resolvedPlugins],
  );
  const currentView = resolveCurrentFlowView(activeRouteKey);
  const inFlowContext = isFlowViewSwitchContext(activeRouteKey, resolvedObjectName);

  const awaitingPlugins =
    Boolean(pluginCacheKey)
    && (plugins === null || pluginsLoading);
  const available = useMemo(() => new Set(availableViews), [availableViews]);
  const options = useMemo(
    () => FLOW_VIEW_ORDER.map((view) => ({
      value: view,
      label: dt(FLOW_VIEW_LABELS[view]),
      disabled: view !== currentView && (awaitingPlugins || !available.has(view)),
    })),
    [available, awaitingPlugins, currentView, dt],
  );

  const shouldRenderBar = isDashboardMode && inFlowContext && Boolean(currentView);
  if (!shouldRenderBar || !currentView) return null;

  const onChange = (value: FlowViewKind) => {
    if (value === currentView) return;
    if (options.some((item) => item.value === value && item.disabled)) return;
    const url = buildFlowViewSwitchUrl(value, {
      monitorObjectName: resolvedObjectName,
      searchParams,
    });
    if (url) router.push(url);
  };

  return (
    <div
      className={styles.protocolBar}
      role="region"
      aria-label={dt('采集视图切换')}
      aria-busy={pluginsLoading}
    >
      <Dropdown
        trigger={['click']}
        menu={{
          selectable: true,
          selectedKeys: [currentView],
          items: options.map((item) => ({
            key: item.value,
            label: item.label,
            disabled: item.disabled,
          })),
          onClick: ({ key }) => onChange(key as FlowViewKind),
        }}
      >
        <button
          type="button"
          className={styles.protocolPill}
          aria-haspopup="menu"
          aria-label={dt('采集协议')}
        >
          <span className={styles.protocolPillText}>
            <span>{dt(FLOW_VIEW_LABELS[currentView])}</span>
            {FLOW_VIEW_ORDER.map((view) => (
              <span key={view} className={styles.protocolPillSizer} aria-hidden="true">
                {dt(FLOW_VIEW_LABELS[view])}
              </span>
            ))}
          </span>
          <DownOutlined className={styles.protocolCaret} aria-hidden="true" />
        </button>
      </Dropdown>
    </div>
  );
}

/** @deprecated 使用 CollectProtocolBar */
export const FlowViewSwitch = CollectProtocolBar;
export type FlowViewSwitchProps = CollectProtocolBarProps;
