import { OBJECT_DEFAULT_ICON } from '@/app/monitor/constants';
import { encodeInstanceIdValuesParam } from '@/app/monitor/dashboards/shared/utils/instance';
import { withDashboardReturnContext } from '@/app/monitor/dashboards/shared/utils/return-navigation';
import { resolveEntryDashboardUrl } from '@/app/monitor/dashboards/shared/utils/flow-dashboard-route';
import {
  monitorAlertListHref,
  monitorInstanceDetailHref,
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

/**
 * Monitor-caliber alert list, the same source as the node badge count.
 * monitorId is the MonitorInstance id, which MonitorAlert.monitor_instance_id
 * stores verbatim, so the page's instanceId filter matches exactly. objId is
 * optional: without it the page falls back to the "all" object node.
 * Empty monitorId yields no href.
 */
export function buildAlarmHref(monitorId: string, monitorObjectId?: string): string {
  return monitorAlertListHref(monitorId, monitorObjectId);
}

export function buildMonitorDetailHref(input: MonitorDetailLinkInput): string {
  const params = new URLSearchParams({
    monitorObjId: input.monitorObjectId,
    name: input.name,
    monitorObjDisplayName: input.displayName,
    icon: input.icon || OBJECT_DEFAULT_ICON,
    instance_id: input.instanceId,
    instance_name: input.instanceName,
    instance_id_values: encodeInstanceIdValuesParam(input.instanceIdValues),
    instance_id_keys: input.instanceIdKeys.length ? input.instanceIdKeys.join(',') : 'instance_id',
  });
  const withReturn = withDashboardReturnContext(params, {
    objectId: input.monitorObjectId,
    objectName: input.displayName || input.name,
  });
  const professional = resolveEntryDashboardUrl({
    monitorObjectName: input.name,
    monitorObjectDisplayName: input.displayName,
    instancePlugins: input.plugins,
    queryString: withReturn.toString(),
  });
  return professional || `/monitor/view/detail?${withReturn.toString()}`;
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

/** Detail page keyed only by monitor instance id. Landing page explains a miss. */
export function buildMonitorInstanceFallbackHref(monitorId: string): string {
  return monitorInstanceDetailHref(monitorId);
}

/**
 * Professional dashboard or metric detail when the context resolved,
 * otherwise the instance-id detail page. Never empty while monitorId exists.
 */
export function buildEmbeddedMonitorHref(
  monitorId: string,
  context: MonitorLinkContext | null,
): string {
  return buildMonitorHrefFromContext(context) || buildMonitorInstanceFallbackHref(monitorId);
}

/** Alert list for this instance. Object id is included only after it resolves. */
export function buildEmbeddedAlarmHref(
  monitorId: string,
  monitorObjectId?: string,
): string {
  return buildAlarmHref(monitorId, monitorObjectId);
}
