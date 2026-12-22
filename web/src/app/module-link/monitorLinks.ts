import { buildMonitorDetailHref } from '@bk-lite/monitor-navigation';
import { monitorInstanceDetailHref } from '@/utils/embeddedModuleHref';

export { buildMonitorDetailHref };
export {
  monitorAlertListHref as buildAlarmHref,
  monitorAlertListHref as buildEmbeddedAlarmHref,
  monitorInstanceDetailHref as buildMonitorInstanceFallbackHref,
} from '@/utils/embeddedModuleHref';

export interface MonitorDetailLinkInput {
  monitorObjectId: string;
  name: string;
  displayName: string;
  icon?: string;
  instanceId: string;
  instanceName: string;
  instanceIdValues: string[];
  instanceIdKeys: string[];
  plugins?: Array<{ collect_type?: string; name?: string }>;
}

export interface MonitorLinkContext {
  monitorObject?: unknown;
  monitorName: string;
  objects?: Array<{ display_name?: string; icon?: string }>;
  form?: {
    instance_id?: string;
    instance_name?: string;
    instance_id_values?: string[];
    instance_id_keys?: string[];
  };
  linkPlugins?: Array<{ collect_type?: string; name?: string }>;
}

/** Monitor object id carried by the resolved context; empty while unresolved or malformed. */
export function monitorObjectIdFromContext(context: MonitorLinkContext | null): string {
  const rawObject = context?.monitorObject;
  return typeof rawObject === 'string' || typeof rawObject === 'number' || typeof rawObject === 'bigint'
    ? String(rawObject).trim()
    : '';
}

/**
 * Empty when the monitor instance was not resolved.
 * Embed hosts that must stay visible use buildEmbeddedMonitorHref instead.
 */
export function buildMonitorHrefFromContext(context: MonitorLinkContext | null): string {
  const instanceId = context?.form?.instance_id?.trim() || '';
  const monitorObjectId = monitorObjectIdFromContext(context);
  if (!context || !instanceId || !monitorObjectId) return '';
  const object = context.objects?.[0];
  const values = context.form?.instance_id_values?.filter((value) => value.trim()) ?? [];
  const keys = context.form?.instance_id_keys?.filter((value) => value.trim()) ?? [];
  return buildMonitorDetailHref({
    monitorObjectId,
    name: context.monitorName,
    displayName: object?.display_name || context.monitorName,
    icon: object?.icon,
    instanceId,
    instanceName: context.form?.instance_name?.trim() || instanceId,
    instanceIdValues: values.length ? values : [instanceId],
    instanceIdKeys: keys.length ? keys : ['instance_id'],
    plugins: context.linkPlugins,
  });
}

/**
 * Professional dashboard or metric detail when the context resolved,
 * otherwise the instance-id detail page. Never empty while monitorId exists.
 */
export function buildEmbeddedMonitorHref(
  monitorId: string,
  context: MonitorLinkContext | null,
): string {
  return buildMonitorHrefFromContext(context) || monitorInstanceDetailHref(monitorId);
}
