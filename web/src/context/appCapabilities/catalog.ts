import type { AppCapabilityModule } from './types';
import type { AppWidgetKey, AppWidgetLoader } from './widgets';

const providers = {
  alarm: 'alarm',
  cmdb: 'cmdb',
  monitor: 'monitor',
  'ops-analysis': 'ops-analysis',
  log: 'log',
  node: 'node-manager',
  apm: 'apm',
} as const;

export type AppCapabilityName = keyof typeof providers;
export type AppCapabilityApi<K extends AppCapabilityName> = AppCapabilityModule & {
  widgets?: Partial<Record<Extract<AppWidgetKey, `${K}.${string}`>, AppWidgetLoader>>;
};

export const APP_CAPABILITY_NAMES = Object.keys(providers) as AppCapabilityName[];

// 只收集实际存在的能力入口，缺少的产品由现有授权加载器返回不可用。
const load = (directory: string) => import(`../../app/${directory}/capability.ts`);
export const APP_CAPABILITY_LOADERS = Object.fromEntries(
  APP_CAPABILITY_NAMES.map((key) => [key, () => load(providers[key])]),
) as { [K in AppCapabilityName]: () => Promise<AppCapabilityApi<K>> };
