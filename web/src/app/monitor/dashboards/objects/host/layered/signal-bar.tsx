'use client';

import React from 'react';
import { Tooltip } from 'antd';
import { alertKpiHintLines, ProInfoHint } from './alert-event-hint';
import { CardAlertDot, cardAlertClass, type CardAlertFold } from './card-alert';
import type { TabAlertLevel } from './tab-level';
import ProDashLoading from './pro-dash-loading';
import { proQuietTitleClass } from './focus-card';
import styles from './layered.module.scss';

export interface KpiCardModel {
  key: string;
  label: string;
  /** 窄卡保留短标题时，悬浮展示完整名称。 */
  hint?: string;
  /** 标题旁的浅色说明。告警卡已有口径说明时不再叠加。 */
  info?: React.ReactNode;
  value: string;
  tone?: string;
  subtitle?: string;
  detail?: string;
  extra?: React.ReactNode;
  onActivate?: () => void;
  /** 为 false 时点击只是跳转，不声明成对话框。 */
  activatesDialog?: boolean;
  expanded?: boolean;
  /** 本卡达档。不传或 none 时不打点、不加框。 */
  alertLevel?: TabAlertLevel;
  /** 默认实心折角。与折角同色、需要描边时才传 outline。 */
  fold?: CardAlertFold;
  /** 本卡还没有读数，且查询批次未结束。只替换主值，不把整行打回加载。 */
  busy?: boolean;
  /** quiet：标题与重点关注卡同一套 12px 灰字。 */
  titleTone?: 'quiet';
  /** aside：数值和单位在左，detail 在右。 */
  valueAlign?: 'aside';
}

const KpiLabel = ({ item }: { item: KpiCardModel }) => {
  const scopeHint = alertKpiHintLines(item.key);
  if (!scopeHint) {
    const labelClass = item.titleTone === 'quiet'
      ? proQuietTitleClass
      : item.info
        ? `${styles.kpiLabel} inline-flex max-w-full items-center gap-1 !overflow-visible`
        : styles.kpiLabel;
    return (
      <div className={labelClass}>
        {item.hint ? (
          <Tooltip title={item.hint}>
            <span className="min-w-0 truncate">{item.label}</span>
          </Tooltip>
        ) : <span className={item.info ? 'min-w-0 truncate' : undefined}>{item.label}</span>}
        {item.info}
      </div>
    );
  }
  return (
    <div className={`${styles.kpiLabel} inline-flex max-w-full items-center gap-1 !overflow-visible`}>
      <span className="min-w-0 truncate">{item.label}</span>
      <ProInfoHint kind="alert" lines={scopeHint} />
    </div>
  );
};

const ValueCardBody = ({ item }: { item: KpiCardModel }) => {
  const value = (
    <div className={`${styles.kpiValue} !mt-0`} style={item.busy || !item.tone ? undefined : { color: item.tone }}>
      {item.busy ? <ProDashLoading size="small" /> : item.value}
    </div>
  );
  return (
    <>
      <KpiLabel item={item} />
      {item.valueAlign === 'aside' ? (
        <div className="mt-2 flex w-full min-w-0 items-baseline gap-3">
          <span className="inline-flex shrink-0 items-baseline gap-1">
            {value}
            {item.subtitle ? <span className={styles.kpiAside}>{item.subtitle}</span> : null}
          </span>
          <span className="min-w-0 truncate text-[13px] font-medium leading-5 text-[var(--color-text-1)]">{item.detail || '—'}</span>
        </div>
      ) : (
        <>
          <div className={item.subtitle ? styles.kpiValueRow : undefined}>
            <div className={styles.kpiValue} style={item.busy || !item.tone ? undefined : { color: item.tone }}>
              {item.busy ? <ProDashLoading size="small" /> : item.value}
            </div>
            {item.subtitle ? <div className={styles.kpiAside}>{item.subtitle}</div> : null}
          </div>
          {item.detail ? <div className={styles.kpiMeta}>{item.detail}</div> : null}
        </>
      )}
      {item.extra}
    </>
  );
};

/** 概览 KPI：六张数字卡，标题贴顶、主值紧跟。不含环图、饼图或 sparkline。 */
export function KpiStrip({
  items,
  loading = false,
  columns
}: {
  items: KpiCardModel[];
  loading?: boolean;
  /** 可选列数。不传时保持主机六卡栅格，默认关闭任何额外占位。 */
  columns?: number;
}) {
  const responsiveSix = columns === 6;
  return (
    <div
      className={styles.kpiGrid}
      data-kpi-columns={responsiveSix ? 6 : undefined}
      style={columns && !responsiveSix ? { gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` } : undefined}
      aria-busy={loading || undefined}
    >
      {items.map((item) => {
        if (loading) {
          return (
            <div
              key={item.key}
              className={`${styles.kpiCard} ${styles.kpiCardLoading}`}
              data-kpi={item.key}
            >
              <ProDashLoading />
            </div>
          );
        }
        const className = `${styles.kpiCard} ${cardAlertClass(item.alertLevel)}`;
        const body = (
          <>
            <CardAlertDot level={item.alertLevel} fold={item.fold} />
            <ValueCardBody item={item} />
          </>
        );
        return item.onActivate ? (
          <button
            key={item.key}
            type="button"
            className={className}
            data-kpi={item.key}
            onClick={item.onActivate}
            aria-expanded={item.activatesDialog === false ? undefined : Boolean(item.expanded)}
            aria-haspopup={item.activatesDialog === false ? undefined : 'dialog'}
          >
            {body}
          </button>
        ) : (
          <div key={item.key} className={className} data-kpi={item.key}>
            {body}
          </div>
        );
      })}
    </div>
  );
}
