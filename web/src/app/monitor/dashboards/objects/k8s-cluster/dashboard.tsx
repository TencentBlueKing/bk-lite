'use client';

import { useSearchParams } from 'next/navigation';
import { Button } from 'antd';
import { applyScreenAwareHref, useScreenAwareRouter } from '@/console-layout';
import { useTranslation } from '@/utils/i18n';
import ClusterDashboard from '../common/kubernetes/cluster';
import * as metrics from './queries';
import {
  K8S_VIEW_NODE_MEM_ORDERING,
  K8S_VIEW_POD_CPU_ORDERING,
  K8S_VIEW_POD_MEM_ORDERING,
  buildK8sClusterViewListHref,
  resolveMonitorObjectIdByName
} from './view-list-link';

export default function K8sClusterDashboardPage() {
  const router = useScreenAwareRouter();
  const searchParams = useSearchParams();
  const { t } = useTranslation();

  const renderLinks = (objects: unknown, clusterInstanceId: string) => {
    const pod = resolveMonitorObjectIdByName(objects, 'Pod');
    const node = resolveMonitorObjectIdByName(objects, 'Node');
    const more = (objectId: string, ordering?: string) => {
      const href = buildK8sClusterViewListHref({ objectId, clusterInstanceId, ordering });
      return href ? (
        <Button
          type="link"
          size="small"
          className="shrink-0 px-0"
          href={applyScreenAwareHref(href, searchParams)}
        >
          {t('common.more')}
        </Button>
      ) : null;
    };

    return {
      podCpu: more(pod, K8S_VIEW_POD_CPU_ORDERING),
      podMem: more(pod, K8S_VIEW_POD_MEM_ORDERING),
      podRestart: more(pod),
      nodeMem: more(node, K8S_VIEW_NODE_MEM_ORDERING)
    };
  };

  return <ClusterDashboard platform="K8s" metrics={metrics} router={router} renderLinks={renderLinks} />;
}
