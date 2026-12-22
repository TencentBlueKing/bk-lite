import type { AppCapabilityName } from './catalog';

export type AppWidgetLoader = () => Promise<{ default: unknown }>;

const APP_WIDGET_APP = {
  'monitor.monitorView': 'monitor',
  'monitor.alertList': 'monitor',
  'monitor.monitorPolicy': 'monitor',
  'cmdb.baseInfo': 'cmdb',
  'cmdb.assetChange': 'cmdb',
  'ops-analysis.homepage': 'ops-analysis',
  'ops-analysis.relatedTopology': 'ops-analysis',
  'log.alertRawLog': 'log',
  'node.nodeStatus': 'node',
  'apm.serviceOverview': 'apm',
  'apm.callChain': 'apm',
} as const satisfies Record<string, AppCapabilityName>;

export type AppWidgetKey = keyof typeof APP_WIDGET_APP;
export const APP_WIDGET_KEYS = Object.keys(APP_WIDGET_APP) as readonly AppWidgetKey[];

export const appNameForWidgetKey = (key: AppWidgetKey): AppCapabilityName =>
  APP_WIDGET_APP[key];

export const resolveWidgetLoader = (
  api: unknown,
  key: AppWidgetKey,
): AppWidgetLoader | null => {
  if (!api || typeof api !== 'object') {
    return null;
  }
  const widgets = (api as { widgets?: Record<string, unknown> }).widgets;
  const loader = widgets?.[key];
  return typeof loader === 'function' ? (loader as AppWidgetLoader) : null;
};
