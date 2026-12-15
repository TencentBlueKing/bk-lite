'use client';

import React, { useEffect, useState } from 'react';
import { Alert } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import { hasAppAccess } from '@/context/appCapabilities/access';
import useIntegrationApi from '@/app/monitor/api/integration';
import type { CollectorPackStatus } from '@/app/monitor/types/integration';

const NODE_COLLECTOR_HREF = '/node-manager/collector';

export function shouldShowExporterPackWarning(
  status: string | null | undefined,
  applicable: boolean | null | undefined = true
): boolean {
  if (applicable === false) {
    return false;
  }
  return status === 'missing' || status === 'unknown';
}

export function exporterPackUploadHref(
  apps: Array<{ name?: string | null }> | null | undefined
): string | null {
  return hasAppAccess(apps, 'node') ? NODE_COLLECTOR_HREF : null;
}

interface ExporterPackWarningProps {
  pluginId?: number;
}

const ExporterPackWarning: React.FC<ExporterPackWarningProps> = ({
  pluginId,
}) => {
  const { t } = useTranslation();
  const { clientData } = useClientData();
  const { getCollectorPackStatus } = useIntegrationApi();
  const [loading, setLoading] = useState(true);
  const [pack, setPack] = useState<CollectorPackStatus | null>(null);

  useEffect(() => {
    if (!pluginId) {
      setPack(null);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    getCollectorPackStatus(pluginId)
      .then((data) => {
        if (!cancelled) {
          setPack(data);
          setLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setPack({
            applicable: false,
            status: 'unknown',
            collector: '',
          });
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [pluginId, getCollectorPackStatus]);

  if (
    loading ||
    !shouldShowExporterPackWarning(pack?.status, pack?.applicable)
  ) {
    return null;
  }

  const collector = pack?.collector || '';
  const message =
    pack?.status === 'unknown'
      ? t('monitor.integrations.exporterPackUnknown', '', { collector })
      : t('monitor.integrations.exporterPackMissing', '', { collector });
  const href = exporterPackUploadHref(clientData);

  return (
    <Alert
      className="mb-4"
      type="warning"
      showIcon
      message={message}
      action={
        href ? (
          <a href={href} target="_blank" rel="noopener">
            {t('monitor.integrations.exporterPackUploadLink')}
          </a>
        ) : undefined
      }
    />
  );
};

export default ExporterPackWarning;
