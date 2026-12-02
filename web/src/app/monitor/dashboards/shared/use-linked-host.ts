'use client';

import { useEffect, useState } from 'react';
import useMonitorApi from '@/app/monitor/api';
import {
  fetchDashboardInstancePages,
  resolveDashboardInstanceIdValues
} from './utils';
import { buildInstanceDisplayName } from './utils/instance';
import {
  buildHostDashboardHref,
  isDashboardHostObject,
  matchLinkedHost,
  type LinkedHostCandidate
} from './linked-host';

interface LinkedHostSnapshot {
  key: string;
  host: LinkedHostCandidate | null;
  phase: 'loading' | 'ready';
}

type MonitorObjectReader = (params: { include_invisible: boolean }) => Promise<unknown>;
type InstanceListReader = (
  objectId: string | number,
  params: { page: number; page_size: number }
) => Promise<{ results?: unknown[] }>;

/** 拉取主机对象下的实例，供顶栏槽和实例下拉共用同一套关联。 */
export async function readLinkedHostCatalog(
  getMonitorObject: MonitorObjectReader,
  getInstanceList: InstanceListReader
): Promise<LinkedHostCandidate[]> {
  const objects = await getMonitorObject({ include_invisible: true });
  if (!Array.isArray(objects)) return [];
  const hostObject = objects.find((item: {
    name?: string;
    display_name?: string;
    id?: unknown;
    instance_id_keys?: unknown;
  }) => (
    isDashboardHostObject(item)
  ));
  if (hostObject?.id == null || hostObject.id === '') return [];
  const pages = await fetchDashboardInstancePages(getInstanceList, hostObject.id as string | number);
  const keys = Array.isArray(hostObject.instance_id_keys) && hostObject.instance_id_keys.length
    ? hostObject.instance_id_keys.map((keyName: unknown) => String(keyName))
    : ['instance_id'];
  return (pages.results || []).map((item) => {
    const row = item as {
      instance_id?: unknown;
      node_id?: unknown;
      ip?: unknown;
      instance_id_values?: unknown;
    };
    return {
      instanceId: String(row.instance_id || ''),
      name: buildInstanceDisplayName(row),
      nodeId: String(row.node_id || '').trim(),
      ip: String(row.ip || '').trim(),
      instanceIdValues: resolveDashboardInstanceIdValues(row),
      instanceIdKeys: keys,
      monitorObjectId: String(hostObject.id)
    };
  }).filter((candidate) => candidate.instanceId);
}

/**
 * 按节点或 IP 关联所属主机。切实例时先丢掉上一台，避免顶栏残留旧主机名。
 */
export function useLinkedHost(nodeId: string, ip: string, enabled: boolean) {
  const { getMonitorObject, getInstanceList } = useMonitorApi();
  const trimmedNodeId = nodeId.trim();
  const trimmedIp = ip.trim();
  const key = `${enabled ? '1' : '0'}|${trimmedNodeId}|${trimmedIp}`;
  const emptyLink = !enabled || (!trimmedNodeId && !trimmedIp);
  const [snapshot, setSnapshot] = useState<LinkedHostSnapshot>({
    key: '',
    host: null,
    phase: 'loading'
  });
  const aligned = snapshot.key === key;
  const phase = aligned ? snapshot.phase : (emptyLink ? 'ready' : 'loading');
  const host = aligned ? snapshot.host : null;

  useEffect(() => {
    if (aligned) return;
    setSnapshot({
      key,
      host: null,
      phase: emptyLink ? 'ready' : 'loading'
    });
  }, [aligned, emptyLink, key]);

  useEffect(() => {
    if (!enabled || (!trimmedNodeId && !trimmedIp)) return undefined;
    let active = true;
    const load = async () => {
      try {
        const hosts = await readLinkedHostCatalog(getMonitorObject, getInstanceList);
        if (!active) return;
        setSnapshot({
          key,
          host: matchLinkedHost({ nodeId: trimmedNodeId, ip: trimmedIp }, hosts),
          phase: 'ready'
        });
      } catch {
        if (active) setSnapshot({ key, host: null, phase: 'ready' });
      }
    };
    load();
    return () => {
      active = false;
    };
  }, [enabled, getInstanceList, getMonitorObject, key, trimmedIp, trimmedNodeId]);

  const pending = enabled && phase === 'loading';
  const resolved = pending ? null : host;
  return {
    host: resolved,
    href: buildHostDashboardHref(resolved),
    pending
  };
}

/** 实例下拉要给每一行配所属主机，一次取出主机目录。 */
export function useLinkedHostCatalog(enabled: boolean) {
  const { getMonitorObject, getInstanceList } = useMonitorApi();
  const [hosts, setHosts] = useState<readonly LinkedHostCandidate[] | null>(null);

  useEffect(() => {
    if (!enabled) return undefined;
    let active = true;
    readLinkedHostCatalog(getMonitorObject, getInstanceList)
      .then((rows) => {
        if (active) setHosts(rows);
      })
      .catch(() => {
        if (active) setHosts([]);
      });
    return () => {
      active = false;
    };
  }, [enabled, getInstanceList, getMonitorObject]);

  return enabled ? hosts : null;
}
