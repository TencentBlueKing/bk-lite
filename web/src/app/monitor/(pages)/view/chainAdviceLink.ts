import { buildMonitorStrategyDetailUrl } from '@/app/monitor/utils/policyRouteUtils';
import { MenuItem } from '@/types/index';
import { isPathCoveredByMenus } from '@/utils/menuHelpers';

export interface ChainAdviceLink {
  item_index?: number;
  kind?: string;
  purpose?: string;
  title?: string;
  node_id?: string | number | null;
  node_ip?: string;
  cloud_region_id?: string | number | null;
  policy_id?: string | number | null;
  policy_name?: string;
  instance_id?: string | number | null;
  instance_name?: string;
  monitor_object_id?: string | number | null;
  monitor_object_name?: string;
}

type LinkTranslate = (
  key: string,
  fallback?: string,
  values?: Record<string, string | number>
) => string;

const NODE_LOCATE_PURPOSES = new Set(['locate', 'start', 'reinstall', 'refresh']);

const filled = (value: unknown) => value != null && String(value).trim() !== '';

export function adviceLinkPath(href: string) {
  return href.split(/[?#]/, 1)[0] || '/';
}

export function adviceLinkIsVisible(link: ChainAdviceLink, menus: MenuItem[]) {
  const href = adviceLinkHref(link);
  if (!href || !isPathCoveredByMenus(adviceLinkPath(href), menus)) return null;
  return href;
}

function nodeDisplayName(link: ChainAdviceLink) {
  const title = String(link.title || '').trim();
  const ip = String(link.node_ip || '').trim();
  const suffix = ip ? ` · ${ip}` : '';
  if (suffix && title.endsWith(suffix)) return title.slice(0, -suffix.length);
  return title;
}

export function adviceLinkHref(link: ChainAdviceLink): string | null {
  if (link.kind === 'node') {
    if (!filled(link.node_id) || !filled(link.cloud_region_id)) return null;
    const purpose = String(link.purpose || '');
    if (purpose !== 'log' && purpose !== 'status' && !NODE_LOCATE_PURPOSES.has(purpose)) return null;
    const params = new URLSearchParams({
      cloud_region_id: String(link.cloud_region_id),
      node_id: String(link.node_id),
    });
    const ip = String(link.node_ip || '').trim();
    if (ip) params.set('node_ip', ip);
    if (purpose === 'log') params.set('panel', 'log');
    if (purpose === 'status') params.set('panel', 'status');
    return `/node-manager/cloudregion/node?${params.toString()}`;
  }
  if (link.kind === 'asset_config' || link.kind === 'asset_reassign') {
    if (!filled(link.instance_id) || !filled(link.monitor_object_id)) return null;
    const params = new URLSearchParams({
      objId: String(link.monitor_object_id),
      instance_id: String(link.instance_id),
    });
    const instanceName = String(link.instance_name || '').trim();
    if (instanceName) params.set('instance_name', instanceName);
    if (link.kind === 'asset_reassign') params.set('action', 'reassign');
    return `/monitor/integration/asset?${params.toString()}`;
  }
  if (link.kind === 'policy') {
    if (!filled(link.policy_id) || !filled(link.monitor_object_id)) return null;
    return buildMonitorStrategyDetailUrl('edit', {
      monitorObjId: link.monitor_object_id as string | number,
      monitorName: link.monitor_object_name || '',
      id: link.policy_id as string | number,
      name: link.policy_name || '',
    });
  }
  if (link.kind === 'policy_create') {
    if (!filled(link.monitor_object_id)) return null;
    return buildMonitorStrategyDetailUrl('add', {
      monitorObjId: link.monitor_object_id as string | number,
      monitorName: link.monitor_object_name || '',
    });
  }
  if (link.kind === 'policy_group') {
    if (!filled(link.monitor_object_id)) return null;
    return `/monitor/event/policy-group?${new URLSearchParams({
      objId: String(link.monitor_object_id),
    }).toString()}`;
  }
  if (link.kind === 'channel') return '/system-manager/channel';
  return null;
}

export function adviceLinkLabel(link: ChainAdviceLink, t: LinkTranslate): string | null {
  if (!adviceLinkHref(link)) return null;
  if (link.kind === 'node') {
    const name = nodeDisplayName(link);
    if (link.purpose === 'locate') return String(link.title || name);
    if (link.purpose === 'start') return t('monitor.views.chainAdviceNodeStart', '', { name });
    if (link.purpose === 'reinstall') return t('monitor.views.chainAdviceNodeReinstall', '', { name });
    if (link.purpose === 'refresh') return name;
    if (link.purpose === 'log') {
      const key = link.item_index === 1
        ? 'monitor.views.chainAdviceNodeCollectorLog'
        : 'monitor.views.chainAdviceNodeLog';
      return t(key, '', { name });
    }
    if (link.purpose === 'status') return t('monitor.views.chainAdviceNodeStatus', '', { name });
    return null;
  }
  if (link.kind === 'asset_reassign') return t('monitor.views.chainAdviceReassign');
  if (link.kind === 'asset_config') return t('monitor.views.chainAdviceConfig');
  if (link.kind === 'policy') return link.policy_name || '';
  if (link.kind === 'policy_group') return t('monitor.views.chainAdvicePolicyGroup');
  if (link.kind === 'policy_create') return t('monitor.views.chainAdvicePolicyCreate');
  if (link.kind === 'channel') return t('monitor.views.chainAdviceChannel');
  return null;
}
