'use client';

import { useEffect, useState } from 'react';
import useApiClient from '@/utils/request';
import type { ImmediateRun, ImmediateTaskView } from './immediateCollectionProgress';
import {
  dependencyNodeId,
  firstNodeItem,
  hintedCloudRegion,
  nodeCloudRegion,
  showsDependencyStatus,
  stargazerHref,
  stargazerStatus,
  telegrafNodeHref,
  telegrafStatus,
  type DependencyTone,
} from './immediateCollectionDependencies';

export interface DependencyView {
  labelKey: string;
  tone: DependencyTone;
  href: string;
}

const UNKNOWN: DependencyView = {
  labelKey: 'node-manager.cloudregion.node.unknown',
  tone: 'muted',
  href: '',
};

const quiet = { suppressErrorNotification: true };

export function useCollectionDependencies(task: ImmediateTaskView | null, run: ImmediateRun | null) {
  const { get, post } = useApiClient();
  const visible = showsDependencyStatus(run);
  const nodeId = dependencyNodeId(task);
  const hinted = hintedCloudRegion(task);
  const [loading, setLoading] = useState(false);
  const [telegraf, setTelegraf] = useState<DependencyView>(UNKNOWN);
  const [stargazer, setStargazer] = useState<DependencyView>(UNKNOWN);

  useEffect(() => {
    if (!visible) {
      setLoading(false);
      setTelegraf(UNKNOWN);
      setStargazer(UNKNOWN);
      return undefined;
    }
    const regionGuess = hinted || 1;
    setTelegraf({
      ...UNKNOWN,
      href: nodeId ? telegrafNodeHref(nodeId, regionGuess) : '',
    });
    setStargazer({ ...UNKNOWN, href: stargazerHref(regionGuess) });
    let stopped = false;
    setLoading(true);
    const load = async () => {
      let region = regionGuess;
      let node: Record<string, unknown> | null = null;
      if (nodeId) {
        try {
          const payload = await post(
            '/node_mgmt/api/node/search/?page=1&page_size=1',
            { filters: { id: [{ lookup_expr: 'exact', value: nodeId }] } },
            quiet,
          );
          node = firstNodeItem(payload);
          region = nodeCloudRegion(node) || region;
        } catch {
          node = null;
        }
      }
      let detail: unknown = null;
      try {
        detail = await get(`/node_mgmt/api/cloud_region/${region}/`, quiet);
      } catch {
        detail = null;
      }
      if (stopped) return;
      const telegrafState = telegrafStatus(node);
      const stargazerState = stargazerStatus(detail);
      const ip = node && typeof node.ip === 'string' ? node.ip : '';
      setTelegraf({
        labelKey: telegrafState.labelKey,
        tone: telegrafState.tone,
        href: nodeId ? telegrafNodeHref(nodeId, region, ip) : '',
      });
      setStargazer({
        labelKey: stargazerState.labelKey,
        tone: stargazerState.tone,
        href: stargazerHref(region),
      });
      setLoading(false);
    };
    void load();
    return () => {
      stopped = true;
    };
  }, [get, hinted, nodeId, post, run?.id, visible]);

  return { visible, loading, telegraf, stargazer };
}
