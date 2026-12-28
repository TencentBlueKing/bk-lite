'use client';

import { useState } from 'react';
import { Button, Spin } from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import { HandledRequestError } from '@/utils/request';

type Translate = (key: string) => string;

function isNotFoundError(reason: unknown) {
  return reason instanceof Error && reason.message === 'not_found';
}

export function usePublicWidgetState(t: Translate, notFoundKey: string) {
  const [loading, setLoading] = useState(true);
  const [error, setErrorState] = useState<string | null>(null);
  const [retryable, setRetryable] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const retry = () => setReloadKey((current) => current + 1);

  function begin() {
    setLoading(true);
    setErrorState(null);
    setRetryable(true);
  }

  function setError(next: string | null) {
    setErrorState(next);
    setRetryable(true);
  }

  function fail(reason: unknown, translate = t) {
    if (isNotFoundError(reason)) {
      setErrorState(translate(notFoundKey));
      setRetryable(false);
      return;
    }
    const status = reason instanceof HandledRequestError ? reason.status : undefined;
    setRetryable(true);
    if (status === 403) setErrorState(translate('common.noAuth'));
    else if (status === 404) setErrorState(translate(notFoundKey));
    else setErrorState(translate('common.loadFailed'));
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
        {retryable ? <Button onClick={retry}>{t('common.retry')}</Button> : null}
      </div>
    );
  }

  return {
    loading, error, reloadKey, retry, begin, fail, setError, renderStatus,
    finish: () => setLoading(false),
  };
}
