'use client';

import { useState } from 'react';
import { Button, Spin } from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import { HandledRequestError } from '@/utils/request';

type Translate = (key: string) => string;

export function usePublicWidgetState(t: Translate, notFoundKey: string) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const retry = () => setReloadKey((current) => current + 1);

  function begin() {
    setLoading(true);
    setError(null);
  }

  function fail(reason: unknown, translate = t) {
    const status = reason instanceof HandledRequestError ? reason.status : undefined;
    if (status === 403) setError(translate('common.noAuth'));
    else if (status === 404) setError(translate(notFoundKey));
    else setError(translate('common.loadFailed'));
  }

  function renderStatus({ size = 'min-h-[280px]', pending = loading } = {}) {
    if (pending) {
      return (
        <div className={`flex ${size} items-center justify-center`}>
          <Spin />
        </div>
      );
    }
    return (
      <div className={`flex ${size} flex-col items-center justify-center gap-3`}>
        <CompactEmptyState description={error || t('common.loadFailed')} />
        <Button onClick={retry}>{t('common.retry')}</Button>
      </div>
    );
  }

  return {
    loading, error, reloadKey, retry, begin, fail, setError, renderStatus,
    finish: () => setLoading(false),
  };
}
