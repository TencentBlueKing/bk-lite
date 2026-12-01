import { normalizeDashboardKey } from './utils';
import { encodeInstanceIdValuesParam } from './utils/instance';

export interface LinkedHostCandidate {
  instanceId: string;
  name: string;
  nodeId: string;
  ip: string;
  instanceIdValues: string[];
  instanceIdKeys: string[];
  monitorObjectId: string;
}

export interface LinkedInstanceRef {
  nodeId: string;
  ip: string;
}

/** 顶栏槽位文案。有主机关联时是「所属主机」+ 名称；对不上时整段写成「无所属主机」。 */
export const LINKED_HOST_LABEL_ID = 'monitor.dashboards.text.mysqlCategoryHost';
export const LINKED_HOST_LABEL = '所属主机';
export const LINKED_HOST_UNLINKED_ID = 'monitor.dashboards.text.mysqlCategoryHostUnlinked';
export const LINKED_HOST_UNLINKED = '无所属主机';

const readableHostName = (name: string) => {
  const text = name.trim();
  return text && text !== '--' ? text : '';
};

const IPV4_PART = '(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)';
const IPV4 = `${IPV4_PART}(?:\\.${IPV4_PART}){3}`;
const IPV4_ADDRESS = new RegExp(`^${IPV4}$`);
const IPV4_WITH_PORT = new RegExp(`^${IPV4}:\\d{1,5}$`);
const IPV6_ADDRESS = /^(?:[0-9a-f]{1,4}:){2,7}[0-9a-f]{0,4}$/i;
const IPV6_BRACKET = /^\[[0-9a-f:]+\](?::\d{1,5})?$/i;

/** 整段就是 IP 或 IP:端口。主机名里夹着 IP（如 k8s-node-10.10.26.213）不是裸地址。 */
export const isBareHostAddress = (value: string) => {
  const text = value.trim();
  if (!text) return false;
  return IPV4_ADDRESS.test(text)
    || IPV4_WITH_PORT.test(text)
    || IPV6_ADDRESS.test(text)
    || IPV6_BRACKET.test(text);
};

const ipv4Of = (value: string) => {
  const text = value.trim();
  if (IPV4_ADDRESS.test(text)) return text;
  const withPort = text.match(new RegExp(`^(${IPV4}):\\d{1,5}$`));
  return withPort?.[1] || '';
};

/**
 * 槽位和下拉第二行只留主机名。
 * `web-01 (10.0.0.1:9100)` 收成 web-01；整段是裸 IP 或 IP:端口则没有可展示的主机名。
 */
export const hostDisplayName = (name: string) => {
  let text = name.trim();
  if (!text || text === '--') return '';
  const wrapped = text.match(/^(.*?)\s*\(([^()]*)\)\s*$/);
  if (wrapped && isBareHostAddress(wrapped[2].trim())) {
    text = wrapped[1].trim();
  }
  if (!text || text === '--' || isBareHostAddress(text)) return '';
  return text;
};

/** 悬停用的 IP。优先主机 IP，其次从名称里的地址括号或实例地址取出。没有就不编造。 */
export const linkedHostHoverIp = (
  host: { ip?: string; name?: string } | null | undefined,
  instanceAddress?: string
) => {
  const direct = ipv4Of(host?.ip || '') || ipv4Of(instanceAddress || '');
  if (direct) return direct;
  const wrapped = (host?.name || '').trim().match(/\(([^()]*)\)\s*$/);
  return ipv4Of(wrapped?.[1] || '') || ipv4Of(host?.name || '');
};

export interface HostIdentityLine {
  field: 'hostname' | 'ip';
  text: string;
}

/** 悬浮里的两行。空字段不占行；主机名和 IP 相同也各写一行，避免丢掉字段。 */
export const hostIdentityLines = (
  hostname: string,
  ip: string,
  labels: { hostname: string; ip: string } = { hostname: '主机名：', ip: 'IP：' }
): HostIdentityLine[] => {
  const name = hostname.trim();
  const address = ip.trim();
  const lines: HostIdentityLine[] = [];
  if (name) lines.push({ field: 'hostname', text: `${labels.hostname}${name}` });
  if (address) lines.push({ field: 'ip', text: `${labels.ip}${address}` });
  return lines;
};

/** 有主机名、有 IP 时各写一行带标签的文案。都没有则不给悬浮。 */
export const hostHoverTitle = (hostname: string, ip: string) => {
  const lines = hostIdentityLines(hostname, ip);
  return lines.length ? lines.map((line) => line.text).join('\n') : undefined;
};

/**
 * 只在节点或 IP 唯一命中时关联主机。对不上就不造主机名。
 */
export const matchLinkedHost = (
  instance: LinkedInstanceRef,
  hosts: readonly LinkedHostCandidate[]
): LinkedHostCandidate | null => {
  const named = hosts.filter((host) => readableHostName(host.name));
  const nodeId = instance.nodeId.trim();
  if (nodeId) {
    const byNode = named.filter((host) => host.nodeId === nodeId);
    if (byNode.length === 1) return byNode[0];
  }
  const ip = instance.ip.trim();
  if (ip) {
    const byIp = named.filter((host) => host.ip === ip);
    if (byIp.length === 1) return byIp[0];
  }
  return null;
};

/** 下拉第二行：有主机名才写；没有主机名不回退成裸 IP。悬停地址另算。 */
export const describeInstanceHostLine = (
  instance: { nodeId?: string; ip?: string; hostName?: string },
  hosts: readonly LinkedHostCandidate[]
) => {
  const matched = matchLinkedHost(
    { nodeId: (instance.nodeId || '').trim(), ip: (instance.ip || '').trim() },
    hosts
  );
  const hostName = hostDisplayName(instance.hostName || '') || (matched ? hostDisplayName(matched.name) : '');
  const address = linkedHostHoverIp(
    matched ? { ip: matched.ip, name: matched.name } : { ip: instance.ip, name: instance.hostName },
    instance.ip
  );
  return { hostName, address };
};

const HOST_OBJECT_KEYS = ['host', 'os', '主机'];

export const isDashboardHostObject = (item: { name?: string; display_name?: string }) => {
  const name = normalizeDashboardKey(item.name);
  const displayName = normalizeDashboardKey(item.display_name);
  return HOST_OBJECT_KEYS.includes(name) || HOST_OBJECT_KEYS.includes(displayName);
};

export const buildHostDashboardHref = (host: LinkedHostCandidate | null) => {
  if (!host) return '/monitor/view/dashboard/host';
  const params = new URLSearchParams({
    monitorObjId: host.monitorObjectId,
    name: 'Host',
    monitorObjDisplayName: '主机',
    instance_id: host.instanceId,
    instance_name: host.name,
    instance_id_values: encodeInstanceIdValuesParam(host.instanceIdValues),
    instance_id_keys: host.instanceIdKeys.join(',') || 'instance_id'
  });
  return `/monitor/view/dashboard/host?${params.toString()}`;
};
