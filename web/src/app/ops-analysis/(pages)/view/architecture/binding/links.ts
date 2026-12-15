export {
  buildAlarmHref,
  buildEmbeddedAlarmHref,
  buildEmbeddedMonitorHref,
  buildMonitorDetailHref,
  buildMonitorHrefFromContext,
  buildMonitorInstanceFallbackHref,
  monitorObjectIdFromContext,
  type MonitorDetailLinkInput,
  type MonitorLinkContext,
} from '@/app/monitor/utils/embeddedObjectLink';

import type { MonitorLinkContext } from '@/app/monitor/utils/embeddedObjectLink';

/** collect_type is read from the monitor effective_plugins payload on the architecture side. */
export interface ArchitectureEffectivePlugin {
  collect_type?: string;
  name?: string;
}

export function readArchitectureEffectivePlugins(raw: unknown): ArchitectureEffectivePlugin[] {
  if (!Array.isArray(raw)) return [];
  const plugins: ArchitectureEffectivePlugin[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const record = item as Record<string, unknown>;
    const plugin: ArchitectureEffectivePlugin = {};
    if (typeof record.collect_type === 'string') plugin.collect_type = record.collect_type;
    if (typeof record.name === 'string') plugin.name = record.name;
    plugins.push(plugin);
  }
  return plugins;
}

export interface ArchitectureMonitorLinkPayload {
  monitor_object?: {
    id?: string | number;
    name?: string;
    display_name?: string;
    icon?: string;
    instance_id_keys?: string[];
  } | null;
  instance?: {
    instance_id?: string;
    instance_name?: string;
    name?: string;
    instance_id_values?: string[];
    instance_id_keys?: string[];
  } | null;
  plugins?: unknown;
}

/**
 * Map the ops-analysis monitor_link payload onto the context the detail links
 * already use. form.instance_id stays the requested monitor id.
 */
export function monitorLinkContextFromPayload(
  monitorId: string,
  payload: ArchitectureMonitorLinkPayload | null | undefined,
): MonitorLinkContext | null {
  const id = monitorId.trim();
  const object = payload?.monitor_object;
  const instance = payload?.instance;
  if (!id || object?.id == null || !instance) return null;
  const instanceName = String(instance.instance_name || instance.name || id);
  const instanceIdKeys =
    Array.isArray(instance.instance_id_keys) && instance.instance_id_keys.length
      ? instance.instance_id_keys
      : Array.isArray(object.instance_id_keys) && object.instance_id_keys.length
        ? object.instance_id_keys
        : ['instance_id'];
  return {
    monitorObject: object.id,
    monitorName: String(object.name || object.display_name || ''),
    objects: [
      {
        display_name: String(object.display_name || object.name || ''),
        icon: object.icon,
      },
    ],
    form: {
      instance_id: id,
      instance_name: instanceName,
      instance_id_values:
        Array.isArray(instance.instance_id_values) && instance.instance_id_values.length
          ? instance.instance_id_values
          : [id],
      instance_id_keys: instanceIdKeys,
    },
    linkPlugins: readArchitectureEffectivePlugins(payload?.plugins),
  };
}
