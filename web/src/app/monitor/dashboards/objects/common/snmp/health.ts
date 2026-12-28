'use client';

import { isMetricVisible, resolveCapability, type ObjectType } from '../../../shared/capability-matrix';
import type { SimpleDashboardConfig } from '../simple-dashboard-core';
import { useSnmpDevice } from './dashboard';

export function useHealthDashboard(config: SimpleDashboardConfig, type: ObjectType) {
  const device = useSnmpDevice(config);
  const resolved = resolveCapability(type, device.idText);

  // 品牌未命中时保留完整面板。命中时区分暂缺数据与不支持的指标。
  return {
    ...device,
    resolved,
    brandLabel: device.brandLabel ?? '通用 SNMP',
    isVisible: (metric: string, hasData: boolean) =>
      !resolved.matched || isMetricVisible(resolved, type, metric, hasData)
  };
}
