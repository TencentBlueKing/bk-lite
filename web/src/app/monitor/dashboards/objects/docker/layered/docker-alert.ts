import type { TimeValuesProps } from '@/app/monitor/types';
import type { AlertCreatedWindow } from '@/app/monitor/utils/alertCreatedRange';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import {
  activeHostAlertParams,
  overviewHostAlertParams,
  type HostAlertQueryOptions
} from '../../host/layered/host-alert-list';

export const DOCKER_ALERT_DRAWER_COPY = {
  footerHint: '所选时间范围内的告警。',
  emptyCopy: '所选时间范围内无告警',
  emptyHint: '这台主机在所选时间范围内没有告警。'
};

/** 与顶栏同一窗口。告警数量、抽屉和告警中心链接都用这一段。 */
export const dockerAlertWindow = (
  timeValues: TimeValuesProps,
  queryTimeRange?: { startMs: number; endMs: number } | null
): AlertCreatedWindow | null => {
  const chart = selectProChartWindow(timeValues, queryTimeRange);
  if (!chart) return null;
  return { startMs: chart.startSec * 1000, endMs: chart.endSec * 1000 };
};

const dockerAlertOptions = (window: AlertCreatedWindow | null): HostAlertQueryOptions => ({
  window,
  allStatuses: true
});

export const dockerOverviewAlertParams = (
  instanceId: string,
  window: AlertCreatedWindow | null
) => overviewHostAlertParams(instanceId, dockerAlertOptions(window));

export const dockerDrawerAlertParams = (
  instanceId: string,
  page: number,
  pageSize: number,
  window: AlertCreatedWindow | null
) => activeHostAlertParams(instanceId, page, pageSize, dockerAlertOptions(window));
