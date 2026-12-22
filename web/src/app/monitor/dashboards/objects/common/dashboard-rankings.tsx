'use client';

import React, { useEffect, useState, type Key } from 'react';
import useViewApi from '@/app/monitor/api/view';
import type { TimeValuesProps } from '@/app/monitor/types';
import type { GuideItem } from '../../shared/types';
import { buildSearchParams, runWithConcurrency, topLabelBars } from '../../shared/utils';
import type { ObjectDashboardMode } from '../../shared/utils/pro-dashboard';
import { HorizontalBarPanel, TitleWithGuide, type BarItem } from '../../shared/widgets';
import type { DashboardStyles } from './dashboard-components';
import type { useSimpleDashboardData } from './simple-dashboard-core';

export interface RankingQuery {
  key: string;
  title: string;
  query: string;
  unit: string;
  color: string;
  labelKeys: string[];
  guide: GuideItem[];
}

interface RankingContext {
  monitorObjectId: Key;
  instanceId: Key;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  minStepSeconds?: number;
}

export function loadRankings(
  getInstanceQuery: ReturnType<typeof useViewApi>['getInstanceQuery'],
  queries: RankingQuery[],
  context: RankingContext,
  concurrency = 3
) {
  const { idValues, instanceIdKeys, timeValues, minStepSeconds, monitorObjectId, instanceId } = context;
  return runWithConcurrency(queries, concurrency, async (item) =>
    // 排行按声明单位格式化，关闭服务端自动换算，避免毫秒和字节被二次缩放。
    getInstanceQuery(buildSearchParams(
      item.query, item.unit, idValues, instanceIdKeys, timeValues,
      undefined, false, minStepSeconds, { monitorObjectId, instanceId }
    ))
      .then((raw) => [item.key, topLabelBars(raw, item.unit, item.color, item.labelKeys)] as const)
      .catch(() => [item.key, [] as BarItem[]] as const)
  );
}

export function useDashboardRankings(
  dashboard: ReturnType<typeof useSimpleDashboardData>,
  layout: ObjectDashboardMode,
  instanceIdKeys: string[],
  queries: RankingQuery[],
  concurrency = 3
) {
  const { getInstanceQuery } = useViewApi();
  const { idValues, timeValues, isDashboardMode, loadTick, currentInstanceInterval } = dashboard;
  const [bars, setBars] = useState<Record<string, BarItem[]>>({});
  const idValuesKey = JSON.stringify(idValues);
  const timeKey = JSON.stringify(timeValues);

  useEffect(() => {
    if (layout !== 'dashboard' || !isDashboardMode || !idValues.length) {
      setBars({});
      return;
    }
    let active = true;
    loadRankings(getInstanceQuery, queries, {
      monitorObjectId: dashboard.monitorObjectId,
      instanceId: dashboard.instanceId,
      idValues,
      instanceIdKeys,
      timeValues,
      minStepSeconds: currentInstanceInterval
    }, concurrency).then((entries) => {
      if (active) setBars(Object.fromEntries(entries));
    });
    return () => {
      active = false;
    };
  }, [
    currentInstanceInterval, idValuesKey, timeKey, isDashboardMode, instanceIdKeys,
    getInstanceQuery, layout, loadTick, queries, concurrency
  ]);

  return { queries, bars };
}

export function RankingSection({
  queries,
  bars,
  styles,
  span
}: {
  queries: RankingQuery[];
  bars: Record<string, BarItem[]>;
  styles: DashboardStyles;
  span: 4 | 6;
}) {
  return (
    <section className={styles.dashboardSection}>
      <div className={styles.sectionGrid}>
        {queries.map((item) => (
          <HorizontalBarPanel
            key={item.key}
            styles={styles}
            className={`${styles.panel} ${styles[`span${span}`]}`}
            title={
              <TitleWithGuide
                styles={styles}
                title={item.title}
                items={item.guide}
                className={styles.panelTitleWithGuide}
              />
            }
            items={bars[item.key] || []}
          />
        ))}
      </div>
    </section>
  );
}
