import type { Key } from 'react';
import dayjs from 'dayjs';

import type { FiltersConfig } from '@/app/monitor/types/event';

export interface AlertListQueryInput {
  tab: string;
  filters: FiltersConfig;
  mine: boolean;
  recentTimeRange: number[];
  objectId: Key;
  searchText: string;
  page: number;
  pageSize: number;
  instanceId: string;
  /** URL 带有效创建时间窗时，活动页签不再固定 status_in=new。 */
  createdFromUrl: boolean;
  noticeFailed?: boolean;
}

/**
 * 告警中心列表参数。
 * 没有 URL 时间窗时字段与顺序保持原样：活动页签 status_in=new 且时间为空。
 * 有有效时间窗时，活动页签去掉 status_in，与 Nginx 告警卡、抽屉一样返回该范围内全部状态。
 */
export const buildMonitorAlertListParams = ({
  tab,
  filters,
  mine,
  recentTimeRange,
  objectId,
  searchText,
  page,
  pageSize,
  instanceId,
  createdFromUrl,
  noticeFailed
}: AlertListQueryInput) => {
  const isActive = tab === 'activeAlarms';
  const openAllStatuses = isActive && createdFromUrl;
  const statusIn = isActive
    ? 'new'
    : filters.state.join(',') || 'recovered,closed';
  return {
    ...(openAllStatuses ? {} : { status_in: statusIn }),
    level_in: filters.level.join(','),
    monitor_object_id: objectId === 'all' ? '' : objectId,
    content: searchText || '',
    page,
    page_size: pageSize,
    created_at_after: isActive && !createdFromUrl ? '' : dayjs(recentTimeRange[0]).toISOString(),
    created_at_before: isActive && !createdFromUrl ? '' : dayjs(recentTimeRange[1]).toISOString(),
    ...(mine ? { my_alert: 1 } : {}),
    ...(instanceId ? { monitor_instance_id: instanceId } : {}),
    ...(noticeFailed ? { notice_state_in: 'partial_failed,all_failed' } : {})
  };
};
