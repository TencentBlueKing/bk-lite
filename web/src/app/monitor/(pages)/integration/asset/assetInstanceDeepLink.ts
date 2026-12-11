'use client';

import { useEffect, useRef } from 'react';
import { instanceConfigSearchKeyword, sameMonitorInstance } from './instanceConfigLink';

export function assetDeepLinkAction(instanceId: string, action: string): 'config' | 'reassign' | null {
  if (!instanceId.trim()) return null;
  return action.trim() === 'reassign' ? 'reassign' : 'config';
}

export function useAssetInstanceDeepLink<T extends { instance_id?: unknown }>({
  instanceId,
  instanceName,
  action,
  objectId,
  objectsReady,
  loadRows,
  openConfig,
  openReassign,
}: {
  instanceId: string;
  instanceName: string;
  action: string;
  objectId: string;
  objectsReady: boolean;
  loadRows: (keyword: string) => Promise<T[]>;
  openConfig: (row: T) => void;
  openReassign: (row: T) => void;
}) {
  const loadRef = useRef(loadRows);
  const configRef = useRef(openConfig);
  const reassignRef = useRef(openReassign);
  loadRef.current = loadRows;
  configRef.current = openConfig;
  reassignRef.current = openReassign;
  const openedRef = useRef('');

  useEffect(() => {
    const mode = assetDeepLinkAction(instanceId, action);
    if (!mode || !objectId || !objectsReady) return undefined;
    const stamp = `${objectId}|${instanceId}|${mode}`;
    if (openedRef.current === stamp) return undefined;
    let cancelled = false;
    const keyword = instanceConfigSearchKeyword(instanceId, instanceName);
    loadRef.current(keyword).then((rows) => {
      if (cancelled || openedRef.current === stamp) return;
      const list = Array.isArray(rows) ? rows : [];
      const row = list.find((item) => sameMonitorInstance(item.instance_id, instanceId))
        || (list.length === 1 ? list[0] : null);
      if (!row) return;
      openedRef.current = stamp;
      if (mode === 'reassign') reassignRef.current(row);
      else configRef.current(row);
    }).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [action, instanceId, instanceName, objectId, objectsReady]);
}
