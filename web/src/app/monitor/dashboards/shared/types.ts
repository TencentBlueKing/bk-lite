import { ComponentType } from 'react';
import { ChartData } from '@/app/monitor/types';
import type { MetricUnit as WidgetMetricUnit } from '@/app/monitor/components/monitor-dashboard-widgets/types';

export type ProfessionalDashboardComponent = ComponentType;

/** 轻量元数据：供权限/URL/侧栏使用，不绑定组件，避免拖入仪表盘图。 */
export interface ProfessionalDashboardMetaItem {
  key: string;
  aliases?: string[];
  groupKey: string;
  objectName: string;
  objectDisplayName?: string;
  inheritedPermissionPath?: string;
}

export interface ProfessionalDashboardRegistryItem extends ProfessionalDashboardMetaItem {
  component: ProfessionalDashboardComponent;
}

export type { CompareFavorableDirection, EnumMetricOption, MetricEnumMap } from '@/app/monitor/components/monitor-dashboard-widgets/types';

export type MetricUnit = WidgetMetricUnit | 'Bps' | 'pps' | 'tpm';

export interface BaseMetricConfig {
  name: string;
  display_name: string;
  description: string;
  unit: MetricUnit;
  query: string;
  color: string;
  dimensions?: Array<{ name: string; description?: string; [key: string]: unknown }>;
}

export interface MetricSeriesBase extends BaseMetricConfig {
  viewData: ChartData[];
  loadState: 'success' | 'error';
}

export interface GuideItem {
  label: string;
  detail: string;
}

export interface CollectionStatusResult {
  label: string;
  tagColor?: 'success' | 'warning' | 'error';
  accentColor?: string;
  summary?: string;
  detail: string;
}

export interface PeriodCompare {
  direction: 'up' | 'down' | 'flat';
  value: string;
}


export interface TrendLegendItem {
  label: string;
  color: string;
  primary?: boolean;
  dashed?: boolean;
}
