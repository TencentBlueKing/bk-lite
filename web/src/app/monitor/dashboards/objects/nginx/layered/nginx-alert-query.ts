import type { TimeValuesProps } from '@/app/monitor/types';
import type { AlertCreatedWindow } from '@/app/monitor/utils/alertCreatedRange';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import {
  activeHostAlertParams,
  overviewHostAlertParams,
  type HostAlertQueryOptions
} from '../../host/layered/host-alert-list';

export const NGINX_ALERT_DRAWER_COPY = {
  footerHint: '这里列出所选时间范围内的告警。',
  emptyCopy: '所选时间范围内无告警',
  emptyHint: '这条 Nginx 在所选时间范围内没有告警。'
};

/** 与本盘卡片同一窗口。相对范围由 selectProChartWindow 按当前刷新时刻求值。 */
export const nginxAlertWindow = (
  timeValues: TimeValuesProps,
  queryTimeRange?: { startMs: number; endMs: number } | null
): AlertCreatedWindow | null => {
  const chart = selectProChartWindow(timeValues, queryTimeRange);
  if (!chart) return null;
  return { startMs: chart.startSec * 1000, endMs: chart.endSec * 1000 };
};

const nginxAlertOptions = (window: AlertCreatedWindow | null): HostAlertQueryOptions => ({
  window,
  allStatuses: true
});

export const nginxOverviewAlertParams = (
  instanceId: string,
  window: AlertCreatedWindow | null
) => overviewHostAlertParams(instanceId, nginxAlertOptions(window));

export const nginxDrawerAlertParams = (
  instanceId: string,
  page: number,
  pageSize: number,
  window: AlertCreatedWindow | null
) => activeHostAlertParams(instanceId, page, pageSize, nginxAlertOptions(window));
