'use client';

import { useEffect, useState } from 'react';

import { useRumQueries, type RumTraceLinkState } from '@/app/rum/api';
import { toneSemanticPalette } from '@/app/rum/lib/cwv';
import SemanticBadge from '@/components/semantic-badge';
import { useTranslation } from '@/utils/i18n';

const STATES = ['linked', 'unlinked', 'no_traffic', 'unknown'] as const;

const COPY: Record<RumTraceLinkState, { label: string; detail: string }> = {
  linked: {
    label: '线上已关联',
    detail: '最近 1 小时已有网络请求带上调用链。这是已上报的数据，不是下面这个开关。',
  },
  unlinked: {
    label: '线上未关联',
    detail: '最近 1 小时的网络请求没有调用链。打开开关，部署新片段并再访问一次，这里才会变成已关联。',
  },
  no_traffic: {
    label: '还没有请求',
    detail: '最近 1 小时还没有网络请求，还不能判断页面有没有关联。',
  },
  unknown: {
    label: '暂时无法确认',
    detail: '暂时读不到已上报的数据，不能判断线上是否已关联。',
  },
};

export function traceLinkState(value: unknown): RumTraceLinkState {
  return STATES.includes(value as RumTraceLinkState) ? (value as RumTraceLinkState) : 'unknown';
}

export function TraceLinkNotice({ state }: { state: RumTraceLinkState | 'loading' }) {
  const { t } = useTranslation();
  if (state === 'loading') {
    return (
      <p className="m-0 text-xs text-[var(--color-text-3)]">
        {t('rum.detail.traceLinkLive.loading', '正在查看最近 1 小时的上报。')}
      </p>
    );
  }
  const tone = state === 'linked' ? 'success' : state === 'no_traffic' ? 'info' : 'neutral';
  const copy = COPY[state];
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <SemanticBadge label={t(`rum.detail.traceLinkLive.${state}`, copy.label)} {...toneSemanticPalette(tone)} />
      <span className="text-xs text-[var(--color-text-3)]">
        {t(`rum.detail.traceLinkLive.${state}Detail`, copy.detail)}
      </span>
    </div>
  );
}

export default function TraceLinkLive({
  application,
  reloadKey,
}: {
  application: string;
  reloadKey: number;
}) {
  const { getApplicationStatus } = useRumQueries();
  const [state, setState] = useState<RumTraceLinkState | 'loading'>('loading');

  useEffect(() => {
    let cancelled = false;
    setState('loading');
    void getApplicationStatus(application)
      .then((status) => {
        if (!cancelled) setState(traceLinkState(status.traceLink?.state));
      })
      .catch(() => {
        if (!cancelled) setState('unknown');
      });
    return () => {
      cancelled = true;
    };
  }, [application, getApplicationStatus, reloadKey]);

  return <TraceLinkNotice state={state} />;
}
