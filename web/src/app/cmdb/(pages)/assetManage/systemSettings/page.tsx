'use client';

import { useEffect, useRef, useState } from 'react';
import { Alert, Button, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import PermissionWrapper from '@/components/permission';
import { useRetentionApi } from '@/app/cmdb/api';
import RetentionPolicyForm, {
  type RetentionJob,
  type RetentionPolicy,
} from './RetentionPolicyForm';

export default function SystemSettingsPage() {
  const { t } = useTranslation();
  const { getRetention, saveRetention } = useRetentionApi();
  const [policy, setPolicy] = useState<RetentionPolicy | null>(null);
  const [job, setJob] = useState<RetentionJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(false);
  const requestSeq = useRef(0);

  const load = async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    try {
      const data = await getRetention();
      if (seq !== requestSeq.current) {
        return;
      }
      setPolicy(data.policy);
      setJob(data.job);
      setLoadError(false);
    } catch {
      if (seq !== requestSeq.current) {
        return;
      }
      setLoadError(true);
    } finally {
      if (seq === requestSeq.current) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg bg-[var(--color-bg)] p-4">
      <h2 className="mb-4 text-[14.5px] font-semibold leading-[22px]">{t('SystemSettings.title')}</h2>
      {loading && !policy ? (
        <div className="space-y-3" aria-busy="true" aria-label={t('common.loading')}>
          <div className="h-8 w-48 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
          <div className="h-24 animate-neutral-pulse rounded-lg bg-[var(--color-fill-1)]" />
          <div className="h-24 animate-neutral-pulse rounded-lg bg-[var(--color-fill-1)]" />
        </div>
      ) : loadError && !policy ? (
        <Alert
          type="error"
          showIcon
          message={t('common.loadFailed')}
          action={(
            <Button size="small" onClick={() => void load()}>
              {t('common.retry')}
            </Button>
          )}
        />
      ) : policy && job ? (
        <>
          {loadError ? (
            <Alert
              className="mb-3"
              type="error"
              showIcon
              message={t('common.loadFailed')}
              action={(
                <Button size="small" onClick={() => void load()}>
                  {t('common.retry')}
                </Button>
              )}
            />
          ) : null}
          <PermissionWrapper requiredPermissions={['Edit Model']}>
            <RetentionPolicyForm
              policy={policy}
              job={job}
              saving={saving}
              onSave={async (next) => {
                setSaving(true);
                requestSeq.current += 1;
                try {
                  const data = await saveRetention(next);
                  setPolicy(data.policy);
                  setJob(data.job);
                  message.success(t('SystemSettings.saveSuccess'));
                } catch {
                  await load();
                } finally {
                  setSaving(false);
                }
              }}
            />
          </PermissionWrapper>
        </>
      ) : null}
    </div>
  );
}
