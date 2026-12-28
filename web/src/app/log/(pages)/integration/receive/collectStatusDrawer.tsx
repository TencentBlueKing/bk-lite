'use client';

import React, { useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Drawer, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import {
  CollectInstanceStatus,
  formatCollectStatusLines
} from './collectStatusCopy';

interface CollectStatusDrawerProps {
  open: boolean;
  instanceId?: string;
  instanceName?: string;
  onClose: () => void;
  loadStatus: (instanceId: string) => Promise<CollectInstanceStatus>;
}

const CollectStatusDrawer = ({
  open,
  instanceId,
  instanceName,
  onClose,
  loadStatus
}: CollectStatusDrawerProps) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [status, setStatus] = useState<CollectInstanceStatus | null>(null);
  const loadStatusRef = React.useRef(loadStatus);
  loadStatusRef.current = loadStatus;

  useCurrentEffect(({ guard }) => {
    if (!open || !instanceId) {
      return undefined;
    }
    setLoading(true);
    setFailed(false);
    setStatus(null);
    loadStatusRef
      .current(instanceId)
      .then(guard((nextStatus) => { setStatus(nextStatus); }))
      .catch(guard(() => { setFailed(true); }))
      .finally(guard(() => { setLoading(false); }));
  }, [open, instanceId]);

  const lines = status
    ? formatCollectStatusLines(status, t, convertToLocalizedTime)
    : [];

  return (
    <Drawer
      title={`${t('log.integration.collectStatus.title')} · ${instanceName || ''}`}
      open={open}
      width={420}
      onClose={onClose}
      destroyOnHidden
    >
      {loading ? (
        <div className="flex justify-center py-8">
          <Spin />
        </div>
      ) : null}
      {failed ? (
        <p className="m-0 text-sm text-[var(--color-text-2)]">
          {t('log.integration.collectStatus.temporarilyUnavailable')}
        </p>
      ) : null}
      {!loading && !failed ? (
        <dl className="m-0 flex flex-col gap-4">
          {lines.map((line) => (
            <div key={line.label} className="flex flex-col gap-1">
              <dt className="text-sm text-[var(--color-text-3)]">{line.label}</dt>
              <dd className="m-0 text-sm text-[var(--color-text-1)]">{line.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </Drawer>
  );
};

export default CollectStatusDrawer;
