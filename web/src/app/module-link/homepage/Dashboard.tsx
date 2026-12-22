'use client';

import React, { useEffect, useState } from 'react';
import { Spin, message } from 'antd';
import { useRouter } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import { useUserInfoContext } from '@/context/userInfo';
import { PORTAL_HOME_PATH } from '@/utils/route';
import { APP_CAPABILITY_LOADERS } from '@/context/appCapabilities/catalog';
import { loadAuthorizedCapability } from '@/context/appCapabilities/load';
import { resolveWidgetLoader } from '@/context/appCapabilities/widgets';
import { useHomepageApi, type HomepageAccess } from './api';

type DashboardContent = React.ComponentType<{ dashboardId: string; access: HomepageAccess }>;

interface ReadyDashboard {
  dashboardId: string;
  access: HomepageAccess;
  Content: DashboardContent;
}

export default function HomepageDashboard({ dashboardId }: { dashboardId: string }) {
  const { t } = useTranslation();
  const router = useRouter();
  const { loading } = useUserInfoContext();
  const { getAccess } = useHomepageApi();
  const [ready, setReady] = useState<ReadyDashboard | null>(null);
  if (ready && ready.dashboardId !== dashboardId) setReady(null);

  useEffect(() => {
    if (loading) {
      return;
    }
    let cancelled = false;
    void getAccess(dashboardId)
      .then(async (access) => {
        if (cancelled) return;
        // 首页权限由服务端同时校验组织、访问权和目录可见性。
        if (access.status === 'ok') {
          const api = await loadAuthorizedCapability('ops-analysis', {
            authorized: true,
            load: APP_CAPABILITY_LOADERS['ops-analysis'],
          });
          if (cancelled) return;
          const load = resolveWidgetLoader(api, 'ops-analysis.homepage');
          const content = await load?.();
          if (cancelled) return;
          if (content?.default) {
            setReady({ dashboardId, access, Content: content.default as DashboardContent });
            return;
          }
        } else if (access.status === 'missing') {
          message.warning(t('opsHomepage.fallbackMissing'));
        } else if (access.status === 'org') {
          message.warning(t('opsHomepage.fallbackOrg'));
        }
        router.replace(PORTAL_HOME_PATH);
      })
      .catch(() => {
        if (!cancelled) {
          router.replace(PORTAL_HOME_PATH);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [dashboardId, getAccess, loading, router, t]);

  if (loading || !ready || ready.dashboardId !== dashboardId) {
    return (
      <div className="flex h-[calc(100vh-56px)] items-center justify-center">
        <Spin />
      </div>
    );
  }

  return <ready.Content dashboardId={dashboardId} access={ready.access} />;
}
