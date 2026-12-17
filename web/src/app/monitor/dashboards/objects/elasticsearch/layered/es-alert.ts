import type { TimeValuesProps } from '@/app/monitor/types';
import type { AlertCreatedWindow } from '@/app/monitor/utils/alertCreatedRange';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import {
  overviewHostAlertParams,
  type HostAlertQueryOptions
} from '../../host/layered/host-alert-list';

export const ES_ALERT_DRAWER_COPY = {
  footerHint: '所选时间范围内的告警。',
  emptyCopy: '所选时间范围内无告警',
  emptyHint: '该集群在所选时间范围内没有告警。'
};

/** 与顶栏同一窗口。告警数量、抽屉和告警中心链接都用这一段。 */
export const esAlertWindow = (
  timeValues: TimeValuesProps,
  queryTimeRange?: { startMs: number; endMs: number } | null
): AlertCreatedWindow | null => {
  const chart = selectProChartWindow(timeValues, queryTimeRange);
  if (!chart) return null;
  return { startMs: chart.startSec * 1000, endMs: chart.endSec * 1000 };
};

const esAlertOptions = (window: AlertCreatedWindow | null): HostAlertQueryOptions => ({
  window,
  allStatuses: true
});

export const esOverviewAlertParams = (
  instanceId: string,
  window: AlertCreatedWindow | null
) => overviewHostAlertParams(instanceId, esAlertOptions(window));
