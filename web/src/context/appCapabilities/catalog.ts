import type { AppCapabilityModule } from './types';
import type { AppWidgetKey, AppWidgetLoader } from './widgets';

type CapabilityEntry = AppCapabilityModule & { widgets?: Record<string, AppWidgetLoader> };

// 独立打包时缺少的入口由 tsconfig 解析到 unavailable.ts，与未授权时一样不提供扩展。
function optional(load: () => Promise<CapabilityEntry | { unavailable: true }>) {
  return async () => {
    const api = await load();
    return 'unavailable' in api ? null : api;
  };
}

export const APP_CAPABILITY_LOADERS = {
  alarm: optional(() => import('@/app/alarm/capability')),
  cmdb: optional(() => import('@/app/cmdb/capability')),
  monitor: optional(() => import('@/app/monitor/capability')),
  'ops-analysis': optional(() => import('@/app/ops-analysis/capability')),
  log: optional(() => import('@/app/log/capability')),
  node: optional(() => import('@/app/node-manager/capability')),
  apm: optional(() => import('@/app/apm/capability')),
};

export type AppCapabilityName = keyof typeof APP_CAPABILITY_LOADERS;
export type AppCapabilityApi<K extends AppCapabilityName> = AppCapabilityModule & {
  widgets?: Partial<Record<Extract<AppWidgetKey, `${K}.${string}`>, AppWidgetLoader>>;
};

export const APP_CAPABILITY_NAMES = Object.keys(APP_CAPABILITY_LOADERS) as AppCapabilityName[];
